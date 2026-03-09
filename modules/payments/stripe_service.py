"""
modules/payments/stripe_service.py

Stripe API communication layer.
Responsible for creating checkout sessions and constructing webhook events.
Never exposes secret keys or raw Stripe objects to callers.
"""

import os
import logging
from datetime import datetime, timezone

import stripe

from modules.payments.config import CREDIT_PACKAGES

logger = logging.getLogger(__name__)

# Load once at import time — never passed to the client
stripe.api_key = os.getenv("STRIPE_SECRET_KEY")


def upsert_stripe_customer(email: str, existing_customer_id: str | None = None) -> str | None:
    """
    Return an existing Stripe Customer ID, or create a new one.

    Args:
        email: The user's email address.
        existing_customer_id: stripe_customer_id already stored on the User row (may be None).

    Returns:
        Stripe Customer ID string, or None on failure.
    """
    try:
        if existing_customer_id:
            # Verify the customer still exists on Stripe's side
            customer = stripe.Customer.retrieve(existing_customer_id)
            if not getattr(customer, "deleted", False):
                return existing_customer_id

        # Create a new customer
        customer = stripe.Customer.create(email=email)
        return customer.id

    except stripe.StripeError as e:
        logger.error(f"[stripe_service] upsert_stripe_customer failed for {email}: {e}")
        return None


def create_checkout_session(
    user_id: str,
    user_email: str,
    stripe_customer_id: str | None,
    package_id: str,
    payment_id: str,
    success_url: str,
    cancel_url: str,
) -> dict | None:
    """
    Create a Stripe Checkout Session for the given credit package.

    Args:
        user_id: Internal user UUID (stored in session metadata).
        user_email: User's email (used to upsert Stripe customer).
        stripe_customer_id: Existing Stripe customer ID (may be None for new users).
        package_id: Key from CREDIT_PACKAGES config (validated by caller).
        payment_id: UUID of the PaymentTransaction row created before this call.
        success_url: Redirect URL on payment success.
        cancel_url: Redirect URL on payment cancel.

    Returns:
        dict with keys `checkout_url`, `stripe_session_id`, and `stripe_customer_id`, or None on failure.
    """
    package = CREDIT_PACKAGES.get(package_id)
    if not package:
        logger.error(f"[stripe_service] Unknown package_id: {package_id}")
        return None

    # Upsert Stripe customer — enables saved cards / future payment methods
    customer_id = upsert_stripe_customer(user_email, stripe_customer_id)

    try:
        session_params = {
            "payment_method_types": ["card"],
            "line_items": [
                {
                    "price_data": {
                        "currency": package["currency"],
                        "product_data": {
                            "name": f"{package['name']} — {package['credits']} Credits",
                            "description": f"Add {package['credits']} validation credits to your account.",
                        },
                        "unit_amount": package["price_cents"],
                    },
                    "quantity": 1,
                }
            ],
            "mode": "payment",
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": {
                "user_id": user_id,
                "credit_package_id": package_id,
                "payment_id": payment_id,
            },
        }

        if customer_id:
            session_params["customer"] = customer_id

        session = stripe.checkout.Session.create(**session_params)

        return {
            "checkout_url": session.url,
            "stripe_session_id": session.id,
            "stripe_customer_id": customer_id,
            "expires_at": datetime.fromtimestamp(session.expires_at, tz=timezone.utc) if getattr(session, "expires_at", None) else None,
        }

    except stripe.StripeError as e:
        logger.error(f"[stripe_service] create_checkout_session failed for user {user_id}: {e}")
        return None


def retrieve_session(session_id: str):
    """
    Retrieve a Stripe Checkout Session by ID.

    Args:
        session_id: Stripe session ID string.

    Returns:
        Stripe Session object or None.
    """
    try:
        return stripe.checkout.Session.retrieve(session_id)
    except stripe.StripeError as e:
        logger.error(f"[stripe_service] retrieve_session failed for {session_id}: {e}")
        return None


def construct_webhook_event(payload: bytes, sig_header: str, secret: str):
    """
    Construct and verify a Stripe Webhook event.

    Args:
        payload: Raw request body bytes.
        sig_header: Value of the Stripe-Signature HTTP header.
        secret: STRIPE_WEBHOOK_SECRET from environment.

    Returns:
        Stripe Event object.

    Raises:
        stripe.error.SignatureVerificationError: If signature is invalid.
        stripe.error.StripeError: On other Stripe errors.
        ValueError: If payload is invalid.
    """
    return stripe.Webhook.construct_event(payload, sig_header, secret)
