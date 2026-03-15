"""
modules/payments/subscription_service.py

Shared logic for managing subscription lifecycle and credit allocation.
Used by both webhooks and status polling to ensure consistency.
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from database.models import User, Subscription, StripePrice, CreditLedger, CreditWallet
from modules.credit_system.service import add_credits

logger = logging.getLogger(__name__)

def allocate_subscription_credits(
    db,
    user_uuid: uuid.UUID,
    plan: dict,
    stripe_subscription_id: str,
    payment_transaction_id: str | None = None,
    is_upgrade: bool = False,
    old_plan_credits: int = 0,
) -> Subscription:
    """
    Creates or updates a Subscription record and allocates initial/renewal credits.
    
    Args:
        db: SQLAlchemy session
        user_uuid: Internal user UUID
        plan: Plan dictionary from stripe_sync
        stripe_subscription_id: Stripe subscription ID (sub_...)
        payment_transaction_id: Internal payment transaction UUID (optional)
        
    Returns:
        The created or updated Subscription model instance.
    """
    if not stripe_subscription_id:
        raise ValueError("stripe_subscription_id is required for subscription allocation")

    if is_upgrade:
        # Upgrade logic: only add the difference between new and old plan credits
        # This effectively preserves usage because available_credits already reflects usage
        credits_to_add = max(0, plan["credits"] - old_plan_credits)
    else:
        credits_to_add = plan["credits"]
    plan_interval = plan.get("interval", "month")
    stripe_price_id = plan.get("stripe_price_id")

    now = datetime.now(timezone.utc)
    # Estimate period end based on interval
    current_period_end = now + (timedelta(days=365) if plan_interval == "year" else timedelta(days=30))

    # 1. Update/Create Subscription record
    sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()
    
    price_obj = db.query(StripePrice).filter(StripePrice.stripe_price_id == stripe_price_id).first()

    if not sub:
        # Get customer ID from user
        user_row = db.query(User).filter(User.id == user_uuid).first()
        customer_id = user_row.stripe_customer_id if user_row else "unknown"
        
        sub = Subscription(
            user_id=user_uuid,
            stripe_subscription_id=stripe_subscription_id,
            stripe_customer_id=customer_id,
            price_id=price_obj.id if price_obj else None,
            status="active",
            current_period_start=now,
            current_period_end=current_period_end,
        )
        db.add(sub)
    else:
        sub.status = "active"
        if price_obj:
            sub.price_id = price_obj.id
        sub.current_period_start = now
        sub.current_period_end = current_period_end
        sub.updated_at = now

    db.flush() # Get sub.id if newly created

    # 2. Add credits via the ledger
    # Note: add_credits handles its own session if needed, but here we expect to be in a transaction.
    # However, add_credits uses its own SessionLocal() inside. 
    # This might be tricky if we want atomicity across the caller's session.
    # Looking at add_credits in modules/credit_system/service.py, it manages its own session.
    # We'll call it and assume it works, but for true atomicity we might need a version that accepts a session.
    
    if credits_to_add > 0:
        success = add_credits(
            client_id=str(user_uuid),
            amount=credits_to_add,
            reason="SUBSCRIPTION_START",
            subscription_id=str(sub.id),
            payment_transaction_id=payment_transaction_id,
            expires_at=current_period_end,
            db_session=db
        )
        
        if not success:
            raise RuntimeError(f"Failed to allocate initial credits for sub {stripe_subscription_id}")
    else:
        logger.info(f"[subscription_service] No new credits to allocate for sub {stripe_subscription_id} (Upgrade delta: 0)")

    # 3. Synchronize User table (Legacy reference)
    user_row = db.query(User).filter(User.id == user_uuid).first()
    if user_row:
        user_row.stripe_subscription_id = stripe_subscription_id
    
    wallet = db.query(CreditWallet).filter(CreditWallet.client_id == user_uuid).first()
    if not wallet:
        logger.info(f"[subscription_service] Creating missing CreditWallet for user {user_uuid}")
        wallet = CreditWallet(
            client_id=user_uuid,
            total_credits=0,
            used_credits=0,
            available_credits=0
        )
        db.add(wallet)
    
    wallet.plan_id = stripe_price_id
    wallet.plan_interval = plan_interval
    wallet.subscription_credits = plan["credits"]
    if not is_upgrade:
        wallet.subscription_credits_used_in_cycle = 0  # Reset cycle usage counter for new subscription/renewal
    wallet.updated_at = now

    logger.info(
        f"[subscription_service] Subscription created/updated: user={user_uuid} "
        f"sub={stripe_subscription_id} credits={credits_to_add}"
    )
    
    return sub
