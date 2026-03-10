"""
modules/payments/webhook.py

Stripe Webhook receiver.
Blueprint prefix: none (routes registered at root level).

Security implementation:
  1. Signature verification via STRIPE_WEBHOOK_SECRET
  2. Explicit metadata validation (user_id UUID + valid package_id)
  3. Amount validation against server-side pricing (checkout.session.completed only)
  4. Idempotency via PaymentEvent table (stripe_event_id uniqueness)
  5. Single atomic DB transaction for all writes

Events handled:
  checkout.session.completed         → status=completed, credits added
  payment_intent.payment_failed      → status=failed, failure_reason stored
  checkout.session.expired           → status=expired
  checkout.session.async_payment_failed → status=failed, failure_reason stored
"""

import os
import uuid
import logging
from datetime import datetime, timezone

import stripe
from flask import Blueprint, request, jsonify

from database.engine import SessionLocal
from database.models import User, PaymentEvent, PaymentLog, PaymentTransaction, PaymentWebhookRaw
from modules.credit_system import add_credits
from modules.payments.config import CREDIT_PACKAGES
from modules.payments.stripe_service import construct_webhook_event
from modules.admin.audit_service import log_audit

logger = logging.getLogger(__name__)

stripe_webhook_bp = Blueprint("stripe_webhook", __name__)

WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")

# Stripe events we care about
_HANDLED_EVENTS = {
    "checkout.session.completed",
    "payment_intent.payment_failed",
    "checkout.session.expired",
    "checkout.session.async_payment_failed",
}


