"""
modules/payments/routes.py

Payment checkout API routes.
Blueprint prefix: /api/payments (registered in app.py)
"""

import os
import logging
import uuid
from datetime import datetime, timezone

from flask import Blueprint, request, jsonify
from werkzeug.utils import secure_filename

from utils.Tools import login_required
from utils.limiter import limiter
from utils.user_service import get_user_by_email, get_user_by_id
from modules.payments.stripe_service import create_checkout_session, retrieve_session, modify_subscription
from modules.payments.stripe_sync import sync_stripe_products, get_all_plans, get_active_plan_by_price_id
from modules.payments.subscription_service import allocate_subscription_credits
from modules.payments.woocommerce_service import sync_woocommerce_order_for_payment
from modules.payments.manual_service import (
    cancel_manual_payment_request,
    create_manual_payment_request,
    get_user_manual_payment_request,
    list_user_manual_payment_requests,
    preview_manual_payment_request,
    submit_transaction_details,
)
from modules.payments.invoice_service import (
    calculate_invoice_pricing,
    create_invoice_payment_request,
    get_invoice_pricing_config,
    invoice_currency,
    invoice_pricing_tiers,
    list_user_invoice_payment_requests,
    submit_invoice_payment_reference,
)
from database.engine import SessionLocal
from database.models import User, PaymentTransaction, PaymentEvent, PaymentLog, Subscription
from modules.admin.audit_service import log_audit
from crm_integration.zoho_service import ZohoCRMService

zoho_service = ZohoCRMService()

logger = logging.getLogger(__name__)

payments_bp = Blueprint("payments", __name__)


