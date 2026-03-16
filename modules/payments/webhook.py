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
from datetime import datetime, timezone, timedelta

from sqlalchemy import func
import stripe
from flask import Blueprint, request, jsonify

from database.engine import SessionLocal
from database.models import User, PaymentEvent, PaymentLog, PaymentTransaction, PaymentWebhookRaw, CreditWallet, CreditLedger, Subscription, StripePrice
from modules.credit_system import add_credits
from modules.payments.stripe_service import construct_webhook_event
from modules.payments.stripe_sync import get_active_plan_by_price_id, get_active_plan_by_product_id, _to_plan_dict
from modules.admin.audit_service import log_audit
from modules.payments.subscription_service import allocate_subscription_credits

logger = logging.getLogger(__name__)

stripe_webhook_bp = Blueprint("stripe_webhook", __name__)

WEBHOOK_SECRET = os.getenv("STRIPE_WEBHOOK_SECRET", "")

# Stripe events we care about
_HANDLED_EVENTS = {
    "checkout.session.completed",
    "payment_intent.payment_failed",
    "checkout.session.expired",
    "checkout.session.async_payment_failed",
    "invoice.paid",
    "customer.subscription.deleted",
    "customer.subscription.updated",
    "customer.created",
    "customer.updated",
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

    # ── Step 3: Route to specific handlers ─────────────────────────────────
    data_object = event["data"]["object"]
    
    try:
        if event_type == "checkout.session.completed":
            return _handle_checkout_completed(event_id, event_type, data_object)
        elif event_type in ("payment_intent.payment_failed", "checkout.session.async_payment_failed"):
            return _handle_payment_failed(event_id, event_type, data_object)
        elif event_type == "checkout.session.expired":
            return _handle_checkout_expired(event_id, event_type, data_object)
        elif event_type == "invoice.paid":
            return _handle_invoice_paid(event_id, event_type, data_object)
        elif event_type == "customer.subscription.deleted":
            return _handle_subscription_deleted(event_id, event_type, data_object)
        elif event_type == "customer.subscription.updated":
            return _handle_subscription_updated(event_id, event_type, data_object)
        elif event_type in ["customer.created", "customer.updated"]:
            return _handle_customer_sync(event_id, event_type, data_object)
    except Exception as e:
        _update_webhook_raw_status(event_id, "failed", str(e))
        logger.exception(f"[webhook] Unhandled exception for event {event_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500

    return jsonify({"received": True}), 200

def _handle_checkout_completed(event_id: str, event_type: str, session: dict):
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

    stripe_price_id = metadata.get("stripe_price_id") or metadata.get("credit_package_id")
    
    if not stripe_price_id:
        logger.error(f"[webhook] Event {event_id}: missing stripe_price_id in metadata")
        return jsonify({"error": "Missing stripe_price_id metadata"}), 400

    plan = get_active_plan_by_price_id(stripe_price_id)
    if not plan:
        logger.error(f"[webhook] Event {event_id}: unknown or inactive stripe_price_id: {stripe_price_id!r}")
        return jsonify({"error": "Invalid stripe_price_id metadata"}), 400

    # ── Step 3: Amount Validation ────────────────────────────────────────────
    amount_total = session.get("amount_total")
    expected_cents = plan["price_cents"]

    if amount_total != expected_cents:
        msg = (
            f"Amount mismatch for event {event_id}: "
            f"received={amount_total} expected={expected_cents} "
            f"user={user_id_str} price={stripe_price_id}"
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

    credits_to_add = plan["credits"]
    currency = session.get("currency", "").lower()
    payment_intent_id = session.get("payment_intent", "") or ""
    # payment_method_types is a list like ["card"] — grab the first entry
    payment_method_types = session.get("payment_method_types") or []
    stripe_payment_method_type = payment_method_types[0] if payment_method_types else None

    # ── Step 4: Idempotency Check ────────────────────────────────────────────
    db = SessionLocal()
    try:
        # Check 1: Real webhook event already processed
        existing = db.query(PaymentEvent).filter(
            PaymentEvent.stripe_event_id == event_id
        ).first()
        if existing:
            logger.info(f"[webhook] Duplicate event {event_id} — skipping (already processed)")
            return jsonify({"received": True}), 200

        # Check 2 (KEY FIX): The status-poll fallback may have already granted credits.
        # If a poll_{session_id} sentinel exists, the poll beat the webhook. Skip credits.
        poll_sentinel_id = f"poll_{stripe_session_id}"
        poll_sentinel = db.query(PaymentEvent).filter(
            PaymentEvent.stripe_event_id == poll_sentinel_id
        ).first()
        if poll_sentinel:
            logger.info(
                f"[webhook] Event {event_id}: poll already processed session {stripe_session_id} "
                f"— webhook skipping credit grant to avoid double-spend"
            )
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

        # 5e. Credits -- branch on one-off vs subscription
        is_subscription_package = plan.get("plan_type") == "subscription"
        session_mode = session.get("mode")  # 'payment' or 'subscription'
        stripe_subscription_id = session.get("subscription") or None

        if is_subscription_package and session_mode == "subscription":
            # Subscription: allocate initial batch to subscription_credits
            allocate_subscription_credits(
                db=db,
                user_uuid=user_uuid,
                plan=plan,
                stripe_subscription_id=stripe_subscription_id,
                payment_transaction_id=str(pt.id) if pt else None,
            )
        else:
            # One-off: add to permanent available_credits
            credit_success = add_credits(
                client_id=user_id_str,
                amount=credits_to_add,
                reason="PURCHASE",
                payment_transaction_id=str(pt.id) if pt else None,
            )
            if not credit_success:
                raise RuntimeError(f"add_credits returned False for user {user_id_str}")

        db.commit()
        logger.info(
            f"[webhook] Payment processed: user={user_id_str} "
            f"price={stripe_price_id} credits={credits_to_add} event={event_id}"
        )

        # ── Step 6: Audit Logging ──────────────────────────────────────────────
        try:
            audit_action = "SUBSCRIPTION_CREATE" if is_subscription_package else "CREDIT_ADD"
            log_audit(
                user_id=user_id_str,
                action_type=audit_action,
                description=f"Payment processed: {credits_to_add} credits added ({package_id})",
                metadata={
                    "event_id": event_id,
                    "stripe_session_id": stripe_session_id,
                    "credits_added": credits_to_add,
                    "package_id": package_id,
                    "is_subscription": is_subscription_package
                },
            )
        except Exception as e:
            logger.warning(f"[webhook] log_audit failed in checkout.session.completed: {e}")

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] Transaction failed for event {event_id}: {e}")
        return jsonify({"error": "Payment processing failed"}), 500
    finally:
        db.close()

    # -- Step 6: Update PaymentTransaction status (best-effort, own session) --
    _update_payment_transaction_standalone(
        payment_id_str=payment_id_str,
        stripe_session_id=stripe_session_id,
        payment_intent_id=payment_intent_id,
        status="completed",
    )

    # -- Step 7: Best-effort Audit Log --
    try:
        log_audit(
            user_id=user_id_str,
            action_type="PAYMENT_SUCCESS",
            description=f"Payment completed: {credits_to_add} credits added via price '{stripe_price_id}'",
            metadata={
                "event_id": event_id,
                "stripe_session_id": stripe_session_id,
                "payment_intent_id": payment_intent_id,
                "stripe_price_id": stripe_price_id,
                "credits_added": credits_to_add,
                "amount_total_cents": amount_total,
                "currency": currency,
            },
        )
    except Exception as audit_err:
        logger.warning(f"[webhook] Audit log failed for event {event_id}: {audit_err}")

    return jsonify({"received": True}), 200


# ---------------------------------------------------------------------------
# Subscription helpers
# ---------------------------------------------------------------------------



# ---------------------------------------------------------------------------
# invoice.paid -- monthly renewal
# ---------------------------------------------------------------------------

def _handle_invoice_paid(event_id: str, event_type: str, data_object: dict):
    """
    Handle invoice.paid -- fires on every successful subscription renewal.
    For monthly plans: resets subscription_credits and advances next_credit_reset_date.
    For annual plans: extends subscription_end_date and resets credits for new year.
    Skips billing_reason=subscription_create (handled by checkout.session.completed).
    """
    stripe_subscription_id = data_object.get("subscription") or ""
    billing_reason = data_object.get("billing_reason", "")

    logger.info(f"[webhook] invoice.paid event={event_id} sub={stripe_subscription_id} reason={billing_reason}")

    # Idempotency
    db = SessionLocal()
    try:
        if db.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == event_id).first():
            return jsonify({"received": True}), 200
    finally:
        db.close()

    # Guard 1: Conditional skip for subscription_create
    # Only skip if credits were already granted recently (prevents double-crediting)
    # If no credits were granted recently, we MUST process this invoice (it might stay from Dashboard/API).
    is_initial_invoice = (billing_reason == "subscription_create")
    
    # Check if SUBSCRIPTION_START credits were already granted for this sub recently.
    _db_guard = SessionLocal()
    credits_already_granted = False
    try:
        if stripe_subscription_id:
            _sub_row = _db_guard.query(Subscription).filter(
                Subscription.stripe_subscription_id == stripe_subscription_id
            ).first()
            if _sub_row:
                _recent_start = _db_guard.query(CreditLedger).filter(
                    CreditLedger.subscription_id == _sub_row.id,
                    CreditLedger.reason == "SUBSCRIPTION_START",
                    CreditLedger.created_at >= datetime.now(timezone.utc) - timedelta(minutes=15)
                ).first()
                if _recent_start:
                    credits_already_granted = True
    finally:
        _db_guard.close()

    if is_initial_invoice and credits_already_granted:
        logger.info(f"[webhook] invoice.paid: skipping subscription_create invoice (credits already granted)")
        return jsonify({"received": True}), 200

    # If subscription ID is missing, we will try to map via customer_id later,
    # but we still log it.
    if not stripe_subscription_id:
        logger.warning(
            f"[webhook] invoice.paid: subscription ID is missing. "
            f"customer={data_object.get('customer')} "
            f"email={data_object.get('customer_email')} "
            f"keys={list(data_object.keys())}..."
        )


    db = SessionLocal()
    try:
        # 1. Search by subscription ID first (primary match)
        user_row = None
        if stripe_subscription_id:
            user_row = db.query(User).filter(
                User.stripe_subscription_id == stripe_subscription_id
            ).first()
        
        # 2. Robust Mapping Fallback: Search by Customer ID if sub ID not matched yet
        if not user_row:
            stripe_customer_id = data_object.get("customer")
            if stripe_customer_id:
                user_row = db.query(User).filter(User.stripe_customer_id == stripe_customer_id).first()
                if user_row:
                    user_row.stripe_subscription_id = stripe_subscription_id
                    db.flush()
                    logger.info(f"[webhook] invoice.paid: Matched user {user_row.id} via customer_id {stripe_customer_id}")

        # Email Fallback: If still not found, search by customer email on the invoice
        if not user_row:
            customer_email = data_object.get("customer_email")
            if customer_email:
                user_row = db.query(User).filter(func.lower(User.email) == func.lower(customer_email)).first()
                if user_row:
                    user_row.stripe_customer_id = data_object.get("customer")
                    user_row.stripe_subscription_id = stripe_subscription_id
                    db.flush()
                    logger.info(f"[webhook] invoice.paid: Matched user {user_row.id} via email {customer_email}")

        if not user_row:
            logger.warning(f"[webhook] invoice.paid: no user for sub={stripe_subscription_id} (email={data_object.get('customer_email')})")
            return jsonify({"received": True}), 200

        wallet = db.query(CreditWallet).filter(
            CreditWallet.client_id == user_row.id
        ).with_for_update().first()

        if not wallet:
            logger.info(f"[webhook] invoice.paid: Creating missing CreditWallet for user {user_row.id}")
            wallet = CreditWallet(
                client_id=user_row.id,
                total_credits=0,
                used_credits=0,
                available_credits=0
            )
            db.add(wallet)
            db.flush()

        # Update plan if this is a subscription update/upgrade
        lines = data_object.get("lines", {}).get("data", [])
        # The current active price is usually on the subscription line item
        sub_line = next((l for l in lines if l.get("type") == "subscription"), None)
        if not sub_line and lines:
            sub_line = lines[0]
            
        new_stripe_price_id = sub_line.get("price", {}).get("id") if sub_line else None
        
        # 1. Update Subscription and Wallet if price has changed (or on renewal)
        sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()
        
        price_row = None
        if new_stripe_price_id:
            price_row = db.query(StripePrice).filter(StripePrice.stripe_price_id == new_stripe_price_id).first()
            
            if not price_row:
                from modules.payments.stripe_sync import sync_single_product_and_prices
                try:
                    p = stripe.Price.retrieve(new_stripe_price_id)
                    if p and p.product:
                        sync_single_product_and_prices(p.product)
                        price_row = db.query(StripePrice).filter(StripePrice.stripe_price_id == new_stripe_price_id).first()
                except Exception as e:
                    logger.warning(f"[webhook] Failed robust price sync for {new_stripe_price_id}: {e}")

            if price_row:
                if sub:
                    sub.price_id = price_row.id
                    sub.updated_at = datetime.now(timezone.utc)
                
                # Update wallet's cached plan info
                wallet.plan_id = price_row.stripe_product_id
                wallet.plan_interval = price_row.billing_interval
                wallet.updated_at = datetime.now(timezone.utc)
                db.flush()

        # Now get the active plan info (ROBUST: use price_row if we just found it, fallback to wallet)
        plan = None
        if price_row:
            plan = _to_plan_dict(price_row.product, price_row)
        elif wallet.plan_id:
            plan = get_active_plan_by_product_id(wallet.plan_id)

        if not plan:
            logger.warning(f"[webhook] invoice.paid: plan not found (price_id={new_stripe_price_id}, wallet.plan_id={wallet.plan_id})")
            return jsonify({"received": True}), 200

        credits_per_period = plan["credits"]
        now = datetime.now(timezone.utc)
        plan_interval = plan.get("interval", "month")
        current_period_end = now + (timedelta(days=365) if plan_interval == "year" else timedelta(days=30))

        # ── Expire unused subscription credits from the previous period (Renewals ONLY) ──────
        if billing_reason == "subscription_cycle":
            unused_sub_credits = max(0, (wallet.subscription_credits or 0) - (wallet.subscription_credits_used_in_cycle or 0))
            if unused_sub_credits > 0:
                wallet.available_credits = max(0, wallet.available_credits - unused_sub_credits)
                wallet.total_credits = max(0, wallet.total_credits - unused_sub_credits)
                db.add(CreditLedger(
                    client_id=user_row.id,
                    subscription_id=sub.id if sub else None,
                    entry_type='DEBIT',
                    credit_type='subscription',
                    amount=unused_sub_credits,
                    reason='SUBSCRIPTION_CREDIT_EXPIRED',
                    balance_after=wallet.available_credits,
                    created_at=now
                ))
                db.flush()
                logger.info(f"[webhook] invoice.paid: expired {unused_sub_credits} unused subscription credits for user={user_row.id}")
                
                # Audit log for expiration
                try:
                    log_audit(
                        user_id=str(user_row.id),
                        action_type='SUBSCRIPTION_CREDIT_EXPIRED',
                        description=f"Expired {unused_sub_credits} unused subscription credits upon renewal",
                        metadata={"unused_credits": unused_sub_credits, "subscription_id": str(sub.id) if sub else None}
                    )
                except Exception as e:
                    logger.warning(f"[webhook] Failed to log audit for credit expiration: {e}")

        # 1. Detect if this is an upgrade vs renewal
        is_upgrade = (billing_reason == "subscription_update")
        action_type = "SUBSCRIPTION_UPGRADE_SUCCESS" if is_upgrade else "SUBSCRIPTION_RENEWAL"
        
        old_plan_credits = 0
        if is_upgrade and sub and sub.price and sub.price.product:
            old_plan_credits = sub.price.product.credits

        # 2. Allocate credits using the centralized service
        allocate_subscription_credits(
            db=db,
            user_uuid=user_row.id,
            plan=plan,
            stripe_subscription_id=stripe_subscription_id,
            is_upgrade=is_upgrade,
            old_plan_credits=old_plan_credits
        )

        db.add(PaymentEvent(
            stripe_event_id=event_id,
            stripe_session_id="",
            user_id=user_row.id,
            event_type="invoice.paid",
            processed_at=now,
        ))

        db.commit()
        logger.info(f"[webhook] invoice.paid processed: {action_type} for user={user_row.id}")

        credits_to_grant = max(0, credits_per_period - old_plan_credits) if is_upgrade else credits_per_period

        try:
            log_audit(
                user_id=str(user_row.id),
                action_type=action_type,
                description=f"Subscription {action_type.lower().replace('_', ' ')}: {credits_to_grant} credits added",
                metadata={
                    "event_id": event_id, 
                    "stripe_subscription_id": stripe_subscription_id,
                    "stripe_price_id": new_stripe_price_id,
                    "credits_granted": credits_to_grant
                },
            )
        except Exception as e:
            logger.warning(f"[webhook] log_audit failed in invoice.paid: {e}")

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] invoice.paid failed for event {event_id}: {e}")
        return jsonify({"error": "Failed processing invoice"}), 500
    finally:
        db.close()

    return jsonify({"received": True}), 200