@stripe_webhook_bp.route("/stripe/webhook", methods=["POST"])
def stripe_webhook():
    """
    Receive and process Stripe webhook events.

    Security measures applied (in order):
      1. Signature verification  — every request
      2. Metadata validation     — reject events with missing/malformed fields
      3. Amount validation       — only for checkout.session.completed
      4. Idempotency check       — skip already-processed events
      5. Atomic DB transaction   — PaymentEvent + PaymentLog + add_credits in one commit

    Returns:
        HTTP 200 on success or duplicate event
        HTTP 400 on signature/validation failure
        HTTP 500 on unexpected error
    """
    payload = request.get_data()  # Raw bytes — must NOT be pre-parsed
    sig_header = request.headers.get("Stripe-Signature", "")

    # ── Step 1: Verify Stripe Signature ─────────────────────────────────────
    try:
        event = construct_webhook_event(payload, sig_header, WEBHOOK_SECRET)
    except stripe.error.SignatureVerificationError:
        logger.warning("[webhook] Invalid Stripe signature — request rejected")
        return jsonify({"error": "Invalid signature"}), 400
    except (ValueError, stripe.error.StripeError) as e:
        logger.error(f"[webhook] Webhook construction error: {e}")
        return jsonify({"error": "Webhook error"}), 400

    event_type = event["type"]
    event_id = event["id"]
    logger.info(f"[webhook] Received event: {event_type} (id={event_id})")

    # ── Step 2: Write raw event to dead-letter queue (best-effort) ─────────────────
    # Append-only — one row per delivery attempt. Never blocks payment processing.
    try:
        _write_webhook_raw(event_id, event_type, dict(event))
    except Exception as raw_err:
        logger.warning(f"[webhook] PaymentWebhookRaw insert failed (non-critical): {raw_err}")

    # Silently acknowledge events we don't handle
    if event_type not in _HANDLED_EVENTS:
        _update_webhook_raw_status(event_id, "skipped")
        return jsonify({"received": True}), 200

    data_object = event["data"]["object"]

    try:
        if event_type == "checkout.session.completed":
            return _handle_checkout_completed(data_object, event_id, event_type)
        elif event_type in ("payment_intent.payment_failed", "checkout.session.async_payment_failed"):
            return _handle_payment_failed(data_object, event_id, event_type)
        elif event_type == "checkout.session.expired":
            return _handle_checkout_expired(data_object, event_id, event_type)
    except Exception as e:
        _update_webhook_raw_status(event_id, "failed", str(e))
        logger.exception(f"[webhook] Unhandled exception for event {event_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500

    return jsonify({"received": True}), 200

def _handle_checkout_completed(session, event_id: str, event_type: str = "checkout.session.completed"):
    """
    Process a verified checkout.session.completed event.

    Args:
        session: Stripe CheckoutSession data object.
        event_id: Stripe event ID (used as idempotency key).
        event_type: Stripe event type string (stored on PaymentEvent for debugging).
    """
    stripe_session_id = session.get("id", "")
    metadata = session.get("metadata") or {}

    # ── Step 2: Explicit Metadata Validation ────────────────────────────────
    user_id_str = metadata.get("user_id", "").strip()
    package_id = metadata.get("credit_package_id", "").strip()
    payment_id_str = metadata.get("payment_id", "").strip()

    if not user_id_str:
        logger.error(f"[webhook] Event {event_id}: missing user_id in metadata")
        return jsonify({"error": "Missing user_id metadata"}), 400

    try:
        user_uuid = uuid.UUID(user_id_str)  # Validate UUID format
    except ValueError:
        logger.error(f"[webhook] Event {event_id}: invalid user_id UUID: {user_id_str!r}")
        return jsonify({"error": "Invalid user_id in metadata"}), 400

    if not package_id or package_id not in CREDIT_PACKAGES:
        logger.error(f"[webhook] Event {event_id}: invalid credit_package_id: {package_id!r}")
        return jsonify({"error": "Invalid credit_package_id metadata"}), 400

    package = CREDIT_PACKAGES[package_id]

    # ── Step 3: Amount Validation ────────────────────────────────────────────
    amount_total = session.get("amount_total")
    expected_cents = package["price_cents"]

    if amount_total != expected_cents:
        msg = (
            f"Amount mismatch for event {event_id}: "
            f"received={amount_total} expected={expected_cents} "
            f"user={user_id_str} package={package_id}"
        )
        logger.error(f"[webhook] SECURITY_ALERT — {msg}")
        try:
            log_audit(
                user_id=user_id_str,
                action_type="SECURITY_ALERT",
                description="Payment amount mismatch detected",
                metadata={
                    "event_id": event_id,
                    "received_cents": amount_total,
                    "expected_cents": expected_cents,
                    "package_id": package_id,
                },
            )
        except Exception:
            pass
        return jsonify({"error": "Payment amount mismatch"}), 400

    credits_to_add = package["credits"]
    currency = session.get("currency", "").lower()
    payment_intent_id = session.get("payment_intent", "") or ""
    # payment_method_types is a list like ["card"] — grab the first entry
    payment_method_types = session.get("payment_method_types") or []
    stripe_payment_method_type = payment_method_types[0] if payment_method_types else None

    # ── Step 4: Idempotency Check ────────────────────────────────────────────
    db = SessionLocal()
    try:
        existing = db.query(PaymentEvent).filter(
            PaymentEvent.stripe_event_id == event_id
        ).first()
        if existing:
            logger.info(f"[webhook] Duplicate event {event_id} — skipping (already processed)")
            return jsonify({"received": True}), 200
    finally:
        db.close()

    # ── Step 5: Single Atomic DB Transaction ─────────────────────────────────
    # IMPORTANT: Keep this block CLEAN — only PaymentEvent + PaymentLog + add_credits.
    # PaymentTransaction status is updated OUTSIDE this block (Step 6) to ensure
    # it can never cause a rollback that prevents credits from being added.
    db = SessionLocal()
    try:
        # 5a. Verify user exists inside the transaction
        user = db.query(User).filter(User.id == user_uuid).first()
        if not user:
            logger.error(f"[webhook] Event {event_id}: user not found: {user_id_str}")
            return jsonify({"error": "User not found"}), 400

        # 5b. Resolve PaymentTransaction early to link events and logs
        pt = _resolve_payment_transaction(db, payment_id_str, stripe_session_id, payment_intent_id)

        # 5c. Insert PaymentEvent — unique constraint on stripe_event_id acts as
        #     a distributed idempotency lock, preventing double-spend.
        payment_event = PaymentEvent(
            stripe_event_id=event_id,
            stripe_session_id=stripe_session_id,
            payment_transaction_id=pt.id if pt else None,
            user_id=user_uuid,
            event_type=event_type,
            processed_at=datetime.now(timezone.utc),
        )
        db.add(payment_event)

        # 5d. Insert PaymentLog (audit trail)
        payment_log = PaymentLog(
            user_id=user_uuid,
            payment_transaction_id=pt.id if pt else None,
            stripe_session_id=stripe_session_id,
            credits_added=credits_to_add,
            status="completed",
        )
        db.add(payment_log)

        # 5e. Flush — fires the unique constraint before add_credits so any
        #     duplicate-event race condition is caught here, not silently.
        db.flush()

        # 5e. Add credits
        credit_success = add_credits(
            client_id=user_id_str,
            amount=credits_to_add,
            reason="PURCHASE",
            reference_id=None,
        )

        if not credit_success:
            raise RuntimeError(f"add_credits returned False for user {user_id_str}")

        db.commit()
        logger.info(
            f"[webhook] Payment processed: user={user_id_str} "
            f"package={package_id} credits={credits_to_add} event={event_id}"
        )

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] Transaction failed for event {event_id}: {e}")
        return jsonify({"error": "Payment processing failed"}), 500
    finally:
        db.close()

    # ── Step 6: Update PaymentTransaction status (best-effort, own session) ──
    # Runs OUTSIDE the atomic block so it can NEVER cause credits to be blocked.
    _update_payment_transaction_standalone(
        payment_id_str=payment_id_str,
        stripe_session_id=stripe_session_id,
        payment_intent_id=payment_intent_id,
        status="completed",
        stripe_payment_method_type=stripe_payment_method_type,
    )

    # ── Step 7: Best-effort Audit Log ────────────────────────────────────────
    try:
        log_audit(
            user_id=user_id_str,
            action_type="PAYMENT_SUCCESS",
            description=f"Payment completed: {credits_to_add} credits added via package '{package_id}'",
            metadata={
                "event_id": event_id,
                "stripe_session_id": stripe_session_id,
                "payment_intent_id": payment_intent_id,
                "package_id": package_id,
                "credits_added": credits_to_add,
                "amount_total_cents": amount_total,
                "currency": currency,
            },
        )
    except Exception as audit_err:
        logger.warning(f"[webhook] Audit log failed for event {event_id}: {audit_err}")

    return jsonify({"received": True}), 200


