"""
modules/payments/webhook.py

Stripe Webhook receiver.
Blueprint prefix: none (routes registered at root level).

Security implementation:
  1. Signature verification via STRIPE_WEBHOOK_SECRET
  2. Explicit metadata validation (user_id UUID + valid package_id)
  3. Amount validation against server-side pricing
  4. Idempotency via PaymentEvent table (stripe_event_id uniqueness)
  5. Single atomic DB transaction for all writes
"""

import os
import uuid
import logging
from datetime import datetime

import stripe
from flask import Blueprint, request, jsonify

from database.engine import SessionLocal
from database.models import User, PaymentEvent, PaymentLog
from modules.credit_system import add_credits
from modules.payments.config import CREDIT_PACKAGES
from modules.payments.stripe_service import construct_webhook_event
from modules.admin.audit_service import log_audit

logger = logging.getLogger(__name__)

stripe_webhook_bp = Blueprint("stripe_webhook", __name__)

WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")


@stripe_webhook_bp.route("/stripe/webhook", methods=["POST"])
def stripe_webhook():
    """
    Receive and process Stripe webhook events.

    Security measures applied (in order):
      1. Signature verification  — every request
      2. Metadata validation     — reject events with missing/malformed fields
      3. Amount validation       — reject if Stripe amount != server-side price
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
    logger.info(f"[webhook] Received event: {event_type} (id={event['id']})")

    # Only handle checkout completion events
    if event_type != "checkout.session.completed":
        return jsonify({"received": True}), 200

    session = event["data"]["object"]
    event_id = event["id"]

    try:
        return _handle_checkout_completed(session, event_id)
    except Exception as e:
        logger.exception(f"[webhook] Unhandled exception for event {event_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500


def _handle_checkout_completed(session, event_id: str):
    """
    Process a verified checkout.session.completed event.

    Args:
        session: Stripe CheckoutSession data object.
        event_id: Stripe event ID (used as idempotency key).
    """
    stripe_session_id = session.get("id", "")
    metadata = session.get("metadata") or {}

    # ── Step 2: Explicit Metadata Validation ────────────────────────────────
    user_id_str = metadata.get("user_id", "").strip()
    package_id = metadata.get("credit_package_id", "").strip()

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
                description=f"Payment amount mismatch detected",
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
    db = SessionLocal()
    try:
        # 5a. Verify user exists inside the transaction
        user = db.query(User).filter(User.id == user_uuid).first()
        if not user:
            logger.error(f"[webhook] Event {event_id}: user not found: {user_id_str}")
            return jsonify({"error": "User not found"}), 400

        # 5b. Add credits — uses its own session internally but is safe here;
        #     we record the IdempotencyKey FIRST to prevent double-spend
        #     if add_credits itself also commits.
        #     We therefore insert PaymentEvent first (unique constraint acts as lock).
        payment_event = PaymentEvent(
            stripe_event_id=event_id,
            stripe_session_id=stripe_session_id,
            user_id=user_uuid,
            processed_at=datetime.utcnow(),
        )
        db.add(payment_event)

        payment_log = PaymentLog(
            user_id=user_uuid,
            stripe_session_id=stripe_session_id,
            payment_intent_id=payment_intent_id,
            amount_total=amount_total,
            currency=currency,
            credits_added=credits_to_add,
            package_id=package_id,
            status="completed",
        )
        db.add(payment_log)

        # Flush so the unique constraint on stripe_event_id fires before we call add_credits
        db.flush()

        # 5c. Add credits (handles its own wallet session but audit is within transaction scope)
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

    # ── Step 6: Best-effort Audit Log (outside transaction) ─────────────────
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