# ---------------------------------------------------------------------------
# customer.subscription.deleted -- cancellation
# ---------------------------------------------------------------------------

def _handle_subscription_updated(event_id: str, event_type: str, data_object: dict):
    """
    Handle customer.subscription.updated.
    Fires when a subscription is modified (e.g., plan change).
    Ensures local Subscription and Wallet records are in sync.
    """
    stripe_subscription_id = data_object.get("id") or ""
    logger.info(f"[webhook] customer.subscription.updated event={event_id} sub={stripe_subscription_id}")

    # Idempotency
    db = SessionLocal()
    try:
        if db.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == event_id).first():
            return jsonify({"received": True}), 200
    finally:
        db.close()

    db = SessionLocal()
    try:
        user_row = db.query(User).filter(
            User.stripe_subscription_id == stripe_subscription_id
        ).first()
        if not user_row:
            stripe_customer_id = data_object.get("customer")
            if stripe_customer_id:
                user_row = db.query(User).filter(User.stripe_customer_id == stripe_customer_id).first()
                if user_row:
                    user_row.stripe_subscription_id = stripe_subscription_id
                    db.flush()
        
        if not user_row:
            logger.warning(f"[webhook] subscription.updated: no user found for {stripe_subscription_id}")
            return jsonify({"received": True}), 200

        wallet = db.query(CreditWallet).filter(CreditWallet.client_id == user_row.id).with_for_update().first()
        sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()

        # Update metadata (status, period)
        # We no longer update price/plan here to avoid premature sync during deferred downgrades.
        # Plan updates happen in routes.py (upgrades) or invoice.paid (renewals/changes).
        now = datetime.now(timezone.utc)
        if sub:
            sub.status = data_object.get("status", sub.status)
            start_ts = data_object.get("current_period_start")
            end_ts = data_object.get("current_period_end")
            if start_ts:
                sub.current_period_start = datetime.fromtimestamp(float(start_ts), timezone.utc)
            if end_ts:
                sub.current_period_end = datetime.fromtimestamp(float(end_ts), timezone.utc)
            sub.updated_at = now

        db.add(PaymentEvent(
            stripe_event_id=event_id,
            stripe_session_id="",
            user_id=user_row.id,
            event_type="customer.subscription.updated",
            processed_at=now,
        ))

        db.commit()
        logger.info(f"[webhook] Subscription updated for user={user_row.id}")

        try:
            log_audit(
                user_id=str(user_row.id),
                action_type="SUBSCRIPTION_UPDATE",
                description=f"Subscription metadata updated: status={data_object.get('status')}",
                metadata={"event_id": event_id, "stripe_subscription_id": stripe_subscription_id},
            )
        except Exception as e:
            logger.warning(f"[webhook] log_audit failed in subscription.updated: {e}")

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] subscription.updated failed for event {event_id}: {e}")
        return jsonify({"error": "Failed processing update"}), 500
    finally:
        db.close()

    return jsonify({"received": True}), 200


