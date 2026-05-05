"""
modules/payments/stripe_sync.py

Syncs Stripe Products and Prices into the local database.

Usage:
  - Called from the admin route: POST /api/payments/sync-products
  - Or via CLI: python -m modules.payments.stripe_sync

How it works:
  1. Lists all active Stripe Products.
  2. For each product, lists all Prices, including inactive/archived Prices.
  3. Upserts into stripe_products and stripe_prices tables.
  4. Deactivates any locally active records that no longer exist in Stripe.

Stripe Product metadata convention (set in Stripe Dashboard):
  plan_type: one_off | subscription
  credits:   <int>   (credits granted per billing period)

Stripe Price metadata convention (optional, informational):
  description: <str>
"""

import logging
import stripe
import os
from datetime import datetime, timezone

from dotenv import load_dotenv

from database.engine import SessionLocal
from database.models import StripeProduct, StripePrice, StripePriceHistory

logger = logging.getLogger(__name__)

load_dotenv(override=True)
stripe.api_key = os.getenv("STRIPE_SECRET_KEY")


def sync_stripe_products() -> dict:
    """
    Fetch all active products and their prices from Stripe and upsert
    them into stripe_products and stripe_prices.

    Returns:
        dict with keys:
          products_synced   – count of products upserted
          prices_synced     – count of prices upserted
          products_deactivated – count of products marked inactive
          errors            – list of error strings
    """
    stats = {
        "products_synced": 0,
        "prices_synced": 0,
        "products_deactivated": 0,
        "price_history_recorded": 0,
        "errors": [],
    }

    # ── 1. Fetch all products from Stripe ────────────────────────────────────
    try:
        stripe_products = _list_all(stripe.Product.list, active=True)
    except stripe.StripeError as e:
        msg = f"Failed to list Stripe products: {e}"
        logger.error(f"[stripe_sync] {msg}")
        stats["errors"].append(msg)
        return stats

    synced_stripe_product_ids = set()

    db = SessionLocal()
    try:
        for sp in stripe_products:
            try:
                _upsert_product(db, sp, stats)
                synced_stripe_product_ids.add(sp["id"])
            except Exception as e:
                msg = f"Error syncing product {sp.get('id')}: {e}"
                logger.warning(f"[stripe_sync] {msg}")
                stats["errors"].append(msg)

        # ── 2. Deactivate products no longer active in Stripe ─────────────────
        active_local = db.query(StripeProduct).filter(StripeProduct.is_active == True).all()
        for local_product in active_local:
            if local_product.stripe_product_id not in synced_stripe_product_ids:
                local_product.is_active = False
                local_product.updated_at = datetime.now(timezone.utc)
                _deactivate_product_prices(db, local_product, stats)
                stats["products_deactivated"] += 1
                logger.info(f"[stripe_sync] Deactivated product {local_product.stripe_product_id}")

        db.commit()
        logger.info(
            f"[stripe_sync] Sync complete: {stats['products_synced']} products, "
            f"{stats['prices_synced']} prices, {stats['products_deactivated']} deactivated"
        )

    except Exception as e:
        db.rollback()
        msg = f"DB commit error during sync: {e}"
        logger.exception(f"[stripe_sync] {msg}")
        stats["errors"].append(msg)
    return stats


def sync_single_product_and_prices(stripe_product_id: str) -> bool:
    """
    Fetch a single product and its prices from Stripe and upsert it.
    Useful for webhooks encountering unknown products.
    """
    try:
        sp = stripe.Product.retrieve(stripe_product_id)
        if not sp:
            return False
        
        db = SessionLocal()
        try:
            stats = {"products_synced": 0, "prices_synced": 0, "price_history_recorded": 0, "errors": []}
            _upsert_product(db, sp, stats)
            db.commit()
            return True
        except Exception as e:
            db.rollback()
            logger.error(f"[stripe_sync] Failed to sync single product {stripe_product_id}: {e}")
            return False
        finally:
            db.close()
    except stripe.StripeError as e:
        logger.error(f"[stripe_sync] Stripe error retrieving product {stripe_product_id}: {e}")
        return False


