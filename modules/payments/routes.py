"""
modules/payments/routes.py

Payment checkout API routes.
Blueprint prefix: /api/payments (registered in app.py)
"""

import os
import logging
from flask import Blueprint, request, jsonify

from utils.Tools import login_required
from utils.limiter import limiter
from utils.user_service import get_user_by_email, get_user_by_id
from modules.payments.config import CREDIT_PACKAGES
from modules.payments.stripe_service import create_checkout_session
from database.engine import SessionLocal
from database.models import User
from modules.admin.audit_service import log_audit

logger = logging.getLogger(__name__)

payments_bp = Blueprint("payments", __name__)


@payments_bp.route("/create-checkout-session", methods=["POST"])
@login_required
@limiter.limit("5 per minute")
def create_checkout(user_email: str):
    """
    Create a Stripe Checkout Session for a credit package purchase.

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
        package_id = data.get("package_id", "").strip()

        # Validate package_id against server-side config only
        if not package_id or package_id not in CREDIT_PACKAGES:
            return jsonify({
                "error": f"Invalid package_id. Choose from: {', '.join(CREDIT_PACKAGES.keys())}"
            }), 400

        # Retrieve user record to get stripe_customer_id
        user = get_user_by_email(user_email)
        if not user:
            return jsonify({"error": "User not found"}), 404

        success_url = os.getenv(
            "STRIPE_SUCCESS_URL",
            request.host_url.rstrip("/") + "/profile-page?payment=success"
        )
        cancel_url = os.getenv(
            "STRIPE_CANCEL_URL",
            request.host_url.rstrip("/") + "/profile-page?payment=cancel"
        )

        result = create_checkout_session(
            user_id=str(user["id"]),
            user_email=user_email,
            stripe_customer_id=user.get("stripe_customer_id"),
            package_id=package_id,
            success_url=success_url + "?session_id={CHECKOUT_SESSION_ID}",
            cancel_url=cancel_url,
        )

        if not result:
            logger.error(f"[payments] Checkout session creation failed for {user_email}")
            return jsonify({"error": "Failed to create payment session. Please try again."}), 500

        # Persist the returned Stripe customer ID to avoid re-creating customers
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
            description=f"Checkout session created for package '{package_id}'",
            ip_address=request.remote_addr,
            user_agent=request.headers.get("User-Agent"),
            metadata={"package_id": package_id},
        )

        logger.info(f"[payments] Checkout session created for user {user_email}, package={package_id}")

        return jsonify({"checkout_url": result["checkout_url"]}), 200

    except Exception as e:
        logger.exception(f"[payments] Unexpected error in create_checkout for {user_email}: {e}")
        return jsonify({"error": "An internal error occurred. Please try again."}), 500


@payments_bp.route("/packages", methods=["GET"])
@login_required
def list_packages(user_email: str):
    """
    Return available credit packages (without internal price_cents exposure).

    Returns:
        200: {"packages": [...]}
    """
    packages = [
        {
            "id": pkg_id,
            "name": pkg["name"],
            "credits": pkg["credits"],
            "price_display": f"${pkg['price_cents'] / 100:.2f} {pkg['currency'].upper()}",
        }
        for pkg_id, pkg in CREDIT_PACKAGES.items()
    ]
    return jsonify({"packages": packages}), 200