@payments_bp.route("/create-checkout-session", methods=["POST"])
@login_required
def create_checkout(user_email: str):
    """
    Create a Stripe Checkout Session for a credit package purchase.

    Flow:
      1. Validate package_id
      2. Retrieve user record
      3. Insert PaymentTransaction (status=pending) — before touching Stripe
      4. Create Stripe session with payment_id in metadata
      5. Update PaymentTransaction with stripe_session_id
      6. Persist stripe_customer_id if new
      7. Return checkout_url to frontend

    Request body (JSON):
        package_id (str): One of 'starter', 'pro', 'enterprise'

    Returns:
        200: {"checkout_url": "https://checkout.stripe.com/..."}
        400: {"error": "..."}
        500: {"error": "..."}

    Security:
        - Requires authenticated user (JWT via @login_required)
        - Rate limited to 5 requests per minute
        - Package price is always determined server-side — never trust client price
    """
    try:
        data = request.get_json(silent=True) or {}
        print("Received create-checkout-session request with data:", data)
        stripe_price_id = data.get("stripe_price_id", "").strip()

        if not stripe_price_id:
            return jsonify({"error": "stripe_price_id is required"}), 400

        # Look up the plan from our local DB (synced from Stripe)
        plan = get_active_plan_by_price_id(stripe_price_id)
        if not plan:
            return jsonify({
                "error": "Price not found or inactive. Please sync products first."
            }), 400

        # Retrieve user record
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({"error": "User not found"}), 404

        if plan.get("plan_type") == "subscription":
            db = SessionLocal()
            active_sub = None
            try:
                active_sub = db.query(Subscription).filter(
                    Subscription.user_id == user["id"],
                    Subscription.status == 'active'
                ).first()
            except Exception as e:
                logger.exception(f"[payments] Error checking active sub for {user_email}: {e}")
            finally:
                db.close()
            
            if active_sub:
                logger.info(f"[payments] Intercepting checkout for user {user_email}; routing to upgrade_subscription.")
                return upgrade_subscription()

        success_url = os.getenv(
            "STRIPE_SUCCESS_URL",
            request.host_url.rstrip("/") + "/profile-page?payment=success"
        )
        cancel_url = os.getenv(
            "STRIPE_CANCEL_URL",
            request.host_url.rstrip("/") + "/profile-page?payment=cancel"
        )

        # ── Step 3: Insert PaymentTransaction (status=pending) ──────────────
        db = SessionLocal()
        try:
            payment = PaymentTransaction(
                user_id=user["id"],
                package_id=plan["stripe_price_id"],
                credits=plan["credits"],
                amount_total=plan["price_cents"],
                currency=plan["currency"],
                status="pending",
                ip_address=request.remote_addr,
            )
            db.add(payment)
            db.commit()
            db.refresh(payment)
            payment_id = str(payment.id)
        except Exception as db_err:
            db.rollback()
            logger.exception(f"[payments] Failed to create PaymentTransaction for {user_email}: {db_err}")
            return jsonify({"error": "Failed to initialise payment record. Please try again."}), 500
        finally:
            db.close()

        campaign = data.get("campaign") or data.get("utm_campaign") or request.args.get("campaign") or request.args.get("utm_campaign")
        promo_code = data.get("promo_code") or data.get("promotion_code") or request.args.get("promo_code") or request.args.get("promotion_code")
        discounts = None
        if campaign and (campaign in ["val360-credit-claim-augsep", "val360-cr"] or campaign.startswith("val360-cr") or campaign.startswith("val360-credit")):
            discounts = [{"coupon": "Zw4qnGdY"}]
        elif promo_code:
            if promo_code.startswith("promo_"):
                discounts = [{"promotion_code": promo_code}]
            else:
                discounts = [{"coupon": promo_code}]

        # ── Step 4: Create Stripe Checkout Session ───────────────────────────
        result = create_checkout_session(
            user_id=str(user["id"]),
            user_email=user_email,
            stripe_customer_id=user.get("stripe_customer_id"),
            plan=plan,
            payment_id=payment_id,
            success_url=success_url + "&session_id={CHECKOUT_SESSION_ID}",
            cancel_url=cancel_url + "&session_id={CHECKOUT_SESSION_ID}",
            discounts=discounts,
        )

        if not result:
            # Mark the pending record as failed so it doesn't linger
            _update_payment_status(payment_id, "failed", failure_reason="Stripe session creation failed")
            logger.error(f"[payments] Checkout session creation failed for {user_email}")
            return jsonify({"error": "Failed to create payment session. Please try again."}), 500

        # ── Step 5: Update PaymentTransaction with Stripe session details ────
        stripe_session_id = result.get("stripe_session_id", "")
        if stripe_session_id:
            _update_payment_stripe_session(
                payment_id,
                stripe_session_id,
                checkout_session_url=result.get("checkout_url"),
                stripe_customer_id=result.get("stripe_customer_id"),
                expires_at=result.get("expires_at"),
            )
            try:
                sync_woocommerce_order_for_payment(payment_id, target_status="pending")
            except Exception as wc_err:
                logger.warning(f"[payments] WooCommerce pending order creation failed for payment {payment_id}: {wc_err}")

        # ── Step 6: Persist stripe_customer_id ───────────────────────────────
        if result.get("stripe_customer_id"):
            db = SessionLocal()
            try:
                db_user = db.query(User).filter(User.id == user["id"]).first()
                if db_user and db_user.stripe_customer_id != result["stripe_customer_id"]:
                    db_user.stripe_customer_id = result["stripe_customer_id"]
                    db.commit()
            except Exception as db_err:
                db.rollback()
                logger.warning(f"[payments] Could not persist stripe_customer_id: {db_err}")
            finally:
                db.close()

        log_audit(
            user_id=str(user["id"]),
            action_type="PAYMENT_INITIATED",
            description=f"Checkout session created for price '{stripe_price_id}'",
            ip_address=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
            metadata={
                "stripe_price_id": stripe_price_id,
                "payment_id": payment_id,
                "stripe_session_id": stripe_session_id,
            },
        )

        logger.info(
            f"[payments] Checkout session created: user={user_email} "
            f"price={stripe_price_id} payment_id={payment_id}"
        )

        return jsonify({"checkout_url": result["checkout_url"]}), 200

    except Exception as e:
        logger.exception(f"[payments] Unexpected error in create_checkout for {user_email}: {e}")
        return jsonify({"error": "An internal error occurred. Please try again."}), 500


@payments_bp.route("/invoice/config", methods=["GET"])
@login_required
def invoice_config(user_email: str):
    """Return invoice pricing config for the logged-in user."""
    sample = calculate_invoice_pricing(1)
    currency = invoice_currency()
    return jsonify({
        "success": True,
        "price_per_credit": float(sample["price_per_credit"]),
        "base_price_per_credit": float(sample["base_price_per_credit"]),
        "discount_percent": float(sample["discount_percent"]),
        "tier_label": sample["tier_label"],
        "tiers": invoice_pricing_tiers(),
        "currency": currency,
    }), 200


@payments_bp.route("/invoice/quote", methods=["GET"])
@login_required
def invoice_quote(user_email: str):
    """Quote invoice pricing for a selected credit quantity."""
    try:
        credits = int(request.args.get("credits", "1"))
    except ValueError:
        return jsonify({"error": "credits must be a valid number"}), 400
    pricing = calculate_invoice_pricing(credits)
    currency = invoice_currency()
    return jsonify({
        "success": True,
        "credits": pricing["credits"],
        "price_per_credit": float(pricing["price_per_credit"]),
        "base_price_per_credit": float(pricing["base_price_per_credit"]),
        "amount_total": float(pricing["amount_total"]),
        "discount_percent": float(pricing["discount_percent"]),
        "tier_label": pricing["tier_label"],
        "currency": currency,
    }), 200