def _upsert_product(db, sp: dict, stats: dict) -> None:
    """Upsert one Stripe product into the DB."""
    meta = sp.get("metadata") or {}
    try:
        credits = int(meta.get("credits", 0))
    except (ValueError, TypeError):
        credits = 0

    local = db.query(StripeProduct).filter(
        StripeProduct.stripe_product_id == sp["id"]
    ).first()

    now = datetime.now(timezone.utc)

    if local:
        local.name = sp.get("name", local.name)
        local.description = sp.get("description")
        # plan_type is legacy, we will rely on price's billing_interval
        local.plan_type = "subscription" if meta.get("plan_type") == "subscription" else "one_off"
        local.credits = credits
        local.is_active = sp.get("active", True)
        local.images = sp.get("images")
        local.stripe_metadata = dict(meta)
        local.updated_at = now
    else:
        local = StripeProduct(
            stripe_product_id=sp["id"],
            name=sp.get("name", ""),
            description=sp.get("description"),
            plan_type="subscription" if meta.get("plan_type") == "subscription" else "one_off",
            credits=credits,
            is_active=sp.get("active", True),
            images=sp.get("images"),
            stripe_metadata=dict(meta),
        )
        db.add(local)
        db.flush()  # get local.id

    stats["products_synced"] += 1

    if not local.is_active:
        _deactivate_product_prices(db, local, stats)
        return

    # ── Fetch and upsert prices for this product ──────────────────────────────
    try:
        stripe_prices = _list_all(stripe.Price.list, product=sp["id"])
    except stripe.StripeError as e:
        stats["errors"].append(f"Failed to list prices for {sp['id']}: {e}")
        return

    default_price_id = sp.get("default_price")
    synced_price_ids = set()
    for price in stripe_prices:
        try:
            _upsert_price(db, price, local, stats, default_price_id)
            synced_price_ids.add(price["id"])
        except Exception as e:
            stats["errors"].append(f"Error syncing price {price.get('id')}: {e}")

    _apply_default_price_state(db, local, default_price_id, stats)

    # Deactivate prices no longer active on Stripe
    local_prices = db.query(StripePrice).filter(
        StripePrice.stripe_product_id == sp["id"],
        StripePrice.is_active == True,
    ).all()
    for lp in local_prices:
        if lp.stripe_price_id not in synced_price_ids:
            lp.is_active = False
            lp.updated_at = now
            _record_price_history(db, lp, "deactivated", stats)


def _apply_default_price_state(db, local_product: StripeProduct, default_price_id: str | None, stats: dict) -> None:
    """
    Make the Stripe default price the current applicable price for a product.

    Stripe keeps older prices active unless they are archived. Locally, we treat
    non-default prices as historical so the UI can show them struck through while
    checkout only uses the current default price.
    """
    if not default_price_id:
        return

    now = datetime.now(timezone.utc)
    prices = db.query(StripePrice).filter(
        StripePrice.product_id == local_product.id,
    ).all()

    for price in prices:
        should_be_current = price.stripe_price_id == default_price_id
        changed = False

        if price.is_default != should_be_current:
            price.is_default = should_be_current
            changed = True

        if should_be_current:
            if not price.is_active:
                price.is_active = True
                changed = True
        elif price.is_active:
            price.is_active = False
            changed = True

        if changed:
            price.updated_at = now
            reason = "updated" if should_be_current else "deactivated"
            _record_price_history(db, price, reason, stats)


def _deactivate_product_prices(db, local_product: StripeProduct, stats: dict) -> None:
    """Mark all active prices for an inactive product unavailable."""
    now = datetime.now(timezone.utc)
    local_prices = db.query(StripePrice).filter(
        StripePrice.product_id == local_product.id,
        StripePrice.is_active == True,
    ).all()
    for price in local_prices:
        price.is_active = False
        price.updated_at = now
        _record_price_history(db, price, "deactivated", stats)