def _handle_payment_failed(data_object, event_id: str, event_type: str):
    """
    Handle payment_intent.payment_failed and checkout.session.async_payment_failed.

    For payment_intent.payment_failed:
      data_object is a PaymentIntent — we look up the PaymentTransaction by payment_intent_id.

    For checkout.session.async_payment_failed:
      data_object is a CheckoutSession — we look up by stripe_session_id.
    """
    # ── Idempotency ──────────────────────────────────────────────────────────
    db = SessionLocal()
    try:
        existing = db.query(PaymentEvent).filter(
            PaymentEvent.stripe_event_id == event_id
        ).first()
        if existing:
            logger.info(f"[webhook] Duplicate event {event_id} — skipping")
            return jsonify({"received": True}), 200
    finally:
        db.close()

    # ── Extract failure reason and identifiers ───────────────────────────────
    if event_type == "payment_intent.payment_failed":
        # data_object is a PaymentIntent
        payment_intent_id = data_object.get("id", "")
        stripe_session_id = None
        last_error = data_object.get("last_payment_error") or {}
        failure_reason = last_error.get("message") or "Payment failed"
        user_id_str = (data_object.get("metadata") or {}).get("user_id", "")
        payment_id_str = (data_object.get("metadata") or {}).get("payment_id", "")
    else:
        # checkout.session.async_payment_failed — data_object is a CheckoutSession
        stripe_session_id = data_object.get("id", "")
        payment_intent_id = data_object.get("payment_intent", "") or ""
        metadata = data_object.get("metadata") or {}
        user_id_str = metadata.get("user_id", "")
        payment_id_str = metadata.get("payment_id", "")
        failure_reason = "Async payment failed"

    logger.info(
        f"[webhook] Payment failed event={event_id} "
        f"user={user_id_str} reason={failure_reason!r}"
    )

    # ── Resolve user UUID (best-effort) ─────────────────────────────────────
    user_uuid = _safe_parse_uuid(user_id_str)

    # ── Record idempotency event (own clean session) ───────────────────────
    if user_uuid:
        db = SessionLocal()
        try:
            # Resolve transaction to link the failure event
            pt = _resolve_payment_transaction(db, payment_id_str, stripe_session_id, payment_intent_id)

            payment_event = PaymentEvent(
                stripe_event_id=event_id,
                stripe_session_id=stripe_session_id or "",
                payment_transaction_id=pt.id if pt else None,
                user_id=user_uuid,
                processed_at=datetime.now(timezone.utc),
            )
            db.add(payment_event)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.warning(f"[webhook] PaymentEvent insert failed for failed event {event_id}: {e}")
        finally:
            db.close()

    # ── Update PaymentTransaction (standalone, own session) ────────────────
    _update_payment_transaction_standalone(
        payment_id_str=payment_id_str,
        stripe_session_id=stripe_session_id or "",
        payment_intent_id=payment_intent_id,
        status="failed",
        failure_reason=failure_reason,
    )

    # ── Audit log ────────────────────────────────────────────────────────────
    try:
        log_audit(
            user_id=user_id_str or "unknown",
            action_type="PAYMENT_FAILED",
            description=f"Payment failed: {failure_reason}",
            metadata={
                "event_id": event_id,
                "event_type": event_type,
                "stripe_session_id": stripe_session_id,
                "payment_intent_id": payment_intent_id,
                "failure_reason": failure_reason,
            },
        )
    except Exception as audit_err:
        logger.warning(f"[webhook] Audit log failed for event {event_id}: {audit_err}")

    return jsonify({"received": True}), 200