@payments_bp.route("/invoice/request", methods=["POST"])
@login_required
def request_invoice_payment(user_email: str):
    """Create a WooCommerce pending invoice order for manual/bulk credits."""
    data = request.get_json(silent=True) or {}
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    result, error, status_code = create_invoice_payment_request(
        user=user,
        data=data,
        ip_address=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
    )
    if error:
        return jsonify({"error": error}), status_code
    return jsonify({"success": True, "invoice": result}), status_code


@payments_bp.route("/invoice/my-requests", methods=["GET"])
@login_required
def my_invoice_payment_requests(user_email: str):
    """Return WooCommerce invoice orders for the logged-in user."""
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify({
        "success": True,
        "requests": list_user_invoice_payment_requests(user["id"]),
    }), 200


@payments_bp.route("/invoice/<payment_id>/submit-reference", methods=["POST"])
@login_required
def submit_invoice_reference(user_email: str, payment_id: str):
    """Store bank-transfer reference and move the invoice order to verification."""
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404
    data = request.get_json(silent=True) or {}
    if request.content_type and request.content_type.startswith("multipart/form-data"):
        data = request.form.to_dict()
        receipt = request.files.get("receipt")
        if receipt and receipt.filename:
            receipt_url, receipt_error = _save_invoice_receipt(receipt)
            if receipt_error:
                return jsonify({"error": receipt_error}), 400
            data["receipt_url"] = receipt_url
    payload, error, status_code = submit_invoice_payment_reference(
        user_id=user["id"],
        payment_id=payment_id,
        data=data,
        ip_address=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
    )
    if error:
        return jsonify({"error": error}), status_code
    return jsonify({"success": True, "request": payload}), status_code


def _save_invoice_receipt(file_storage):
    allowed = {"pdf", "png", "jpg", "jpeg", "webp"}
    filename = secure_filename(file_storage.filename or "")
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext not in allowed:
        return None, "Receipt must be a PDF or image file"
    upload_dir = os.path.abspath(os.path.join("uploads", "payment_receipts"))
    os.makedirs(upload_dir, exist_ok=True)
    stored_name = f"{uuid.uuid4().hex}_{filename}"
    file_storage.save(os.path.join(upload_dir, stored_name))
    return f"/uploads/payment_receipts/{stored_name}", None


@payments_bp.route("/packages", methods=["GET"])
@login_required
def list_packages(user_email: str):
    """
    Return all active credit plans from the local DB (synced from Stripe).
    Grouped as one-off bundles first, then subscriptions.

    Returns:
        200: {"one_off": [...], "subscriptions": [...]}
    """
    sync_error = None
    try:
        sync_stats = sync_stripe_products()
        if sync_stats.get("errors"):
            sync_error = sync_stats["errors"]
            logger.warning(f"[payments] Package auto-sync completed with errors: {sync_error}")
    except Exception as e:
        sync_error = str(e)
        logger.warning(f"[payments] Package auto-sync failed; returning cached packages: {e}")

    plans = get_all_plans(include_inactive=True)

    one_off = []
    subscriptions = []
    for p in plans:
        item = {
            "stripe_price_id": p["stripe_price_id"],
            "stripe_product_id": p["stripe_product_id"],
            "name": p["name"],
            "description": p.get("description"),
            "credits": p["credits"],
            "price_cents": p["price_cents"],
            "price_display": f"${p['price_cents'] / 100:.2f} {p['currency'].upper()}",
            "plan_type": p["plan_type"],
            "interval": p.get("interval"),
            "interval_count": p.get("billing_interval_count"),
            "images": p.get("images", []),
            "is_active": p.get("is_active", True),
            "is_default": p.get("is_default", False),
            "price_created_at": p.get("price_created_at"),
            "price_updated_at": p.get("price_updated_at"),
            "previous_price_cents": p.get("previous_price_cents"),
            "previous_price_display": (
                f"${p['previous_price_cents'] / 100:.2f} {p.get('previous_price_currency', p['currency']).upper()}"
                if p.get("previous_price_cents") is not None
                else None
            ),
        }
        if p["plan_type"] == "one_off":
            one_off.append(item)
        else:
            subscriptions.append(item)

    return jsonify({
        "one_off": one_off,
        "subscriptions": subscriptions,
        "packages": one_off + subscriptions,
        "sync_error": sync_error,
    }), 200


