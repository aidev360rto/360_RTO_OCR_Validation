import logging
import os
import re
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import desc, func
from sqlalchemy.exc import IntegrityError

from database.engine import SessionLocal
from database.models import (
    BankAccountDetails,
    ManualPaymentProof,
    ManualPaymentRequest,
    ManualPaymentStateLog,
)
from modules.admin.audit_service import log_audit
from modules.payments.stripe_sync import get_active_plan_by_price_id

logger = logging.getLogger(__name__)

ACTIVE_USER_STATUSES = ("AWAITING_PROOF", "UNDER_REVIEW")
MAX_ACTIVE_MANUAL_REQUESTS = int(os.getenv("MANUAL_PAYMENT_MAX_ACTIVE_REQUESTS", "3"))


def _as_uuid(value: Any) -> uuid.UUID:
    return uuid.UUID(str(value)) if not isinstance(value, uuid.UUID) else value


def _iso(value):
    return value.isoformat() if value else None


def _money(value: Any) -> Decimal:
    try:
        amount = Decimal(str(value)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        raise ValueError("requested_amount_aud must be a valid amount")
    if amount <= 0:
        raise ValueError("requested_amount_aud must be greater than 0")
    return amount


def _proof_to_dict(proof: ManualPaymentProof) -> Dict[str, Any]:
    return {
        "id": str(proof.id),
        "transaction_id": proof.transaction_id,
        "transaction_date": _iso(proof.transaction_date),
        "payer_name": proof.payer_name,
        "payment_method": proof.payment_method,
        "notes": proof.notes,
        "proof_status": proof.proof_status,
        "created_at": _iso(proof.created_at),
    }


def _request_to_dict(req: ManualPaymentRequest, include_proofs: bool = True) -> Dict[str, Any]:
    return {
        "id": str(req.id),
        "payment_reference": req.payment_reference,
        "requested_amount_aud": float(req.requested_amount_aud),
        "credits_requested": req.credits_requested,
        "credits_allocated": req.credits_allocated,
        "plan_reference": req.plan_reference,
        "status": req.status,
        "proof_deadline": _iso(req.proof_deadline),
        "created_at": _iso(req.created_at),
        "updated_at": _iso(req.updated_at),
        "reviewed_at": _iso(req.reviewed_at),
        "rejection_reason": req.rejection_reason,
        "submissions": [_proof_to_dict(p) for p in sorted(req.proofs, key=lambda p: p.created_at or datetime.min.replace(tzinfo=timezone.utc), reverse=True)] if include_proofs else [],
    }


def _bank_to_dict(bank: BankAccountDetails, amount: Decimal, reference: str) -> Dict[str, Any]:
    return {
        "label": bank.label,
        "bank_name": bank.bank_name,
        "account_name": bank.account_name,
        "bsb": bank.bsb,
        "account_number": bank.account_number,
        "swift_code": bank.swift_code,
        "iban": bank.iban,
        "currency": bank.currency,
        "instructions": bank.instructions,
        "amount_aud": float(amount),
        "reference": reference,
    }


def _fallback_bank() -> BankAccountDetails:
    return BankAccountDetails(
        label=os.getenv("MANUAL_PAYMENT_BANK_LABEL", "Validation360 Bank Transfer"),
        bank_name=os.getenv("MANUAL_PAYMENT_BANK_NAME", "Manual bank details pending"),
        account_name=os.getenv("MANUAL_PAYMENT_ACCOUNT_NAME", "Validation360"),
        bsb=os.getenv("MANUAL_PAYMENT_BSB", ""),
        account_number=os.getenv("MANUAL_PAYMENT_ACCOUNT_NUMBER", "Contact support for account number"),
        swift_code=os.getenv("MANUAL_PAYMENT_SWIFT", ""),
        iban=os.getenv("MANUAL_PAYMENT_IBAN", ""),
        currency=os.getenv("MANUAL_PAYMENT_CURRENCY", "AUD"),
        instructions=os.getenv("MANUAL_PAYMENT_INSTRUCTIONS", "Use the payment reference as your bank transfer description."),
        is_active=True,
    )


def get_active_bank_details(session) -> BankAccountDetails:
    bank = session.query(BankAccountDetails).filter(BankAccountDetails.is_active.is_(True)).order_by(desc(BankAccountDetails.created_at)).first()
    if bank:
        return bank

    bank = _fallback_bank()
    session.add(bank)
    session.flush()
    return bank


def _user_initials(user: Dict[str, Any]) -> str:
    name_parts = [
        (user.get("first_name") or "").strip(),
        (user.get("last_name") or "").strip(),
    ]
    initials = "".join(part[0] for part in name_parts if part).upper()
    if initials:
        return re.sub(r"[^A-Z0-9]", "", initials)[:4] or "MP"

    email = (user.get("email") or "").strip()
    email_name = email.split("@", 1)[0]
    email_initials = "".join(part[0] for part in re.split(r"[^A-Za-z0-9]+", email_name) if part).upper()
    return re.sub(r"[^A-Z0-9]", "", email_initials)[:4] or "MP"


def _generate_reference(session, user: Dict[str, Any]) -> str:
    prefix = _user_initials(user)
    year = datetime.now(timezone.utc).year
    count = session.query(func.count(ManualPaymentRequest.id)).filter(
        ManualPaymentRequest.payment_reference.like(f"{prefix}-{year}-%")
    ).scalar() or 0

    for offset in range(1, 20):
        reference = f"{prefix}-{year}-{count + offset:05d}"
        exists = session.query(ManualPaymentRequest.id).filter(
            ManualPaymentRequest.payment_reference == reference
        ).first()
        if not exists:
            return reference

    return f"{prefix}-{year}-{uuid.uuid4().hex[:8].upper()}"


def _reference_is_available(session, user: Dict[str, Any], reference: str) -> bool:
    prefix = _user_initials(user)
    year = datetime.now(timezone.utc).year
    if not re.fullmatch(rf"{re.escape(prefix)}-{year}-[A-Z0-9]+", reference or ""):
        return False
    return not session.query(ManualPaymentRequest.id).filter(
        ManualPaymentRequest.payment_reference == reference
    ).first()


def _resolve_payment_values(data: Dict[str, Any]) -> Tuple[Decimal, int, Optional[str]]:
    stripe_price_id = (data.get("stripe_price_id") or "").strip()
    plan = get_active_plan_by_price_id(stripe_price_id) if stripe_price_id else None

    if plan:
        if plan.get("plan_type") == "subscription":
            raise ValueError("Manual payment requests are currently available for one-off credit bundles only.")
        amount = Decimal(plan["price_cents"]) / Decimal(100)
        credits = int(plan["credits"])
        plan_reference = plan.get("name") or plan.get("stripe_price_id")
    else:
        amount = _money(data.get("requested_amount_aud"))
        credits = int(data.get("credits_requested") or 0)
        plan_reference = (data.get("plan_reference") or "").strip() or None

    if credits <= 0:
        raise ValueError("credits_requested must be greater than 0")

    return amount, credits, plan_reference


def _state_log(session, request_id, from_status, to_status, actor_id, actor_type, notes=None):
    session.add(ManualPaymentStateLog(
        request_id=request_id,
        from_status=from_status,
        to_status=to_status,
        actor_id=actor_id,
        actor_type=actor_type,
        notes=notes,
    ))


def preview_manual_payment_request(
    user: Dict[str, Any],
    data: Dict[str, Any],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    session = SessionLocal()
    try:
        amount, credits, plan_reference = _resolve_payment_values(data)
        reference = _generate_reference(session, user)
        deadline = datetime.now(timezone.utc) + timedelta(days=int(os.getenv("MANUAL_PAYMENT_TTL_DAYS", "7")))
        bank = get_active_bank_details(session)

        return {
            "payment_reference": reference,
            "credits_requested": credits,
            "plan_reference": plan_reference,
            "proof_deadline": _iso(deadline),
            "bank_details": _bank_to_dict(bank, amount, reference),
        }, None
    except ValueError as e:
        session.rollback()
        return None, str(e)
    except Exception as e:
        session.rollback()
        logger.exception("[manual-payments] Failed to preview request: %s", e)
        return None, "Failed to load manual payment details."
    finally:
        session.close()


def create_manual_payment_request(
    user: Dict[str, Any],
    data: Dict[str, Any],
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
    session = SessionLocal()
    try:
        user_id = _as_uuid(user["id"])
        amount, credits, plan_reference = _resolve_payment_values(data)

        active_count = session.query(func.count(ManualPaymentRequest.id)).filter(
            ManualPaymentRequest.user_id == user_id,
            ManualPaymentRequest.status.in_(ACTIVE_USER_STATUSES),
        ).scalar() or 0
        if active_count >= MAX_ACTIVE_MANUAL_REQUESTS:
            return None, f"You can have up to {MAX_ACTIVE_MANUAL_REQUESTS} manual payment requests awaiting review."

        preferred_reference = (data.get("payment_reference") or "").strip().upper()
        if preferred_reference:
            if not _reference_is_available(session, user, preferred_reference):
                return None, "This payment reference is no longer available. Please reopen the bank transfer details and submit again."
            reference = preferred_reference
        else:
            reference = _generate_reference(session, user)
        deadline = datetime.now(timezone.utc) + timedelta(days=int(os.getenv("MANUAL_PAYMENT_TTL_DAYS", "7")))
        request_row = ManualPaymentRequest(
            user_id=user_id,
            requested_amount_aud=amount,
            credits_requested=credits,
            plan_reference=plan_reference,
            status="AWAITING_PROOF",
            proof_deadline=deadline,
            payment_reference=reference,
            ip_address=ip_address,
            user_agent=user_agent,
        )
        session.add(request_row)
        session.flush()
        _state_log(session, request_row.id, None, "AWAITING_PROOF", user_id, "user", "Manual payment request created")
        bank = get_active_bank_details(session)
        session.commit()

        log_audit(
            user_id=str(user_id),
            action_type="MANUAL_PAYMENT_REQUESTED",
            description=f"Manual payment request created: {reference}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={"request_id": str(request_row.id), "payment_reference": reference, "credits_requested": credits, "amount_aud": float(amount)},
        )

        return {
            "request_id": str(request_row.id),
            "payment_reference": reference,
            "status": request_row.status,
            "proof_deadline": _iso(deadline),
            "bank_details": _bank_to_dict(bank, amount, reference),
        }, None
    except ValueError as e:
        session.rollback()
        return None, str(e)
    except Exception as e:
        session.rollback()
        logger.exception("[manual-payments] Failed to create request: %s", e)
        return None, "Failed to create manual payment request."
    finally:
        session.close()


def list_user_manual_payment_requests(user_id: Any) -> List[Dict[str, Any]]:
    session = SessionLocal()
    try:
        uid = _as_uuid(user_id)
        rows = session.query(ManualPaymentRequest).filter(
            ManualPaymentRequest.user_id == uid
        ).order_by(desc(ManualPaymentRequest.created_at)).all()
        return [_request_to_dict(row) for row in rows]
    finally:
        session.close()


def get_user_manual_payment_request(user_id: Any, request_id: Any) -> Optional[Dict[str, Any]]:
    session = SessionLocal()
    try:
        row = session.query(ManualPaymentRequest).filter(
            ManualPaymentRequest.id == _as_uuid(request_id),
            ManualPaymentRequest.user_id == _as_uuid(user_id),
        ).first()
        if not row:
            return None
        bank = get_active_bank_details(session)
        payload = _request_to_dict(row)
        payload["bank_details"] = _bank_to_dict(bank, Decimal(row.requested_amount_aud), row.payment_reference)
        return payload
    finally:
        session.close()


def submit_transaction_details(
    user_id: Any,
    request_id: Any,
    data: Dict[str, Any],
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    session = SessionLocal()
    try:
        uid = _as_uuid(user_id)
        rid = _as_uuid(request_id)
        transaction_id = (data.get("transaction_id") or "").strip()
        if not transaction_id:
            return None, "transaction_id is required", 400

        request_row = session.query(ManualPaymentRequest).filter(
            ManualPaymentRequest.id == rid,
            ManualPaymentRequest.user_id == uid,
        ).with_for_update().first()
        if not request_row:
            return None, "Manual payment request not found", 404
        if request_row.status not in ("AWAITING_PROOF", "UNDER_REVIEW"):
            return None, f"Cannot submit transaction details for status {request_row.status}", 400

        transaction_date = None
        raw_date = (data.get("transaction_date") or "").strip()
        if raw_date:
            try:
                transaction_date = datetime.fromisoformat(raw_date.replace("Z", "+00:00"))
            except ValueError:
                return None, "transaction_date must be an ISO date", 400

        proof = ManualPaymentProof(
            request_id=rid,
            uploaded_by=uid,
            transaction_id=transaction_id,
            transaction_date=transaction_date,
            payer_name=(data.get("payer_name") or "").strip() or None,
            payment_method=(data.get("payment_method") or "bank_transfer").strip() or "bank_transfer",
            notes=(data.get("notes") or "").strip() or None,
            proof_status="PENDING",
        )
        previous_status = request_row.status
        request_row.status = "UNDER_REVIEW"
        request_row.updated_at = datetime.now(timezone.utc)
        session.add(proof)
        session.flush()
        _state_log(session, rid, previous_status, "UNDER_REVIEW", uid, "user", f"Transaction ID submitted: {transaction_id}")
        session.commit()

        log_audit(
            user_id=str(uid),
            action_type="MANUAL_PAYMENT_TRANSACTION_SUBMITTED",
            description=f"Manual payment transaction submitted for {request_row.payment_reference}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={"request_id": str(rid), "submission_id": str(proof.id), "transaction_id": transaction_id},
        )

        return {
            "submission_id": str(proof.id),
            "transaction_id": transaction_id,
            "transaction_date": _iso(transaction_date),
            "payer_name": proof.payer_name,
            "payment_method": proof.payment_method,
            "notes": proof.notes,
            "status": proof.proof_status,
            "request_status": request_row.status,
        }, None, 200
    except IntegrityError:
        session.rollback()
        return None, "This transaction ID has already been submitted.", 409
    except Exception as e:
        session.rollback()
        logger.exception("[manual-payments] Failed to submit transaction details: %s", e)
        return None, "Failed to submit transaction details.", 500
    finally:
        session.close()


def cancel_manual_payment_request(user_id: Any, request_id: Any, ip_address: Optional[str], user_agent: Optional[str]) -> Tuple[bool, str, int]:
    session = SessionLocal()
    try:
        uid = _as_uuid(user_id)
        row = session.query(ManualPaymentRequest).filter(
            ManualPaymentRequest.id == _as_uuid(request_id),
            ManualPaymentRequest.user_id == uid,
        ).with_for_update().first()
        if not row:
            return False, "Manual payment request not found", 404
        if row.status != "AWAITING_PROOF":
            return False, "Only requests awaiting proof can be cancelled.", 400

        previous_status = row.status
        row.status = "CANCELLED"
        row.updated_at = datetime.now(timezone.utc)
        _state_log(session, row.id, previous_status, "CANCELLED", uid, "user", "User cancelled manual payment request")
        session.commit()

        log_audit(
            user_id=str(uid),
            action_type="MANUAL_PAYMENT_CANCELLED",
            description=f"Manual payment request cancelled: {row.payment_reference}",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={"request_id": str(row.id), "payment_reference": row.payment_reference},
        )
        return True, "Manual payment request cancelled", 200
    except Exception as e:
        session.rollback()
        logger.exception("[manual-payments] Failed to cancel request: %s", e)
        return False, "Failed to cancel manual payment request.", 500
    finally:
        session.close()