def _handle_subscription_deleted(event_id: str, event_type: str, data_object: dict):
    """
    Handle customer.subscription.deleted.
    Zeroes subscription_credits and clears plan info. One-off credits are untouched.
    """
    stripe_subscription_id = data_object.get("id") or ""
    logger.info(f"[webhook] customer.subscription.deleted event={event_id} sub={stripe_subscription_id}")

    # Idempotency
    db = SessionLocal()
    try:
        if db.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == event_id).first():
            return jsonify({"received": True}), 200
    finally:
        db.close()

    db = SessionLocal()
    try:
        user_row = db.query(User).filter(
            User.stripe_subscription_id == stripe_subscription_id
        ).first()
        if not user_row:
            return jsonify({"received": True}), 200

        wallet = db.query(CreditWallet).filter(
            CreditWallet.client_id == user_row.id
        ).with_for_update().first()

        now = datetime.now(timezone.utc)
        if wallet:
            lost_credits = wallet.subscription_credits
            wallet.subscription_credits = 0
            wallet.plan_id = None
            wallet.plan_interval = None
            wallet.next_credit_reset_date = None
            wallet.subscription_end_date = None
            wallet.updated_at = now

            if lost_credits > 0:
                db.add(CreditLedger(
                    client_id=user_row.id,
                    credit_type="subscription",
                    entry_type="DEBIT",
                    amount=lost_credits,
                    reason="SUBSCRIPTION_CANCELLED",
                    balance_after=0,
                ))

        user_row.stripe_subscription_id = None

        db.add(PaymentEvent(
            stripe_event_id=event_id,
            stripe_session_id="",
            user_id=user_row.id,
            event_type="customer.subscription.deleted",
            processed_at=now,
        ))

        db.commit()
        logger.info(f"[webhook] Subscription cancelled for user={user_row.id}")

        try:
            log_audit(
                user_id=str(user_row.id),
                action_type="SUBSCRIPTION_CANCELLED",
                description="Subscription cancelled via Stripe",
                metadata={"event_id": event_id, "stripe_subscription_id": stripe_subscription_id},
            )
        except Exception as e:
            logger.warning(f"[webhook] log_audit failed in subscription.deleted: {e}")

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] subscription.deleted failed for event {event_id}: {e}")
        return jsonify({"error": "Failed processing cancellation"}), 500
    finally:
        db.close()

    return jsonify({"received": True}), 200