@payments_bp.route("/manual/preview", methods=["POST"])
@login_required
def preview_manual_request(user_email: str):
    data = request.get_json(silent=True) or {}
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    payload, error = preview_manual_payment_request(user=user, data=data)
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload), 200


@payments_bp.route("/manual/request", methods=["POST"])
@login_required
def create_manual_request(user_email: str):
    data = request.get_json(silent=True) or {}
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    payload, error = create_manual_payment_request(
        user=user,
        data=data,
        ip_address=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
    )
    if error:
        return jsonify({"error": error}), 400
    return jsonify(payload), 201


@payments_bp.route("/manual/my-requests", methods=["GET"])
@login_required
def my_manual_requests(user_email: str):
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404
    return jsonify({"requests": list_user_manual_payment_requests(user["id"])}), 200


@payments_bp.route("/manual/<request_id>", methods=["GET"])
@login_required
def manual_request_detail(user_email: str, request_id: str):
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404
    payload = get_user_manual_payment_request(user["id"], request_id)
    if not payload:
        return jsonify({"error": "Manual payment request not found"}), 404
    return jsonify(payload), 200


@payments_bp.route("/manual/<request_id>/submit-transaction-id", methods=["POST"])
@login_required
def submit_manual_transaction(user_email: str, request_id: str):
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    payload, error, status_code = submit_transaction_details(
        user_id=user["id"],
        request_id=request_id,
        data=request.get_json(silent=True) or {},
        ip_address=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
    )
    if error:
        return jsonify({"error": error}), status_code
    return jsonify(payload), status_code


@payments_bp.route("/manual/<request_id>", methods=["DELETE"])
@login_required
def cancel_manual_request(user_email: str, request_id: str):
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    success, message, status_code = cancel_manual_payment_request(
        user_id=user["id"],
        request_id=request_id,
        ip_address=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
    )
    body = {"success": success, "message" if success else "error": message}
    return jsonify(body), status_code


@payments_bp.route("/sync-products", methods=["POST"])
@login_required
def sync_products(user_email: str):
    """
    Admin endpoint — syncs Stripe Products and Prices into the local DB.
    Requires the calling user to be an admin (role check).

    Returns:
        200: {"synced": True, "stats": {...}}
        403: {"error": "Forbidden"}
    """
    from utils.user_service import get_user_by_email
    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    # Only admins can trigger a Stripe sync
    if user.get("role") not in ("admin", "super_admin"):
        return jsonify({"error": "Forbidden"}), 403

    stats = sync_stripe_products()
    has_errors = bool(stats.get("errors"))

    log_audit(
        user_id=str(user["id"]),
        action_type="STRIPE_SYNC",
        description="Stripe products/prices sync triggered",
        ip_address=request.remote_addr,
        metadata=stats,
    )

    return jsonify({"synced": True, "stats": stats}), 200 if not has_errors else 207