def _handle_checkout_expired(session, event_id: str):
    """
    Handle checkout.session.expired — mark the payment as expired.
    """
    stripe_session_id = session.get("id", "")
    metadata = session.get("metadata") or {}
    user_id_str = metadata.get("user_id", "")
    payment_id_str = metadata.get("payment_id", "")

    logger.info(f"[webhook] Checkout session expired: {stripe_session_id} event={event_id}")

    # ── Idempotency ──────────────────────────────────────────────────────────
    db = SessionLocal()
    try:
        existing = db.query(PaymentEvent).filter(
            PaymentEvent.stripe_event_id == event_id
        ).first()
        if existing:
            logger.info(f"[webhook] Duplicate event {event_id} — skipping")
            return jsonify({"received": True}), 200
    finally:
        db.close()

    user_uuid = _safe_parse_uuid(user_id_str)

    # ── Record idempotency event (own clean session) ───────────────────────
    if user_uuid:
        db = SessionLocal()
        try:
            # Resolve transaction to link the expiry event
            pt = _resolve_payment_transaction(db, payment_id_str, stripe_session_id, None)

            payment_event = PaymentEvent(
                stripe_event_id=event_id,
                stripe_session_id=stripe_session_id,
                payment_transaction_id=pt.id if pt else None,
                user_id=user_uuid,
                processed_at=datetime.now(timezone.utc),
            )
            db.add(payment_event)
            db.commit()
        except Exception as e:
            db.rollback()
            logger.warning(f"[webhook] PaymentEvent insert failed for expired event {event_id}: {e}")
        finally:
            db.close()

    # ── Update PaymentTransaction (standalone, own session) ────────────────
    _update_payment_transaction_standalone(
        payment_id_str=payment_id_str,
        stripe_session_id=stripe_session_id,
        status="expired",
    )

    # ── Audit log ────────────────────────────────────────────────────────────
    try:
        log_audit(
            user_id=user_id_str or "unknown",
            action_type="PAYMENT_EXPIRED",
            description="Checkout session expired",
            metadata={
                "event_id": event_id,
                "stripe_session_id": stripe_session_id,
            },
        )
    except Exception as audit_err:
        logger.warning(f"[webhook] Audit log failed for event {event_id}: {audit_err}")

    return jsonify({"received": True}), 200


# ── Private Helpers ──────────────────────────────────────────────────────────

def _safe_parse_uuid(value: str):
    """Return a UUID object or None if parsing fails."""
    try:
        return uuid.UUID(value.strip()) if value else None
    except (ValueError, AttributeError):
        return None


