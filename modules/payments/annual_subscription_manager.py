"""
modules/payments/annual_subscription_manager.py

Manages monthly credit distribution for annual subscription plans.

Why this exists:
  Stripe only fires invoice.paid ONCE per year for annual subscriptions.
  Credits must be distributed monthly so users get their allocation
  at the start of each billing month, not all upfront or all at year-end.

Distribution model:
  - Month 1  : Credits granted via checkout.session.completed (SUBSCRIPTION_START)
  - Months 2-12: This manager drops credits every 30 days (SUBSCRIPTION_MONTHLY_DROP)
  - Each drop : Expires unused credits from the previous month, grants fresh credits
  - Year end  : Stripe fires invoice.paid → handled by webhook.py renewal logic

How to trigger:
  Option A — APScheduler (recommended for production):
      from modules.payments.annual_subscription_manager import run_annual_credit_distributions
      scheduler.add_job(run_annual_credit_distributions, 'interval', hours=6, id='annual_credits')

  Option B — App startup (catches missed drops during downtime):
      run_annual_credit_distributions()

  Option C — Admin route (for manual testing):
      POST /admin/annual-credits/run

Idempotency:
  Safe to run multiple times. Each subscription is only processed if
  30 days have passed since its last SUBSCRIPTION_START or SUBSCRIPTION_MONTHLY_DROP.
"""

import uuid
import logging
from datetime import datetime, timezone, timedelta

from flask import Blueprint, jsonify
from sqlalchemy import func

from database.engine import SessionLocal
from database.models import (
    Subscription, CreditWallet, CreditLedger,
    StripePrice, StripeProduct, User,
)
from modules.credit_system.service import add_credits

logger = logging.getLogger(__name__)

# Stripe sends invoice.paid once per year.
# We manage the intermediate 11 monthly drops ourselves.
MAX_MONTHLY_DROPS = 11          # months 2-12 (month 1 = SUBSCRIPTION_START)
MONTHLY_WINDOW_DAYS = 30        # days between drops

annual_mgr_bp = Blueprint("annual_subscription_manager", __name__)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

def run_annual_credit_distributions() -> dict:
    """
    Scan all active annual subscriptions and distribute monthly credits where due.

    Returns:
        {"processed": int, "skipped": int, "errors": int}
    """
    db = SessionLocal()
    summary = {"processed": 0, "skipped": 0, "errors": 0}

    try:
        annual_subs = (
            db.query(Subscription)
            .join(StripePrice, Subscription.price_id == StripePrice.id)
            .filter(
                Subscription.status == "active",
                StripePrice.billing_interval == "year",
            )
            .all()
        )

        logger.info(f"[annual_mgr] Found {len(annual_subs)} active annual subscriptions to check")

        for sub in annual_subs:
            try:
                result = _process_subscription(sub, db)
                if result == "processed":
                    summary["processed"] += 1
                    logger.info(f"[annual_mgr] Sub {sub.id}: monthly drop executed successfully")
                else:
                    summary["skipped"] += 1
            except Exception as e:
                summary["errors"] += 1
                db.rollback()
                logger.error(f"[annual_mgr] Sub {sub.id}: error during monthly drop — {e}", exc_info=True)

    finally:
        db.close()

    logger.info(
        f"[annual_mgr] Distribution run complete: "
        f"processed={summary['processed']} skipped={summary['skipped']} errors={summary['errors']}"
    )
    return summary


# ---------------------------------------------------------------------------
# Core logic
# ---------------------------------------------------------------------------