@payments_bp.route("/status", methods=["GET"])
@login_required
def payment_status(user_email: str):
    """
    Return the current status of a payment by Stripe session ID.

    When DB status is still 'pending', this endpoint proactively checks
    Stripe API to determine the real payment state. If Stripe confirms the
    session is paid, credits are added immediately and the DB is updated.

    This ensures the flow works even without the Stripe CLI webhook forwarder
    running (local dev). Idempotency via PaymentEvent prevents double-crediting
    if the webhook also fires later.

    Query params:
        session_id: Stripe checkout session ID (cs_...)

    Returns:
        200: {"status": "pending|completed|failed|cancelled|expired",
               "credits": <int>, "failure_reason": <str|null>}
        400/403/404: {"error": "..."}
    """
    from database.models import PaymentEvent, PaymentLog
    from modules.credit_system import add_credits
    from modules.payments.stripe_service import retrieve_session
    from datetime import datetime, timezone

    session_id = request.args.get("session_id", "").strip()
    if not session_id:
        return jsonify({"error": "session_id is required"}), 400

    user = get_user_by_email(user_email)
    if not user:
        return jsonify({"error": "User not found"}), 404

    db = SessionLocal()
    try:
        payment = db.query(PaymentTransaction).filter(
            PaymentTransaction.stripe_session_id == session_id
        ).first()

        if not payment:
            return jsonify({"error": "Payment record not found"}), 404

        if str(payment.user_id) != str(user["id"]):
            logger.warning(
                f"[payments] Ownership mismatch: {user_email} queried session {session_id}"
            )
            return jsonify({"error": "Forbidden"}), 403

        current_status = payment.status

        # Already resolved — return immediately, no Stripe call needed
        if current_status in ("completed", "failed", "cancelled", "expired"):
            return jsonify({
                "status": current_status,
                "credits": payment.credits,
                "failure_reason": payment.failure_reason,
            }), 200

        # Still pending — capture fields needed for potential credit processing
        payment_id_str = str(payment.id)
        credits_to_add = payment.credits
        package_id = payment.package_id
        user_id_str = str(payment.user_id)

    except Exception as e:
        logger.exception(f"[payments/status] DB error for session {session_id}: {e}")
        return jsonify({"error": "Internal server error"}), 500
    finally:
        db.close()

    # ── Status is still pending: ask Stripe directly ──────────────────────────
    # This handles local dev (Stripe CLI not running) and webhook delivery delays.
    try:
        stripe_session = retrieve_session(session_id)
    except Exception as e:
        logger.warning(f"[payments/status] Stripe retrieve failed for {session_id}: {e}")
        stripe_session = None

    if stripe_session is None:
        return jsonify({"status": "pending", "credits": credits_to_add, "failure_reason": None}), 200

    stripe_payment_status = getattr(stripe_session, "payment_status", None)
    stripe_session_status = getattr(stripe_session, "status", None)

    logger.info(
        f"[payments/status] Stripe says session={session_id} "
        f"payment_status={stripe_payment_status} status={stripe_session_status}"
    )

    # ── PAID: process credits now ─────────────────────────────────────────────
    if stripe_payment_status == "paid":
        payment_intent_id = getattr(stripe_session, "payment_intent", "") or ""
        amount_total = getattr(stripe_session, "amount_total", 0)
        currency = (getattr(stripe_session, "currency", "") or "").lower()
        poll_method_types = getattr(stripe_session, "payment_method_types", None) or []
        stripe_payment_method_type = poll_method_types[0] if poll_method_types else None
        
        session_mode = getattr(stripe_session, "mode", "payment")
        stripe_subscription_id = getattr(stripe_session, "subscription", None)
        
        # Use a deterministic synthetic event ID so the idempotency lock works
        # even when the real webhook later arrives (it uses a different event_id
        # so it will find the PaymentEvent already committed = skip gracefully)
        synthetic_event_id = f"poll_{session_id}"

        db2 = SessionLocal()
        try:
            # ── Idempotency check (poll already ran) ──────────────────────────
            already = db2.query(PaymentEvent).filter(
                PaymentEvent.stripe_event_id == synthetic_event_id
            ).first()
            if already:
                logger.info(f"[payments/status] Already processed via poll: {session_id}")
                return jsonify({"status": "completed", "credits": credits_to_add, "failure_reason": None}), 200

            # ── KEY FIX: Check if the REAL WEBHOOK already processed this session ──
            # The webhook records a PaymentEvent with stripe_session_id set to this
            # session. If that row exists the webhook beat the poll — skip entirely.
            webhook_already = db2.query(PaymentEvent).filter(
                PaymentEvent.stripe_session_id == session_id,
                PaymentEvent.stripe_event_id != synthetic_event_id  # exclude our own poll row
            ).first()
            if webhook_already:
                logger.info(
                    f"[payments/status] Webhook already processed session {session_id} "
                    f"(event={webhook_already.stripe_event_id}) — poll skipping credit grant"
                )
                return jsonify({"status": "completed", "credits": credits_to_add, "failure_reason": None}), 200

            user_row = db2.query(User).filter(User.id == user_id_str).first()
            if not user_row:
                logger.error(f"[payments/status] User {user_id_str} not found during poll")
                return jsonify({"status": "pending", "credits": credits_to_add, "failure_reason": None}), 200

            # Idempotency lock — insert poll sentinel BEFORE allocating credits
            # so that any concurrent poll request racing this one will hit the
            # unique constraint and fail, making only ONE path add credits.
            pe = PaymentEvent(
                stripe_event_id=synthetic_event_id,
                stripe_session_id=session_id,
                payment_transaction_id=payment_id_str,
                user_id=user_id_str,
                processed_at=datetime.now(timezone.utc),
            )
            db2.add(pe)
            db2.flush()  # fires unique constraint NOW — concurrent duplicate will raise here

            # Audit log record
            pl = PaymentLog(
                user_id=user_id_str,
                payment_transaction_id=payment_id_str,
                stripe_session_id=session_id,
                credits_added=credits_to_add,
                status="completed",
            )
            db2.add(pl)
            db2.flush()

            if session_mode == "subscription" and stripe_subscription_id:
                # Subscription: create record and allocate credits
                plan = get_active_plan_by_price_id(package_id)
                if not plan:
                     raise RuntimeError(f"Plan not found for price {package_id}")
                     
                allocate_subscription_credits(
                    db=db2,
                    user_uuid=user_id_str,
                    plan=plan,
                    stripe_subscription_id=stripe_subscription_id,
                    payment_transaction_id=payment_id_str,
                )
                credit_success = True # success is handled inside allocate_subscription_credits
            else:
                # One-off: add to permanent available_credits
                credit_success = add_credits(
                    client_id=user_id_str,
                    amount=credits_to_add,
                    reason="PURCHASE",
                    payment_transaction_id=payment_id_str,
                )
            
            if not credit_success:
                raise RuntimeError(f"Credit allocation failed for user {user_id_str}")

            # Process coupon/discount redemption (fallback for local dev without Stripe CLI webhook forwarding)
            try:
                from modules.payments.webhook import _process_coupon_redemption
                stripe_customer_id = getattr(stripe_session, "customer", None)
                expanded_session = stripe.checkout.Session.retrieve(
                    session_id,
                    expand=["discounts"],
                )
                expanded_dict = expanded_session.to_dict_recursive() if hasattr(expanded_session, 'to_dict_recursive') else dict(expanded_session)
                _process_coupon_redemption(
                    db=db2,
                    user_uuid=user_id_str,
                    stripe_customer_id=stripe_customer_id,
                    stripe_obj=expanded_dict,
                    stripe_session_id=session_id,
                    stripe_subscription_id=stripe_subscription_id,
                    currency=currency,
                )
            except Exception as coupon_err:
                logger.warning(f"[payments/status] Failed recording coupon redemption during status poll: {coupon_err}")

            db2.commit()
            logger.info(
                f"[payments/status] Credits added via Stripe API poll: "
                f"user={user_id_str} credits={credits_to_add} session={session_id}"
            )
        except Exception as e:
            db2.rollback()
            logger.exception(f"[payments/status] Credit processing error for {session_id}: {e}")
            return jsonify({"status": "pending", "credits": credits_to_add, "failure_reason": None}), 200
        finally:
            db2.close()

        # Update PaymentTransaction status (own session, non-blocking)
        _update_payment_status(
            payment_id_str, "completed",
            payment_intent_id=payment_intent_id,
            stripe_payment_method_type=stripe_payment_method_type,
        )

        try:
            sync_woocommerce_order_for_payment(payment_id_str, target_status="completed")
        except Exception as wc_err:
            logger.warning(f"[payments/status] WooCommerce order creation failed for payment {payment_id_str}: {wc_err}")

        try:
            zoho_service.upsert_validation_360_record(user_id_str)
        except Exception as ze:
            logger.error(f"[payments/status] Failed to sync to Zoho CRM: {ze}")

        try:
            log_audit(
                user_id=user_id_str,
                action_type="PAYMENT_SUCCESS",
                description=f"Payment completed via status poll: {credits_to_add} credits via '{package_id}'",
                metadata={"session_id": session_id, "payment_intent_id": payment_intent_id},
                ip_address=request.remote_addr,
                user_agent=request.headers.get("User-Agent"),
            )
        except Exception:
            pass

        return jsonify({"status": "completed", "credits": credits_to_add, "failure_reason": None}), 200

    # ── EXPIRED ────────────────────────────────────────────────────────────────
    if stripe_session_status == "expired":
        _update_payment_status(payment_id_str, "expired")
        try:
            sync_woocommerce_order_for_payment(payment_id_str, target_status="cancelled")
        except Exception as wc_err:
            logger.warning(f"[payments/status] WooCommerce order cancellation failed for payment {payment_id_str}: {wc_err}")
        return jsonify({"status": "expired", "credits": credits_to_add, "failure_reason": None}), 200

    # ── Still open / unpaid — keep polling ────────────────────────────────────
    return jsonify({"status": "pending", "credits": credits_to_add, "failure_reason": None}), 200


