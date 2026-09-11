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
from database.models import User, PaymentEvent, PaymentLog, PaymentTransaction, PaymentWebhookRaw, CreditWallet, CreditLedger, Subscription, StripePrice, CouponRedemption, PasswordResetToken
from utils.user_service import normalize_email, get_base_url
from modules.credit_system import add_credits
from modules.payments.stripe_service import construct_webhook_event
from modules.payments.stripe_sync import sync_single_product_and_prices, get_active_plan_by_price_id, get_active_plan_by_product_id
from modules.payments.woocommerce_service import sync_woocommerce_order_for_payment
from modules.admin.audit_service import log_audit
from modules.payments.subscription_service import allocate_subscription_credits
from crm_integration.zoho_service import ZohoCRMService
zoho_service = ZohoCRMService()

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
    "product.created",
    "product.updated",
    "product.deleted",
    "price.created",
    "price.updated",
    "price.deleted",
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
            return _handle_checkout_expired(data_object, event_id)
        elif event_type == "invoice.paid":
            return _handle_invoice_paid(data_object, event_id)
        elif event_type.startswith("product."):
            return _handle_product_webhook(data_object, event_id, event_type)
        elif event_type.startswith("price."):
            return _handle_price_webhook(data_object, event_id, event_type)
        elif event_type == "customer.subscription.deleted":
            return _handle_subscription_deleted(data_object, event_id)
        elif event_type == "customer.subscription.updated":
            previous_attributes = event.get("data", {}).get("previous_attributes", {})
            return _handle_subscription_updated(data_object, event_id, previous_attributes)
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

    # When a coupon/promotion code is applied, amount_total is the discounted
    # price.  total_details.amount_discount contains the discount in cents.
    # The valid invariant is:  amount_total + amount_discount == expected_cents
    amount_discount = (session.get("total_details") or {}).get("amount_discount", 0) or 0
    amount_before_discount = (amount_total or 0) + amount_discount

    if amount_before_discount != expected_cents:
        msg = (
            f"Amount mismatch for event {event_id}: "
            f"received={amount_total} discount={amount_discount} "
            f"sum={amount_before_discount} expected={expected_cents} "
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
                    "discount_cents": amount_discount,
                    "sum_cents": amount_before_discount,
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
    resolved_payment_id_str = payment_id_str
    db = SessionLocal()
    try:
        # 5a. Verify user exists inside the transaction
        user = db.query(User).filter(User.id == user_uuid).first()
        if not user:
            logger.error(f"[webhook] Event {event_id}: user not found: {user_id_str}")
            return jsonify({"error": "User not found"}), 400

        # 5b. Resolve PaymentTransaction early to link events and logs
        pt = _resolve_payment_transaction(db, payment_id_str, stripe_session_id, payment_intent_id)
        if pt:
            resolved_payment_id_str = str(pt.id)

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

        # 5f. Process coupon/discount redemption if present
        stripe_customer_id = session.get("customer") or None
        try:
            # Webhook payloads do NOT include expanded discount objects.
            # Re-retrieve the session from Stripe API with full expansion.
            expanded_session = stripe.checkout.Session.retrieve(
                stripe_session_id,
                expand=["discounts"],
            )
            # Convert the Stripe object deeply — nested StripeObjects must become plain dicts
            expanded_dict = expanded_session.to_dict_recursive() if hasattr(expanded_session, 'to_dict_recursive') else dict(expanded_session)
            logger.info(
                f"[webhook] Coupon debug for session {stripe_session_id}: "
                f"amount_discount={expanded_session.get('total_details', {}).get('amount_discount')}, "
                f"discounts_present={bool(expanded_session.get('total_details', {}).get('breakdown', {}).get('discounts'))}"
            )
            _process_coupon_redemption(
                db=db,
                user_uuid=user_uuid,
                stripe_customer_id=stripe_customer_id,
                stripe_obj=expanded_dict,
                stripe_session_id=stripe_session_id,
                stripe_subscription_id=stripe_subscription_id,
                currency=currency,
            )
        except Exception as coupon_err:
            logger.warning(f"[webhook] Failed recording coupon redemption (non-critical): {coupon_err}")

        db.commit()
        logger.info(
            f"[webhook] Payment processed: user={user_id_str} "
            f"price={stripe_price_id} credits={credits_to_add} event={event_id}"
        )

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
        stripe_payment_method_type=stripe_payment_method_type,
    )

    try:
        sync_woocommerce_order_for_payment(resolved_payment_id_str, target_status="completed")
    except Exception as wc_err:
        logger.warning(f"[webhook] WooCommerce order creation failed for payment {resolved_payment_id_str}: {wc_err}")

    # Sync to Zoho CRM after payment status is updated (Async)
    try:
        zoho_service.sync_in_background(user_id_str)
    except Exception as ze:
        logger.error(f"[webhook] Failed to trigger Zoho payment sync: {ze}")

    # Send welcome email if user was auto-registered for checkout and email is deferred
    try:
        _send_welcome_email_if_new_user(session, user_id_str)
    except Exception as em_err:
        logger.error(f"[webhook] Failed sending deferred welcome email: {em_err}")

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