def _process_subscription(sub: Subscription, db) -> str:
    """
    Evaluate and execute a monthly drop for one annual subscription.

    Returns:
        'processed' — drop was executed
        'skipped'   — drop not yet due or not applicable
    """
    now = datetime.now(timezone.utc)

    # Guard 1: Subscription must still be within its annual period.
    # When it expires, Stripe fires invoice.paid (billing_reason=subscription_cycle)
    # which is handled by webhook.py — not this manager.
    if sub.current_period_end and now >= sub.current_period_end:
        logger.debug(f"[annual_mgr] Sub {sub.id}: annual period ended, skipping")
        return "skipped"

    # Guard 2: Find the last credit event — either the initial start or a previous drop.
    # We check BOTH so the first drop happens 30 days after SUBSCRIPTION_START,
    # not immediately on first use (bug in the old lazy-drop approach).
    last_credit = (
        db.query(CreditLedger)
        .filter(
            CreditLedger.subscription_id == sub.id,
            CreditLedger.entry_type == "CREDIT",
            CreditLedger.reason.in_(["SUBSCRIPTION_START", "SUBSCRIPTION_MONTHLY_DROP"]),
        )
        .order_by(CreditLedger.created_at.desc())
        .first()
    )

    if not last_credit:
        logger.warning(f"[annual_mgr] Sub {sub.id}: no SUBSCRIPTION_START credit found — skipping")
        return "skipped"

    # Guard 3: 30 days must have passed since the last credit drop/start.
    next_drop_due = last_credit.created_at.replace(tzinfo=timezone.utc) + timedelta(days=MONTHLY_WINDOW_DAYS)
    if now < next_drop_due:
        logger.debug(
            f"[annual_mgr] Sub {sub.id}: next drop due {next_drop_due.date()}, "
            f"today is {now.date()} — skipping"
        )
        return "skipped"

    # Guard 4: Maximum 11 drops per annual period (months 2–12).
    # Month 1 = SUBSCRIPTION_START, not a MONTHLY_DROP.
    existing_drops = (
        db.query(func.count(CreditLedger.id))
        .filter(
            CreditLedger.subscription_id == sub.id,
            CreditLedger.reason == "SUBSCRIPTION_MONTHLY_DROP",
            CreditLedger.created_at >= sub.current_period_start,
        )
        .scalar() or 0
    )

    if existing_drops >= MAX_MONTHLY_DROPS:
        logger.info(f"[annual_mgr] Sub {sub.id}: all 11 monthly drops already distributed — skipping")
        return "skipped"

    # Resolve plan details
    price = db.query(StripePrice).filter(StripePrice.id == sub.price_id).first()
    if not price:
        logger.warning(f"[annual_mgr] Sub {sub.id}: StripePrice not found — skipping")
        return "skipped"

    product = db.query(StripeProduct).filter(
        StripeProduct.stripe_product_id == price.stripe_product_id
    ).first()
    if not product:
        logger.warning(f"[annual_mgr] Sub {sub.id}: StripeProduct not found — skipping")
        return "skipped"

    credits_per_month = product.credits

    wallet = (
        db.query(CreditWallet)
        .filter(CreditWallet.client_id == sub.user_id)
        .with_for_update()
        .first()
    )
    if not wallet:
        logger.warning(f"[annual_mgr] Sub {sub.id}: CreditWallet not found — skipping")
        return "skipped"

    # ------------------------------------------------------------------
    # Step 1: Expire unused credits from the previous monthly window.
    #
    # unused = credits granted last month - credits actually used since then.
    # We only count ATV_VALIDATION debits (real usage), not accounting entries
    # like SUBSCRIPTION_CREDIT_EXPIRED, so the calculation stays clean.
    # ------------------------------------------------------------------
    debits_since_last_credit = (
        db.query(func.sum(CreditLedger.amount))
        .filter(
            CreditLedger.client_id == sub.user_id,
            CreditLedger.entry_type == "DEBIT",
            CreditLedger.credit_type == "subscription",
            CreditLedger.reason == "ATV_VALIDATION",
            CreditLedger.created_at >= last_credit.created_at,
        )
        .scalar() or 0
    )

    unused_from_last_month = max(0, last_credit.amount - int(debits_since_last_credit))

    if unused_from_last_month > 0:
        wallet.available_credits = max(0, wallet.available_credits - unused_from_last_month)
        wallet.total_credits = max(0, wallet.total_credits - unused_from_last_month)
        db.add(CreditLedger(
            client_id=sub.user_id,
            subscription_id=sub.id,
            entry_type="DEBIT",
            credit_type="subscription",
            amount=unused_from_last_month,
            reason="SUBSCRIPTION_CREDIT_EXPIRED",
            balance_after=wallet.available_credits,
        ))
        db.flush()
        logger.info(
            f"[annual_mgr] Sub {sub.id}: expired {unused_from_last_month} unused credits "
            f"from previous monthly window"
        )

    # ------------------------------------------------------------------
    # Step 2: Reset cycle counters and grant fresh monthly credits.
    #
    # expires_at = now + 30 days so unused credits expire before next drop.
    # ------------------------------------------------------------------
    wallet.subscription_credits = credits_per_month
    wallet.subscription_credits_used_in_cycle = 0
    db.flush()

    monthly_expiry = now + timedelta(days=MONTHLY_WINDOW_DAYS)
    success = add_credits(
        client_id=str(sub.user_id),
        amount=credits_per_month,
        reason="SUBSCRIPTION_MONTHLY_DROP",
        subscription_id=str(sub.id),
        expires_at=monthly_expiry,
        db_session=db,
    )

    if not success:
        raise RuntimeError(
            f"add_credits failed for annual monthly drop — sub={sub.id}"
        )

    db.commit()

    drop_number = existing_drops + 1  # 1-based (out of 11)
    logger.info(
        f"[annual_mgr] Sub {sub.id} user={sub.user_id}: "
        f"monthly drop {drop_number}/{MAX_MONTHLY_DROPS} — "
        f"granted {credits_per_month} credits (expires {monthly_expiry.date()})"
    )
    return "processed"