# ── Internal helpers (not exposed as routes) ────────────────────────────────

def _update_payment_status(
    payment_id: str,
    status: str,
    failure_reason: str | None = None,
    payment_intent_id: str | None = None,
    stripe_payment_method_type: str | None = None,
) -> None:
    """Update PaymentTransaction.status (and optionally failure_reason, payment_intent_id, payment_method_type) by payment UUID."""
    db = SessionLocal()
    try:
        payment = db.query(PaymentTransaction).filter(
            PaymentTransaction.id == payment_id
        ).first()
        if payment:
            payment.status = status
            payment.updated_at = datetime.now(timezone.utc)
            if status == "completed":
                payment.completed_at = datetime.now(timezone.utc)
            if failure_reason is not None:
                payment.failure_reason = failure_reason
            if payment_intent_id:
                payment.payment_intent_id = payment_intent_id
            if stripe_payment_method_type:
                payment.stripe_payment_method_type = stripe_payment_method_type
            db.commit()
    except Exception as e:
        db.rollback()
        logger.warning(f"[payments] _update_payment_status failed for {payment_id}: {e}")
    finally:
        db.close()


def _update_payment_stripe_session(
    payment_id: str,
    stripe_session_id: str,
    checkout_session_url: str | None = None,
    stripe_customer_id: str | None = None,
    expires_at=None,
) -> None:
    """Backfill Stripe session details on the PaymentTransaction after Stripe creates the session."""
    db = SessionLocal()
    try:
        payment = db.query(PaymentTransaction).filter(
            PaymentTransaction.id == payment_id
        ).first()
        if payment:
            payment.stripe_session_id = stripe_session_id
            payment.updated_at = datetime.now(timezone.utc)
            if checkout_session_url:
                payment.checkout_session_url = checkout_session_url
            if stripe_customer_id:
                payment.stripe_customer_id = stripe_customer_id
            if expires_at:
                payment.expires_at = expires_at
            db.commit()
    except Exception as e:
        db.rollback()
        logger.warning(f"[payments] _update_payment_stripe_session failed for {payment_id}: {e}")
    finally:
        db.close()

