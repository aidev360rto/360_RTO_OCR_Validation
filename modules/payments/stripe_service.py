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
    discounts: list | None = None,
    promotion_code: str | None = None,
    extra_metadata: dict | None = None,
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
        discounts: List of discount dicts e.g. [{"promotion_code": "promo_1U6luYPHh13HHBqVgJyZQoeL"}]
        promotion_code: Optional Stripe Promotion Code ID string.
        extra_metadata: Additional metadata dict to merge into session metadata.

    Returns:
        dict with keys `checkout_url`, `stripe_session_id`, and `stripe_customer_id`, or None on failure.
    """
    is_subscription = plan.get("plan_type") == "subscription"
    interval = plan.get("interval")  # 'month' or 'year' for subscription plans
    price_id = plan.get("stripe_price_id")

    # Upsert Stripe customer -- subscriptions require a customer; one-off benefits too
    customer_id = upsert_stripe_customer(user_email, stripe_customer_id)

    try:
        # Use the Stripe Price ID directly so pricing/description is managed in Stripe Dashboard
        mode = "subscription" if is_subscription else "payment"
        
        meta = {
            "user_id": user_id,
            "stripe_price_id": price_id,
            "payment_id": payment_id,
        }
        if extra_metadata and isinstance(extra_metadata, dict):
            meta.update(extra_metadata)

        session_params = {
            "payment_method_types": ["card"],
            "line_items": [{"price": price_id, "quantity": 1}],
            "mode": mode,
            # NOTE: do NOT set allow_promotion_codes here — it is mutually exclusive
            # with the 'discounts' field. It is set below only when no discount is applied.
            "success_url": success_url,
            "cancel_url": cancel_url,
            "metadata": meta,
        }

        if discounts:
            # Pre-applied discount (e.g. promo_code from URL). Stripe forbids
            # allow_promotion_codes=True when discounts is also set.
            session_params["discounts"] = discounts
        elif promotion_code:
            if promotion_code.startswith("promo_"):
                session_params["discounts"] = [{"promotion_code": promotion_code}]
            else:
                session_params["discounts"] = [{"coupon": promotion_code}]
        else:
            # No pre-applied discount — allow the customer to enter a code at checkout.
            session_params["allow_promotion_codes"] = True

        if customer_id:
            session_params["customer"] = customer_id
        else:
            # Fallback if no customer, though your code always tries to create one
            session_params["customer_email"] = user_email

        # For one-off payments, explicitly tell Stripe to send a receipt
        if mode == "payment":
            session_params["payment_intent_data"] = {
                "receipt_email": user_email
            }
        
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
    return stripe.Webhook.construct_event(payload, sig_header, (secret or "").strip())

def modify_subscription(subscription_id: str, new_price_id: str, proration_behavior: str = 'always_invoice') -> dict | None:
    """
    Upgrade or downgrade an existing subscription.
    
    Args:
        subscription_id: Stripe Subscription ID (sub_...).
        new_price_id: The new Stripe Price ID to switch to.
        proration_behavior: 'always_invoice', 'create_prorations', or 'none'.
        
    Returns:
        The updated Stripe Subscription object or None.
    """
    try:
        # Retrieve the subscription to get the current item ID
        subscription = stripe.Subscription.retrieve(subscription_id)
        item_id = subscription['items']['data'][0].id
        
        # Update the subscription
        updated_subscription = stripe.Subscription.modify(
            subscription_id,
            cancel_at_period_end=False,
            proration_behavior=proration_behavior,
            items=[{
                'id': item_id,
                'price': new_price_id,
            }],
        )
        
        return updated_subscription
        
    except stripe.StripeError as e:
        logger.error(f"[stripe_service] modify_subscription failed for {subscription_id}: {e}")
        return None


def update_stripe_product_price(stripe_product_id: str, new_price_cents: int, currency: str = "aud") -> tuple[bool, str | None, str | None]:
    """
    Updates the price of a Stripe product by creating a new price and setting it as default.
    Also archives/deactivates the old price.

    Returns:
        (success, new_price_id, error_message)
    """
    # Force api_key loading
    stripe.api_key = stripe.api_key or os.getenv("STRIPE_SECRET_KEY")
    try:
        product = stripe.Product.retrieve(stripe_product_id)
        if not product:
            return False, None, "Product not found on Stripe"
        
        old_price_id = product.get("default_price")
        recurring = None
        if old_price_id:
            try:
                old_price = stripe.Price.retrieve(old_price_id)
                if old_price.get("recurring"):
                    recurring = {
                        "interval": old_price["recurring"]["interval"],
                        "interval_count": old_price["recurring"].get("interval_count")
                    }
            except Exception as e:
                logger.warning(f"[stripe_service] Failed to retrieve old price details for {old_price_id}: {e}")

        # Create the new price
        price_params = {
            "product": stripe_product_id,
            "unit_amount": new_price_cents,
            "currency": currency,
        }
        if recurring:
            price_params["recurring"] = recurring

        new_price = stripe.Price.create(**price_params)

        # Set new default price on product
        stripe.Product.modify(stripe_product_id, default_price=new_price.id)

        # Archive old price
        if old_price_id:
            try:
                stripe.Price.modify(old_price_id, active=False)
            except Exception as e:
                logger.warning(f"[stripe_service] Failed to archive old price {old_price_id}: {e}")

        return True, new_price.id, None
    except Exception as e:
        logger.exception(f"[stripe_service] Stripe price update failed for {stripe_product_id}: {e}")
        return False, None, str(e)