def _handle_product_webhook(data_object: dict, event_id: str, event_type: str):
    """
    Handle Stripe product lifecycle webhooks and sync the local product/prices.
    """
    product_id = data_object.get("id")
    if not product_id:
        logger.error(f"[webhook] Event {event_id}: missing product id")
        return jsonify({"error": "Missing product id"}), 400

    logger.info(f"[webhook] Received product event {event_type} for product {product_id}")
    try:
        logger.info(f"[webhook] Starting sync for product {product_id}")
        synced = sync_single_product_and_prices(product_id)
        logger.info(f"[webhook] Sync result for product {product_id}: {synced}")
        if not synced:
            logger.warning(f"[webhook] Product sync failed for product {product_id}")
            return jsonify({"error": "Product sync failed"}), 500
        logger.info(f"[webhook] Successfully synced product {product_id}")
    except Exception as e:
        logger.exception(f"[webhook] Error syncing product {product_id} for event {event_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500

    return jsonify({"received": True}), 200


def _handle_price_webhook(data_object: dict, event_id: str, event_type: str):
    """
    Handle Stripe price lifecycle webhooks and sync the owning product/prices.
    """
    price_id = data_object.get("id")
    product_id = data_object.get("product")
    if not price_id or not product_id:
        logger.error(f"[webhook] Event {event_id}: missing price id or product id")
        return jsonify({"error": "Missing price or product id"}), 400

    logger.info(f"[webhook] Received price event {event_type} for price {price_id} product {product_id}")
    try:
        synced = sync_single_product_and_prices(product_id)
        if not synced:
            logger.warning(f"[webhook] Price sync failed for product {product_id}")
            return jsonify({"error": "Price sync failed"}), 500
    except Exception as e:
        logger.exception(f"[webhook] Error syncing product {product_id} for price event {event_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500

    return jsonify({"received": True}), 200


# ---------------------------------------------------------------------------
# Coupon & Discount Redemption Helpers
# ---------------------------------------------------------------------------

def _process_coupon_redemption(
    db,
    user_uuid: uuid.UUID,
    stripe_customer_id: str | None,
    stripe_obj: dict,
    stripe_session_id: str | None = None,
    stripe_invoice_id: str | None = None,
    stripe_subscription_id: str | None = None,
    currency: str = "aud"
):
    """
    Extract and record coupon redemptions from a Stripe checkout session or invoice object.
    Idempotency check prevents duplicate records for the same session/invoice and coupon.
    """
    discounts_breakdown = []
    
    total_details = stripe_obj.get("total_details") or {}
    total_amount_discount = total_details.get("amount_discount") or stripe_obj.get("amount_discount") or 0

    discounts_breakdown = []
    breakdown = total_details.get("breakdown") or {}
    if breakdown.get("discounts"):
        discounts_breakdown = breakdown.get("discounts")
    elif stripe_obj.get("discounts"):
        discounts_breakdown = stripe_obj.get("discounts")
    elif stripe_obj.get("total_discount_amounts"):
        discounts_breakdown = stripe_obj.get("total_discount_amounts")

    if not discounts_breakdown and stripe_obj.get("discount"):
        discounts_breakdown = [{"discount": stripe_obj.get("discount"), "amount": total_amount_discount}]

    if not discounts_breakdown and total_amount_discount > 0:
        discounts_breakdown = [{"discount": {}, "amount": total_amount_discount}]

    if not discounts_breakdown:
        return

    now = datetime.now(timezone.utc)

    for item in discounts_breakdown:
        discount_amount_cents = (item.get("amount", 0) if isinstance(item, dict) else 0) or total_amount_discount
        discount_obj = item.get("discount") if isinstance(item, dict) and "discount" in item else item
        if not isinstance(discount_obj, dict):
            discount_obj = {}

        coupon_obj = discount_obj.get("coupon") if isinstance(discount_obj, dict) else {}
        if not isinstance(coupon_obj, dict):
            coupon_obj = {}

        promo_code = None
        promo_obj = discount_obj.get("promotion_code")
        promo_id = None
        if isinstance(promo_obj, dict):
            promo_code = promo_obj.get("code")
            promo_id = promo_obj.get("id")
        elif isinstance(promo_obj, str):
            promo_id = promo_obj

        # Dynamically fetch promotion_code and coupon details from Stripe API if IDs are provided
        if promo_id and (not promo_code or not coupon_obj.get("id")):
            try:
                stripe.api_key = stripe.api_key or os.getenv("STRIPE_SECRET_KEY")
                retrieved_promo = stripe.PromotionCode.retrieve(promo_id)
                if retrieved_promo:
                    promo_code = promo_code or getattr(retrieved_promo, "code", None)
                    promo_sub = getattr(retrieved_promo, "promotion", None)
                    coupon_ref = None
                    if isinstance(promo_sub, dict):
                        coupon_ref = promo_sub.get("coupon")
                    elif hasattr(promo_sub, "coupon"):
                        coupon_ref = getattr(promo_sub, "coupon", None)

                    if coupon_ref and not coupon_obj.get("id"):
                        coupon_id_str = coupon_ref if isinstance(coupon_ref, str) else getattr(coupon_ref, "id", None)
                        if coupon_id_str:
                            retrieved_coupon = stripe.Coupon.retrieve(coupon_id_str)
                            if retrieved_coupon:
                                coupon_obj = retrieved_coupon.to_dict_recursive() if hasattr(retrieved_coupon, 'to_dict_recursive') else dict(retrieved_coupon)
            except Exception as pe:
                logger.warning(f"[webhook] Could not resolve promotion code {promo_id} from Stripe API: {pe}")

        stripe_coupon_id = coupon_obj.get("id") or promo_id or discount_obj.get("id") or "UNKNOWN_COUPON"
        coupon_code = promo_code or coupon_obj.get("name") or coupon_obj.get("id") or stripe_coupon_id

        discount_type = "percent_off" if coupon_obj.get("percent_off") else ("amount_off" if coupon_obj.get("amount_off") else None)
        discount_value = coupon_obj.get("percent_off") or coupon_obj.get("amount_off")

        redeemed_timestamp = discount_obj.get("start")
        redeemed_at = datetime.fromtimestamp(float(redeemed_timestamp), timezone.utc) if redeemed_timestamp else now

        # Idempotency check
        existing_q = db.query(CouponRedemption).filter(
            CouponRedemption.user_id == user_uuid,
            CouponRedemption.stripe_coupon_id == stripe_coupon_id
        )
        if stripe_session_id:
            existing_q = existing_q.filter(CouponRedemption.stripe_session_id == stripe_session_id)
        elif stripe_invoice_id:
            existing_q = existing_q.filter(CouponRedemption.stripe_invoice_id == stripe_invoice_id)

        if existing_q.first():
            logger.info(f"[webhook] Coupon redemption {stripe_coupon_id} already recorded for user {user_uuid}")
            continue

        redemption = CouponRedemption(
            user_id=user_uuid,
            stripe_customer_id=stripe_customer_id,
            stripe_coupon_id=stripe_coupon_id,
            coupon_code=coupon_code,
            discount_type=discount_type,
            discount_value=discount_value,
            amount_saved=discount_amount_cents,
            currency=currency.lower() if currency else "aud",
            stripe_session_id=stripe_session_id,
            stripe_invoice_id=stripe_invoice_id,
            stripe_subscription_id=stripe_subscription_id,
            redeemed_at=redeemed_at,
            created_at=now
        )
        db.add(redemption)
        
        # Mark user as a promo user
        user_row = db.query(User).filter(User.id == user_uuid).first()
        if user_row:
            user_row.is_promo_user = True

        logger.info(f"[webhook] Recorded coupon redemption: code={coupon_code} saved_cents={discount_amount_cents} user={user_uuid}")


# ---------------------------------------------------------------------------
# Subscription helpers
# ---------------------------------------------------------------------------




# ---------------------------------------------------------------------------
# invoice.paid -- monthly renewal
# ---------------------------------------------------------------------------

def _handle_invoice_paid(data_object: dict, event_id: str):
    """
    Handle invoice.paid -- fires on every successful subscription renewal.
    For monthly plans: resets subscription_credits and advances next_credit_reset_date.
    For annual plans: extends subscription_end_date and resets credits for new year.
    Skips billing_reason=subscription_create (handled by checkout.session.completed).
    """
    stripe_subscription_id = data_object.get("subscription")
    if not stripe_subscription_id:
        # Fallback for Test Clocks / nested payloads
        lines = data_object.get("lines", {}).get("data", [])
        if lines:
            try:
                # Drill down into the deeply nested structure Test Clocks use
                parent = lines[0].get("parent", {})
                if parent:
                    sub_details = parent.get("subscription_item_details")
                    if sub_details:
                        stripe_subscription_id = sub_details.get("subscription", "")
                    elif parent.get("subscription_details"):
                         stripe_subscription_id = parent.get("subscription_details").get("subscription", "")
            except Exception:
                stripe_subscription_id = ""
                
    billing_reason = data_object.get("billing_reason", "")
    logger.info(f"[webhook] invoice.paid event={event_id} sub={stripe_subscription_id} reason={billing_reason}")

    # Idempotency
    db = SessionLocal()
    try:
        if db.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == event_id).first():
            return jsonify({"received": True}), 200
    finally:
        db.close()

    # Skip initial subscription charge -- handled by checkout.session.completed
    # Guard 1: Stripe usually sends billing_reason="subscription_create" for new subs
    if billing_reason == "subscription_create":
        logger.info(f"[webhook] invoice.paid: skipping subscription_create invoice (handled by checkout.session.completed)")
        return jsonify({"received": True}), 200

    if not stripe_subscription_id:
        return jsonify({"received": True}), 200

    # Guard 2: Stripe may also send billing_reason="manual" or others on the very first invoice.
    # Check if SUBSCRIPTION_START credits were already granted for this sub in the last 10 minutes.
    # If yes, this is a duplicate of the checkout.session.completed credit grant — skip it.
    # NOTE: Skip entirely for subscription_cycle — that is definitively a renewal, never a
    # duplicate of the initial charge (even when using Stripe Test Clocks where advances
    # happen in real-time within seconds of subscription creation).
    if billing_reason != "subscription_cycle":
        _db_guard = SessionLocal()
        try:
            _sub_row = _db_guard.query(Subscription).filter(
                Subscription.stripe_subscription_id == stripe_subscription_id
            ).first()
            if _sub_row:
                _recent_start = _db_guard.query(CreditLedger).filter(
                    CreditLedger.subscription_id == _sub_row.id,
                    CreditLedger.reason == "SUBSCRIPTION_START",
                    CreditLedger.created_at >= datetime.now(timezone.utc) - timedelta(seconds=int(os.environ.get('PAYMENT_DUPLICATE_GUARD_SECONDS', 15)))
                ).first()
                if _recent_start:
                    logger.info(
                        f"[webhook] invoice.paid: skipping — SUBSCRIPTION_START credits already granted "
                        f"within last {os.environ.get('PAYMENT_DUPLICATE_GUARD_SECONDS', '15')} seconds for sub={stripe_subscription_id} (billing_reason={billing_reason})"
                    )
                    return jsonify({"received": True}), 200
        finally:
            _db_guard.close()

    db = SessionLocal()
    try:
        user_row = db.query(User).filter(
            User.stripe_subscription_id == stripe_subscription_id
        ).first()
        if not user_row:
            logger.warning(f"[webhook] invoice.paid: no user for sub={stripe_subscription_id}")
            return jsonify({"received": True}), 200

        wallet = db.query(CreditWallet).filter(
            CreditWallet.client_id == user_row.id
        ).with_for_update().first()

        if not wallet:
            return jsonify({"received": True}), 200

        # Update plan if this is a subscription update/upgrade
        lines = data_object.get("lines", {}).get("data", [])
        # The current active price is usually on the subscription line item
        sub_line = next((l for l in lines if l.get("parent", {}).get("type") == "subscription_item_details"), None)
        if not sub_line and lines:
            sub_line = lines[0]

        def _extract_price_id(line_item):
            """Handle both old and new Stripe invoice line item formats."""
            if not line_item:
                return None
            # New format: pricing.price_details.price
            pricing = line_item.get("pricing") or {}
            price_details = pricing.get("price_details") or {}
            if price_details.get("price"):
                return price_details["price"]
            # Old format: price.id
            price = line_item.get("price") or {}
            return price.get("id")

        new_stripe_price_id = _extract_price_id(sub_line)
        
        # 1. Update Subscription and Wallet if price has changed (or on renewal)
        sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()
        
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

        # Now get the active plan info (synced from our DB)
        plan = get_active_plan_by_product_id(wallet.plan_id)
        if not plan:
            logger.warning(f"[webhook] invoice.paid: plan not found for product {wallet.plan_id}")
            return jsonify({"received": True}), 200

        now = datetime.now(timezone.utc)
        is_upgrade = (billing_reason == "subscription_update")
        reason = "SUBSCRIPTION_UPGRADE" if is_upgrade else "SUBSCRIPTION_RENEWAL"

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

        # Centralized Credit Allocation
        # Handles Subscription update, Ledger entry, and Wallet update
        allocate_subscription_credits(
            db=db,
            user_uuid=user_row.id,
            plan=plan,
            stripe_subscription_id=stripe_subscription_id,
            is_upgrade=is_upgrade
        )

        db.add(PaymentEvent(
            stripe_event_id=event_id,
            stripe_session_id="",
            user_id=user_row.id,
            event_type="invoice.paid",
            processed_at=now,
        ))

        # Process coupon/discount redemption if present on invoice
        stripe_invoice_id = data_object.get("id")
        stripe_customer_id = data_object.get("customer")
        inv_currency = data_object.get("currency", "aud")
        try:
            # Re-retrieve invoice with expanded discount details
            expanded_invoice = stripe.Invoice.retrieve(
                stripe_invoice_id,
                expand=["discounts.discount", "discounts.discount.coupon", "discounts.discount.promotion_code"],
            )
            expanded_inv_dict = expanded_invoice.to_dict_recursive() if hasattr(expanded_invoice, 'to_dict_recursive') else dict(expanded_invoice)
            _process_coupon_redemption(
                db=db,
                user_uuid=user_row.id,
                stripe_customer_id=stripe_customer_id,
                stripe_obj=expanded_inv_dict,
                stripe_invoice_id=stripe_invoice_id,
                stripe_subscription_id=stripe_subscription_id,
                currency=inv_currency,
            )
        except Exception as coupon_err:
            logger.warning(f"[webhook] Failed recording invoice coupon redemption (non-critical): {coupon_err}")

        db.commit()
        logger.info(f"[webhook] invoice.paid: subscription credits processed for user={user_row.id} (reason={reason})")

        # Sync to Zoho CRM after invoice paid (Async)
        try:
            zoho_service.sync_in_background(str(user_row.id))
        except Exception as ze:
            logger.error(f"[webhook] Failed to trigger Zoho invoice sync: {ze}")

        try:
            log_audit(
                user_id=str(user_row.id),
                action_type=reason,
                description=f"Subscription {reason.lower().replace('_', ' ')} processed",
                metadata={
                    "event_id": event_id, 
                    "stripe_subscription_id": stripe_subscription_id,
                    "stripe_price_id": new_stripe_price_id
                },
            )
        except Exception:
            pass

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

def _handle_subscription_updated(data_object: dict, event_id: str, previous_attributes: dict | None = None):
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

        # Detect Upgrade
        # items[0] is usually the main subscription item
        items = data_object.get("items", {}).get("data", [])
        new_stripe_price_id = items[0].get("price", {}).get("id") if items else None
        
        old_stripe_price_id = None
        if previous_attributes and "items" in previous_attributes:
            prev_items = previous_attributes.get("items", {}).get("data", [])
            if prev_items:
                old_stripe_price_id = prev_items[0].get("price", {}).get("id")

        is_upgrade = False
        if new_stripe_price_id and old_stripe_price_id and new_stripe_price_id != old_stripe_price_id:
            # Price changed, check if credits increased
            new_plan = get_active_plan_by_price_id(new_stripe_price_id)
            old_plan = get_active_plan_by_price_id(old_stripe_price_id)
            if new_plan and old_plan and new_plan.get("credits", 0) > old_plan.get("credits", 0):
                is_upgrade = True
                logger.info(f"[webhook] Upgrade detected: {old_stripe_price_id} -> {new_stripe_price_id}")

        if is_upgrade:
            # Handle credit allocation during upgrade
            new_plan = get_active_plan_by_price_id(new_stripe_price_id)
            if new_plan:
                allocate_subscription_credits(
                    db=db,
                    user_uuid=user_row.id,
                    plan=new_plan,
                    stripe_subscription_id=stripe_subscription_id,
                    is_upgrade=True
                )
                # Overwrite period end with Stripe's authoritative value (critical for monthly→annual upgrades)
                sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()
                end_ts = data_object.get("current_period_end")
                if sub and end_ts:
                    sub.current_period_end = datetime.fromtimestamp(float(end_ts), timezone.utc)
                    sub.updated_at = datetime.now(timezone.utc)
        else:
            # Standard metadata update
            wallet = db.query(CreditWallet).filter(CreditWallet.client_id == user_row.id).with_for_update().first()
            sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()

            if new_stripe_price_id:
                price_row = db.query(StripePrice).filter(StripePrice.stripe_price_id == new_stripe_price_id).first()
                if price_row:
                    if sub:
                        sub.price_id = price_row.id
                    if wallet:
                        wallet.plan_id = price_row.stripe_product_id
                        wallet.plan_interval = price_row.billing_interval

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
            processed_at=datetime.now(timezone.utc),
        ))

        db.commit()
        logger.info(f"[webhook] Subscription updated for user={user_row.id}")

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] subscription.updated failed for event {event_id}: {e}")
        return jsonify({"error": "Failed processing update"}), 500
    finally:
        db.close()

    return jsonify({"received": True}), 200