@payments_bp.route("/upgrade-subscription", methods=["POST"])
@login_required
def upgrade_subscription(user_email: str):
    """
    Upgrade an existing active subscription.
    """
    try:
        data = request.get_json(silent=True) or {}
        new_price_id = data.get("stripe_price_id", "").strip()
        
        if not new_price_id:
            return jsonify({"error": "new_price_id is required"}), 400
            
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({"error": "User not found"}), 404
            
        db = SessionLocal()
        try:
            # 1. Verify user has an active subscription
            sub = db.query(Subscription).filter(
                Subscription.user_id == user["id"],
                Subscription.status == 'active'
            ).first()
            
            if not sub:
                return jsonify({"error": "No active subscription found to upgrade."}), 400
                
            # Get current plan info to find old credits
            old_plan_credits = 0
            if sub.price and sub.price.product:
                old_plan_credits = sub.price.product.credits
                
            # 2. Verify new plan is valid
            new_plan = get_active_plan_by_price_id(new_price_id)
            if not new_plan or new_plan.get("plan_type") != "subscription":
                return jsonify({"error": "Invalid subscription plan selected."}), 400
                
            is_downgrade = new_plan["credits"] < old_plan_credits
            
            # 3. Call Stripe to modify subscription
            proration_behavior = 'none' if is_downgrade else 'always_invoice'
            updated_sub = modify_subscription(sub.stripe_subscription_id, new_price_id, proration_behavior=proration_behavior)
            if not updated_sub:
                return jsonify({"error": "Failed to update subscription on Stripe. Please try again."}), 500
                
            # 4. Create PaymentTransaction record for the upgrade/downgrade
            # Use latest_invoice ID as a unique identifier since there's no checkout session
            invoice_id = getattr(updated_sub, 'latest_invoice', None)
            
            # Idempotency check: If this invoice already has a transaction, reuse it
            session_id = invoice_id or f"{'downgrade' if is_downgrade else 'upgrade'}_{sub.stripe_subscription_id}_{datetime.now(timezone.utc).timestamp()}"
            
            existing_pt = None
            if invoice_id:
                existing_pt = db.query(PaymentTransaction).filter(
                    PaymentTransaction.stripe_session_id == invoice_id
                ).first()
            
            if existing_pt:
                payment = existing_pt
                payment_id_str = str(payment.id)
                logger.info(f"[payments] Reusing existing transaction {payment_id_str} for invoice {invoice_id}")
            else:
                payment = PaymentTransaction(
                    user_id=user["id"],
                    package_id=new_plan["stripe_price_id"],
                    stripe_price_id=new_plan["stripe_price_id"],
                    credits=new_plan["credits"],
                    amount_total=new_plan["price_cents"],
                    currency=new_plan["currency"],
                    status="completed",
                    stripe_session_id=session_id,
                    stripe_customer_id=user.get("stripe_customer_id"),
                    ip_address=request.remote_addr,
                    completed_at=datetime.now(timezone.utc),
                )
                db.add(payment)
                db.flush()  # Get the payment ID
                payment_id_str = str(payment.id)
            
            if is_downgrade:
                # For downgrades, we don't allocate credits immediately.
                # The change takes effect at the next renewal.
                effective_date = sub.current_period_end
                effective_date_str = effective_date.strftime("%d %b %Y") if effective_date else "the end of the current cycle"

                log_audit(
                    user_id=str(user["id"]),
                    action_type="SUBSCRIPTION_DOWNGRADE_SCHEDULED",
                    description=f"Downgrade scheduled: {sub.stripe_subscription_id} to {new_price_id} (Takes effect next cycle)",
                    ip_address=request.remote_addr,
                    user_agent=request.headers.get("User-Agent"),
                    metadata={
                        "old_price_id": sub.price.stripe_price_id if sub.price else None,
                        "new_price_id": new_price_id,
                        "stripe_subscription_id": sub.stripe_subscription_id,
                        "payment_transaction_id": payment_id_str,
                        "effective_at": effective_date_str,
                    }
                )
                db.commit()
                try:
                    sync_woocommerce_order_for_payment(payment_id_str, target_status="cancelled")
                except Exception as wc_err:
                    logger.warning(f"[payments] WooCommerce downgrade order update failed for payment {payment_id_str}: {wc_err}")
                return jsonify({
                    "success": True, 
                    "message": f"Your plan has been changed. Since this is a downgrade, it will take effect at {effective_date_str}. You can continue using your remaining credits until then."
                }), 200

            # 5. Immediate Credit Allocation for UPGRADES (Fallback for missing webhooks)
            # This ensures credits are added immediately and the DB is updated.
            # We use a synthetic event ID to maintain idempotency via PaymentEvent.
            credits_to_add = max(0, new_plan["credits"] - old_plan_credits)
            synthetic_event_id = f"poll_upgrade_{invoice_id}" if invoice_id else f"poll_upgrade_{sub.stripe_subscription_id}_{new_price_id}"
            already = db.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == synthetic_event_id).first()
            
            if not already:
                # Mark as processed immediately
                pe = PaymentEvent(
                    stripe_event_id=synthetic_event_id,
                    stripe_session_id=sub.stripe_subscription_id,
                    payment_transaction_id=payment_id_str,
                    user_id=user["id"],
                    processed_at=datetime.now(timezone.utc),
                )
                db.add(pe)
                
                # Create PaymentLog for audit trail
                # Note: credits_added will be calculated inside allocate_subscription_credits
                # We'll just update it here for the log if we know the delta, 
                # but allocate_subscription_credits handles the ledger.
                pl = PaymentLog(
                    user_id=user["id"],
                    payment_transaction_id=payment_id_str,
                    stripe_session_id=sub.stripe_subscription_id,
                    credits_added=credits_to_add,
                    status="completed",
                )
                db.add(pl)
                
                # Allocate credits using the new upgrade logic
                allocate_subscription_credits(
                    db=db,
                    user_uuid=user["id"],
                    plan=new_plan,
                    stripe_subscription_id=sub.stripe_subscription_id,
                    payment_transaction_id=payment_id_str,
                    is_upgrade=True,
                    old_plan_credits=old_plan_credits
                )
                db.commit()
                logger.info(f"[payments] Credits allocated immediately for upgrade: {user_email} (Delta: {credits_to_add})")

                try:
                    sync_woocommerce_order_for_payment(payment_id_str, target_status="completed")
                except Exception as wc_err:
                    logger.warning(f"[payments] WooCommerce upgrade order creation failed for payment {payment_id_str}: {wc_err}")

            try:
                zoho_service.upsert_validation_360_record(str(user["id"]))
            except Exception as ze:
                logger.error(f"[payments] Failed to sync upgrade to Zoho CRM: {ze}")

            log_audit(
                user_id=str(user["id"]),
                action_type="SUBSCRIPTION_UPGRADE_SUCCESS",
                description=f"Upgraded subscription {sub.stripe_subscription_id} to {new_price_id}",
                ip_address=request.remote_addr,
                user_agent=request.headers.get("User-Agent"),
                metadata={
                    "old_price_id": sub.price.stripe_price_id if sub.price else None,
                    "new_price_id": new_price_id,
                    "stripe_subscription_id": sub.stripe_subscription_id,
                    "payment_transaction_id": payment_id_str,
                    "credits_added": credits_to_add
                }
            )
            
            return jsonify({
                "success": True, 
                "message": "Subscription upgraded successfully. Your credits have been updated.",
                "credits": credits_to_add
            }), 200
            
        except Exception as e:
            db.rollback()
            logger.exception(f"[payments] Error upgrading subscription for {user_email}: {e}")
            return jsonify({"error": "Internal server error"}), 500
        finally:
            db.close()
            
    except Exception as e:
        logger.exception(f"[payments] Error upgrading subscription for {user_email}: {e}")
        return jsonify({"error": "Internal server error"}), 500