def _resolve_payment_transaction(db, payment_id_str: str, stripe_session_id: str, payment_intent_id):
    """
    Try to find a PaymentTransaction by payment_id (metadata), then
    by stripe_session_id, then by payment_intent_id.
    Returns the ORM instance or None.
    """
    if payment_id_str:
        pt_uuid = _safe_parse_uuid(payment_id_str)
        if pt_uuid:
            pt = db.query(PaymentTransaction).filter(
                PaymentTransaction.id == pt_uuid
            ).first()
            if pt:
                return pt

    if stripe_session_id:
        pt = db.query(PaymentTransaction).filter(
            PaymentTransaction.stripe_session_id == stripe_session_id
        ).first()
        if pt:
            return pt

    if payment_intent_id:
        pt = db.query(PaymentTransaction).filter(
            PaymentTransaction.payment_intent_id == payment_intent_id
        ).first()
        if pt:
            return pt

    return None


def _update_payment_transaction_standalone(
    payment_id_str: str,
    stripe_session_id: str,
    status: str,
    payment_intent_id: str | None = None,
    failure_reason: str | None = None,
) -> None:
    """
    Update PaymentTransaction status using its OWN dedicated session.

    Must NEVER be called inside an open SQLAlchemy session/transaction — use
    this as a best-effort step AFTER the critical atomic block has committed.

    Separation rationale:
      Calling db.query(PaymentTransaction) inside a session that already has
      staged (unflushed) PaymentEvent / PaymentLog objects triggers SQLAlchemy's
      autoflush. If that flush fails for any reason the entire transaction
      (including credit addition) would roll back. Moving this update outside
      the atomic block prevents that race completely.
    """
    db = SessionLocal()
    try:
        pt = _resolve_payment_transaction(db, payment_id_str, stripe_session_id, payment_intent_id)
        if pt:
            pt.status = status
            pt.updated_at = datetime.now(timezone.utc)
            if status == "completed":
                pt.completed_at = datetime.now(timezone.utc)
            if payment_intent_id:
                pt.payment_intent_id = payment_intent_id
            if failure_reason is not None:
                pt.failure_reason = failure_reason
            db.commit()
            logger.info(
                f"[webhook] PaymentTransaction updated: id={payment_id_str} "
                f"session={stripe_session_id} status={status}"
            )
        else:
            logger.warning(
                f"[webhook] _update_payment_transaction_standalone: "
                f"no record found for payment_id={payment_id_str} session={stripe_session_id}"
            )
    except Exception as e:
        db.rollback()
        logger.warning(
            f"[webhook] _update_payment_transaction_standalone failed "
            f"(non-critical, credits were already added): {e}"
        )
    finally:
        db.close()


def _write_webhook_raw(stripe_event_id: str, event_type: str, payload: dict) -> None:
    """
    Insert one row into payment_webhooks_raw for every webhook delivery attempt.

    Append-only — NOT unique on stripe_event_id so Stripe retries give us
    multiple rows for the same event, providing a full delivery audit trail.
    Failures here must never propagate to the caller.
    """
    db = SessionLocal()
    try:
        row = PaymentWebhookRaw(
            stripe_event_id=stripe_event_id,
            event_type=event_type,
            payload=payload,
            processing_status="received",
        )
        db.add(row)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.warning(f"[webhook] _write_webhook_raw failed: {e}")
    finally:
        db.close()


def _update_webhook_raw_status(
    stripe_event_id: str,
    status: str,
    error_message: str | None = None,
) -> None:
    """
    Update the most recent payment_webhooks_raw row for stripe_event_id
    to reflect whether processing succeeded, was skipped, or failed.
    Best-effort only — failure here is logged and suppressed.
    """
    db = SessionLocal()
    try:
        row = (
            db.query(PaymentWebhookRaw)
            .filter(PaymentWebhookRaw.stripe_event_id == stripe_event_id)
            .order_by(PaymentWebhookRaw.received_at.desc())
            .first()
        )
        if row:
            row.processing_status = status
            if error_message:
                row.error_message = error_message
            db.commit()
    except Exception as e:
        db.rollback()
        logger.warning(f"[webhook] _update_webhook_raw_status failed: {e}")
    finally:
        db.close()