def _handle_payment_failed(event_id: str, event_type: str, data_object: dict):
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


def _handle_checkout_expired(event_id: str, event_type: str, session: dict):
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


def _resolve_payment_transaction(db, payment_id_str: str, stripe_session_id: str | None, payment_intent_id):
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
def _handle_customer_sync(event_id: str, event_type: str, data_object: dict):
    """
    Handles customer.created and customer.updated.
    Links local user account to Stripe Customer ID via email match.
    """
    stripe_customer_id = data_object.get("id")
    customer_email = data_object.get("email")
    
    if not customer_email or not stripe_customer_id:
        return jsonify({"received": True}), 200

    db = SessionLocal()
    try:
        # Check if already linked
        existing_user = db.query(User).filter(User.stripe_customer_id == stripe_customer_id).first()
        if existing_user:
            return jsonify({"received": True}), 200

        # Link via email
        user_row = db.query(User).filter(func.lower(User.email) == func.lower(customer_email)).first()
        if user_row:
            user_row.stripe_customer_id = stripe_customer_id
            
            # Robustness: ensure CreditWallet exists
            wallet = db.query(CreditWallet).filter(CreditWallet.client_id == user_row.id).first()
            if not wallet:
                logger.info(f"[webhook] {event_type}: Creating missing CreditWallet for user {user_row.id}")
                wallet = CreditWallet(
                    client_id=user_row.id,
                    total_credits=0,
                    used_credits=0,
                    available_credits=0
                )
                db.add(wallet)
            
            db.commit()
            logger.info(f"[webhook] {event_type}: Linked user {user_row.id} to customer_id {stripe_customer_id}")
            
            try:
                log_audit(
                    user_id=str(user_row.id),
                    action_type="STRIPE_CUSTOMER_LINKED",
                    description=f"Local account linked to Stripe Customer {stripe_customer_id} via email match",
                    metadata={"event_id": event_id, "email": customer_email}
                )
            except Exception:
                pass
    finally:
        db.close()
        
    return jsonify({"received": True}), 200