def _upsert_price(db, price: dict, local_product: StripeProduct, stats: dict, default_price_id: str | None = None) -> None:
    """Upsert one Stripe price into the DB."""
    recurring = price.get("recurring") or {}
    billing_interval = recurring.get("interval")  # 'month' | 'year' | None
    meta = price.get("metadata") or {}
    now = datetime.now(timezone.utc)

    lp = db.query(StripePrice).filter(
        StripePrice.stripe_price_id == price["id"]
    ).first()

    if lp:
        old_snapshot = {
            "currency": lp.currency,
            "unit_amount": lp.unit_amount,
            "billing_interval": lp.billing_interval,
            "billing_interval_count": lp.billing_interval_count,
            "billing_scheme": lp.billing_scheme,
            "is_active": lp.is_active,
            "is_default": lp.is_default,
        }
        lp.currency = price.get("currency", lp.currency)
        lp.unit_amount = price.get("unit_amount", lp.unit_amount) or 0
        lp.billing_interval = billing_interval
        lp.billing_interval_count = recurring.get("interval_count")
        lp.billing_scheme = price.get("billing_scheme")
        lp.is_active = price.get("active", True)
        lp.is_default = (price["id"] == default_price_id)
        lp.stripe_metadata = dict(meta)
        lp.updated_at = now
        new_snapshot = {
            "currency": lp.currency,
            "unit_amount": lp.unit_amount,
            "billing_interval": lp.billing_interval,
            "billing_interval_count": lp.billing_interval_count,
            "billing_scheme": lp.billing_scheme,
            "is_active": lp.is_active,
            "is_default": lp.is_default,
        }
        if old_snapshot != new_snapshot:
            reason = "deactivated" if old_snapshot["is_active"] and not lp.is_active else "updated"
            _record_price_history(db, lp, reason, stats)
    else:
        lp = StripePrice(
            stripe_price_id=price["id"],
            product_id=local_product.id,
            stripe_product_id=local_product.stripe_product_id,
            currency=price.get("currency", "aud"),
            unit_amount=price.get("unit_amount") or 0,
            billing_interval=billing_interval,
            billing_interval_count=recurring.get("interval_count"),
            billing_scheme=price.get("billing_scheme"),
            is_active=price.get("active", True),
            is_default=(price["id"] == default_price_id),
            stripe_metadata=dict(meta),
        )
        db.add(lp)
        _record_price_history(db, lp, "created", stats)

    stats["prices_synced"] += 1


def _record_price_history(db, price: StripePrice, change_reason: str, stats: dict | None = None) -> None:
    """Append a tracked snapshot of a Stripe price."""
    now = datetime.now(timezone.utc)
    previous_open_rows = (
        db.query(StripePriceHistory)
        .filter(
            StripePriceHistory.stripe_price_id == price.stripe_price_id,
            StripePriceHistory.valid_to.is_(None),
        )
        .order_by(StripePriceHistory.valid_from.desc())
        .all()
    )
    for previous_open in previous_open_rows:
        previous_open.valid_to = now

    db.add(StripePriceHistory(
        stripe_price_id=price.stripe_price_id,
        product_id=price.product_id,
        stripe_product_id=price.stripe_product_id,
        currency=price.currency,
        unit_amount=price.unit_amount,
        billing_interval=price.billing_interval,
        billing_interval_count=price.billing_interval_count,
        billing_scheme=price.billing_scheme,
        is_active=bool(price.is_active),
        is_default=bool(price.is_default),
        valid_from=now,
        change_reason=change_reason,
    ))
    if stats is not None:
        stats["price_history_recorded"] = stats.get("price_history_recorded", 0) + 1


def _list_all(list_fn, **kwargs) -> list:
    """Auto-paginate through a Stripe list endpoint and return all items."""
    results = []
    params = {**kwargs, "limit": 100}
    while True:
        page = list_fn(**params)
        results.extend(page.data)
        if not page.has_more:
            break
        params["starting_after"] = page.data[-1]["id"]
    return results


def get_active_plan_by_price_id(stripe_price_id: str) -> dict | None:
    """
    Look up a plan from the local DB by Stripe Price ID.

    Returns a dict compatible with the old CREDIT_PACKAGES format:
        {
            "name":         str,
            "credits":      int,
            "price_cents":  int,
            "currency":     str,
            "plan_type":    "one_off" | "subscription",
            "interval":     "month" | "year" | None,
            "stripe_price_id": str,
            "stripe_product_id": str,
        }
    or None if not found.
    """
    db = SessionLocal()
    try:
        price = db.query(StripePrice).filter(
            StripePrice.stripe_price_id == stripe_price_id,
            StripePrice.is_active == True,
        ).first()
        if not price:
            return None
        product = price.product
        if not product or not product.is_active:
            return None
        return _to_plan_dict(product, price)
    finally:
        db.close()


