"""
modules/payments/subscription_service.py

Shared logic for managing subscription lifecycle and credit allocation.
Used by both webhooks and status polling to ensure consistency.
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta
from sqlalchemy import func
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

    now = datetime.now(timezone.utc)
    
    # 1. Update/Create Subscription record
    sub = db.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()
    price_obj = db.query(StripePrice).filter(StripePrice.stripe_price_id == plan.get("stripe_price_id")).first()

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
        db.flush()

    period_start = sub.current_period_start if sub and sub.current_period_start else now - timedelta(hours=1)

    if is_upgrade:
        # Step 8 (Idempotency): Prevent duplicate upgrade credits in the same cycle
        existing_upgrade = db.query(CreditLedger).filter(
            CreditLedger.subscription_id == sub.id if sub else None,
            CreditLedger.reason == 'SUBSCRIPTION_UPGRADE',
            CreditLedger.created_at >= period_start
        ).first()
        
        if existing_upgrade:
            logger.info(f"[subscription_service] Upgrade credits already granted for sub {stripe_subscription_id} in this cycle. Skipping.")
            return sub

        # Step 2: Fetch Current Usage (DEBIT entries since current_period_start)
        # Use sub.current_period_start if available, else default to now (though it should be available for active subs)
        period_start = sub.current_period_start if sub and sub.current_period_start else now
        
        credits_used = db.query(func.abs(func.sum(CreditLedger.amount))).filter(
            CreditLedger.client_id == user_uuid,
            CreditLedger.entry_type == 'DEBIT',
            CreditLedger.created_at >= period_start
        ).scalar() or 0
        
        # Step 4: Calculate credits to grant (Top-up logic)
        # We want the user to end up with: (New Plan Total - usage)
        # They currently have: (Old Plan Total - usage) + any one-off credits
        # So we grant: (New Plan Total - usage) - (Old Plan Total - usage) = (New Plan Total - Old Plan Total)
        # But we must handle overage cases where usage > old_plan.
        
        old_allotment = wallet.subscription_credits or 0
        new_allotment = plan["credits"]
        
        # Remaining potential of old plan
        current_sub_rem = max(0, old_allotment - int(credits_used))
        # Remaining potential of new plan
        target_sub_rem = max(0, new_allotment - int(credits_used))
        
        credits_to_add = max(0, target_sub_rem - current_sub_rem)
        reason = "SUBSCRIPTION_UPGRADE"
        
        logger.info(
            f"[subscription_service] Upgrade calculation: "
            f"old_total={old_allotment}, new_total={new_allotment}, used={credits_used}, "
            f"current_rem={current_sub_rem}, target_rem={target_sub_rem}, grant={credits_to_add}"
        )
    else:
        credits_to_add = plan["credits"]
        reason = "SUBSCRIPTION_START"

    plan_interval = plan.get("interval", "month")
    stripe_price_id = plan.get("stripe_price_id")

    # Estimate period end based on interval
    current_period_end = now + (timedelta(days=365) if plan_interval == "year" else timedelta(days=30))

    # 1. Update/Create Subscription record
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
        # For renewals/initial starts, we might reset the period. 
        # For upgrades, Stripe usually keeps the billing cycle (current_period_end stays same).
        # We'll update the start/end only if it's NOT an upgrade or if they are missing.
        if not is_upgrade or not sub.current_period_start:
            sub.current_period_start = now
            sub.current_period_end = current_period_end
        elif is_upgrade and plan_interval == "year":
            # Monthly → annual upgrade: extend end date to reflect new annual billing cycle
            sub.current_period_end = current_period_end
        sub.updated_at = now

    db.flush() # Get sub.id if newly created

    # 2. Add credits via the ledger
    if credits_to_add > 0:
        # For annual plans, we drop credits monthly. The first month's credits
        # should expire in 30 days, just like the subsequent monthly drops.
        if plan.get("interval") == "year" and not is_upgrade:
            expiry_for_credits = now + timedelta(days=30)
        else:
            expiry_for_credits = sub.current_period_end

        success = add_credits(
            client_id=str(user_uuid),
            amount=credits_to_add,
            reason=reason,
            subscription_id=str(sub.id),
            payment_transaction_id=payment_transaction_id,
            expires_at=expiry_for_credits,
            db_session=db
        )
        
        if not success:
            raise RuntimeError(f"Failed to allocate {reason} credits for sub {stripe_subscription_id}")
    else:
        logger.info(f"[subscription_service] No new credits to allocate for sub {stripe_subscription_id} ({reason} delta: 0)")

    # 3. Synchronize User table (Legacy reference)
    user_row = db.query(User).filter(User.id == user_uuid).first()
    if user_row:
        user_row.stripe_subscription_id = stripe_subscription_id
    
    wallet.plan_id = stripe_price_id
    wallet.plan_interval = plan_interval
    wallet.subscription_credits = plan["credits"]
    wallet.subscription_end_date = sub.current_period_end  # Keep wallet in sync for legacy references
    if not is_upgrade:
        wallet.subscription_credits_used_in_cycle = 0  # Reset cycle usage counter for new subscription/renewal
    wallet.updated_at = now

    logger.info(
        f"[subscription_service] Subscription created/updated: user={user_uuid} "
        f"sub={stripe_subscription_id} credits={credits_to_add}"
    )
    
    return sub