def _handle_subscription_deleted(data_object: dict, event_id: str):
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
        except Exception:
            pass

    except Exception as e:
        db.rollback()
        logger.exception(f"[webhook] subscription.deleted failed for event {event_id}: {e}")
        return jsonify({"error": "Failed processing cancellation"}), 500
    finally:
        db.close()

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
            pt = _resolve_payment_transaction(db, payment_id_str, stripe_session_id or "", payment_intent_id)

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

    try:
        sync_woocommerce_order_for_payment(payment_id_str, target_status="failed")
    except Exception as wc_err:
        logger.warning(f"[webhook] WooCommerce failed order update failed for payment {payment_id_str}: {wc_err}")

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

    try:
        sync_woocommerce_order_for_payment(payment_id_str, target_status="cancelled")
    except Exception as wc_err:
        logger.warning(f"[webhook] WooCommerce expired order update failed for payment {payment_id_str}: {wc_err}")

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
    stripe_payment_method_type: str | None = None,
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
            if stripe_payment_method_type:
                pt.stripe_payment_method_type = stripe_payment_method_type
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


def _send_welcome_email_if_new_user(session_obj, user_id_str: str):
    """
    Check if Stripe session metadata has new_user_created and initial_password.
    If so, send the welcome email upon successful payment completion.
    Uses PaymentEvent sentinel for idempotency to ensure email is sent at most once.
    """
    try:
        if not session_obj or not user_id_str:
            return

        meta = session_obj.get("metadata") if isinstance(session_obj, dict) else getattr(session_obj, "metadata", {})
        if meta and not isinstance(meta, dict):
            if hasattr(meta, "to_dict"):
                meta = meta.to_dict()
            else:
                meta = dict(meta) if meta else {}

        if meta and meta.get("new_user_created") == "true" and meta.get("initial_password"):
            stripe_session_id = session_obj.get("id") if isinstance(session_obj, dict) else getattr(session_obj, "id", None)
            initial_password = meta["initial_password"]
            sentinel_id = f"welcome_email_sent_{stripe_session_id or user_id_str}"

            db = SessionLocal()
            try:
                existing = db.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == sentinel_id).first()
                if existing:
                    logger.info(f"[welcome_email] Welcome email already sent for session {stripe_session_id}")
                    return

                user_uuid = uuid.UUID(str(user_id_str))
                user = db.query(User).filter(User.id == user_uuid).first()
                if user:
                    # Record sentinel first
                    pe = PaymentEvent(
                        stripe_event_id=sentinel_id,
                        stripe_session_id=stripe_session_id,
                        user_id=user_uuid,
                        event_type="WELCOME_EMAIL_SENT",
                        processed_at=datetime.now(timezone.utc),
                    )
                    db.add(pe)
                    db.commit()

                    set_password_url = None
                    try:
                        import secrets
                        import hashlib
                        raw_token = secrets.token_urlsafe(48)
                        token_hash = hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
                        expires_at = datetime.now(timezone.utc) + timedelta(hours=24)
                        from utils.user_service import get_base_url
                        set_password_url = f"{get_base_url()}/reset-password/{raw_token}"

                        db.query(PasswordResetToken).filter(
                            PasswordResetToken.user_id == user_uuid,
                            PasswordResetToken.used_at.is_(None)
                        ).update({PasswordResetToken.used_at: datetime.now(timezone.utc)}, synchronize_session=False)

                        db.add(PasswordResetToken(
                            user_id=user_uuid,
                            token_hash=token_hash,
                            expires_at=expires_at
                        ))
                        db.commit()
                    except Exception as tok_err:
                        logger.warning(f"[welcome_email] Failed to generate reset token for welcome email: {tok_err}")

                    from utils.email_service import EmailService, app as email_app
                    from utils.user_service import get_base_url
                    EmailService.send_welcome_email(
                        email_app,
                        user.email,
                        initial_password,
                        get_base_url(),
                        set_password_url=set_password_url
                    )
                    logger.info(f"[welcome_email] Successfully sent welcome email (set_password_url={bool(set_password_url)}) to {user.email} after order completion.")
            except Exception as inner_err:
                db.rollback()
                logger.error(f"[welcome_email] Error sending deferred welcome email: {inner_err}")
            finally:
                db.close()
    except Exception as e:
        logger.error(f"[welcome_email] Check failed: {e}")