# ---------------------------------------------------------------------------
# Admin route — manual trigger for testing / ops
# ---------------------------------------------------------------------------

@annual_mgr_bp.route("/admin/annual-credits/run", methods=["POST"])
def trigger_annual_credit_run():
    """
    Manually trigger the annual subscription monthly credit distribution.
    Useful for testing with Stripe Test Clocks or catching up after downtime.

    Returns a JSON summary of what was processed/skipped/errored.
    """
    try:
        summary = run_annual_credit_distributions()
        return jsonify({"status": "ok", "summary": summary}), 200
    except Exception as e:
        logger.exception(f"[annual_mgr] Manual trigger failed: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500


@annual_mgr_bp.route("/admin/annual-credits/status", methods=["GET"])
def annual_credit_status():
    """
    Returns the current monthly drop status for all active annual subscriptions.
    Useful for debugging — shows which users are due for a drop.
    """
    db = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        annual_subs = (
            db.query(Subscription)
            .join(StripePrice, Subscription.price_id == StripePrice.id)
            .filter(
                Subscription.status == "active",
                StripePrice.billing_interval == "year",
            )
            .all()
        )

        rows = []
        for sub in annual_subs:
            last_credit = (
                db.query(CreditLedger)
                .filter(
                    CreditLedger.subscription_id == sub.id,
                    CreditLedger.entry_type == "CREDIT",
                    CreditLedger.reason.in_(["SUBSCRIPTION_START", "SUBSCRIPTION_MONTHLY_DROP"]),
                )
                .order_by(CreditLedger.created_at.desc())
                .first()
            )

            drops_done = (
                db.query(func.count(CreditLedger.id))
                .filter(
                    CreditLedger.subscription_id == sub.id,
                    CreditLedger.reason == "SUBSCRIPTION_MONTHLY_DROP",
                    CreditLedger.created_at >= sub.current_period_start,
                )
                .scalar() or 0
            )

            next_drop = None
            overdue = False
            if last_credit:
                next_drop = (
                    last_credit.created_at.replace(tzinfo=timezone.utc)
                    + timedelta(days=MONTHLY_WINDOW_DAYS)
                )
                overdue = now >= next_drop and drops_done < MAX_MONTHLY_DROPS

            rows.append({
                "subscription_id": str(sub.id),
                "stripe_subscription_id": sub.stripe_subscription_id,
                "user_id": str(sub.user_id),
                "period_start": sub.current_period_start.isoformat() if sub.current_period_start else None,
                "period_end": sub.current_period_end.isoformat() if sub.current_period_end else None,
                "drops_done": drops_done,
                "drops_remaining": MAX_MONTHLY_DROPS - drops_done,
                "last_credit_at": last_credit.created_at.isoformat() if last_credit else None,
                "next_drop_due": next_drop.isoformat() if next_drop else None,
                "overdue": overdue,
            })

        return jsonify({"annual_subscriptions": rows, "total": len(rows)}), 200

    except Exception as e:
        logger.exception(f"[annual_mgr] Status check failed: {e}")
        return jsonify({"status": "error", "message": str(e)}), 500
    finally:
        db.close()