def get_active_plan_by_product_id(stripe_product_id: str) -> dict | None:
    """
    Look up a plan from the local DB by Stripe Product ID (returns the default/first active price).
    """
    db = SessionLocal()
    try:
        product = db.query(StripeProduct).filter(
            StripeProduct.stripe_product_id == stripe_product_id,
            StripeProduct.is_active == True,
        ).first()
        if not product:
            return None
        price = (
            db.query(StripePrice)
            .filter(StripePrice.product_id == product.id, StripePrice.is_active == True)
            .order_by(StripePrice.is_default.desc())
            .first()
        )
        if not price:
            return None
        return _to_plan_dict(product, price)
    finally:
        db.close()


def get_all_active_plans() -> list:
    """
    Return all active products with their default price as a list of plan dicts.
    Grouped as: one_off plans first, then subscription plans.
    """
    return get_all_plans(include_inactive=False)


def get_all_plans(include_inactive: bool = False) -> list:
    """
    Return Stripe-backed plans from the local DB.

    When include_inactive=True, inactive prices for active products are included
    so the frontend can render them as unavailable historical prices.
    """
    db = SessionLocal()
    try:
        products = db.query(StripeProduct).filter(StripeProduct.is_active == True).all()
        plans = []
        for product in products:
            query = db.query(StripePrice).filter(StripePrice.product_id == product.id)
            if not include_inactive:
                query = query.filter(StripePrice.is_active == True)

            prices = (
                query
                .order_by(StripePrice.is_active.desc(), StripePrice.is_default.desc(), StripePrice.unit_amount.asc())
                .all()
            )
            for price in prices:
                plan = _to_plan_dict(product, price)
                if price.is_active and price.is_default:
                    previous_price = _get_previous_default_price_history(db, product, price)
                    if previous_price:
                        plan["previous_price_cents"] = previous_price.unit_amount
                        plan["previous_price_currency"] = previous_price.currency
                plans.append(plan)
        # Sort: one_off first, then subscriptions; within each group ascending by price
        plans.sort(key=lambda p: (
            0 if p["plan_type"] == "one_off" else 1,
            0 if p["is_active"] else 1,
            p["price_cents"],
        ))
        return plans
    finally:
        db.close()


def _get_previous_default_price_history(db, product: StripeProduct, current_price: StripePrice):
    """
    Return the prior default price snapshot for the same product/interval.
    This is the value the UI should show as the struck-through old price.
    """
    query = db.query(StripePriceHistory).filter(
        StripePriceHistory.product_id == product.id,
        StripePriceHistory.stripe_price_id != current_price.stripe_price_id,
        StripePriceHistory.is_default == True,
    )
    if current_price.billing_interval is None:
        query = query.filter(StripePriceHistory.billing_interval.is_(None))
    else:
        query = query.filter(StripePriceHistory.billing_interval == current_price.billing_interval)

    return (
        query
        .order_by(
            StripePriceHistory.valid_to.desc().nullslast(),
            StripePriceHistory.valid_from.desc(),
            StripePriceHistory.created_at.desc(),
        )
        .first()
    )


def _to_plan_dict(product: StripeProduct, price: StripePrice) -> dict:
    plan_type = "subscription" if price.billing_interval else "one_off"
    return {
        "name": product.name,
        "credits": product.credits,
        "price_cents": price.unit_amount,
        "currency": price.currency,
        "plan_type": plan_type,
        "interval": price.billing_interval,
        "billing_interval_count": price.billing_interval_count,
        "stripe_price_id": price.stripe_price_id,
        "stripe_product_id": product.stripe_product_id,
        "description": product.description,
        "images": product.images or [],
        "is_active": bool(price.is_active),
        "is_default": bool(price.is_default),
        "price_created_at": price.created_at.isoformat() if price.created_at else None,
        "price_updated_at": price.updated_at.isoformat() if price.updated_at else None,
    }
