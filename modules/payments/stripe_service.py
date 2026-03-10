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
        Stripe Customer ID string, or None on failure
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
    plan: dict,
    payment_id: str,
    success_url: str,
    cancel_url: str,
) -> dict | None:
    """
    Create a Stripe Checkout Session for the given credit plan (from DB).

    For one-off bundles  -> mode='payment'
    For subscriptions    -> mode='subscription' with recurring price_data.

    Args:
        user_id: Internal user UUID (stored in session metadata).
        user_email: User's email (used to upsert Stripe customer).
        stripe_customer_id: Existing Stripe customer ID (may be None for new users).
        plan: Dict returned by stripe_sync.get_active_plan_by_price_id().
        payment_id: UUID of the PaymentTransaction row created before this call.
        success_url: Redirect URL on payment success.
        cancel_url: Redirect URL on payment cancel.

    Returns:
        dict with keys `checkout_url`, `stripe_session_id`, and `stripe_customer_id`, or None on failure.
    """
    is_subscription = plan.get("plan_type") == "subscription"
    interval = plan.get("interval")  # 'month' or 'year' for subscription plans
    price_id = plan.get("stripe_price_id")

    # Upsert Stripe customer -- subscriptions require a customer; one-off benefits too
    customer_id = upsert_stripe_customer(user_email, stripe_customer_id)

    try:
        # Build price_data -- subscriptions include a 'recurring' block
        if is_subscription and interval:
            price_data = {
                "currency": plan["currency"],
                "product_data": {
                    "name": plan["name"],
                    "description": (
                        f"{plan['credits']} credits per month. Credits reset each billing cycle and do not roll over."
                        if interval == "month"
                        else f"{plan['credits']} credits/month delivered monthly. Annual upfront payment."
                    ),
                },
                "unit_amount": plan["price_cents"],
                "recurring": {"interval": interval},
            }
            mode = "subscription"
        else:
            price_data = {
                "currency": plan["currency"],
                "product_data": {
                    "name": f"{plan['name']} ({plan['credits']} Credits)",
                    "description": plan.get("description", f"Add {plan['credits']} validation credits to your account. Credits never expire."),
                },
                "unit_amount": plan["price_cents"],
            }
            mode = "payment"

        session_params = {
            "payment_method_types": ["card"],
            "line_items": [{"price_data": price_data, "quantity": 1}],
            "mode": mode,
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": {
                "user_id": user_id,
                "stripe_price_id": price_id,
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
