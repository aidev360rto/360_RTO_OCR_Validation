import logging
import json
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Dict, Iterable, Optional, Tuple

from database.engine import SessionLocal
from database.models import PaymentEvent, PaymentLog, PaymentTransaction, User
from modules.admin.audit_service import log_audit
from modules.credit_system import add_credits
from modules.payments.woocommerce_service import get_woocommerce_order, sync_woocommerce_order_for_payment
from utils.email_service import EmailService, app as email_app

logger = logging.getLogger(__name__)

VALID_PURCHASE_TYPES = {"manual_credits", "bulk_credits"}
BASE_CREDIT_PRICE = Decimal("172.90")
INVOICE_PRICING_TIERS = (
    {"min": 100, "price_per_credit": Decimal("70.889"), "label": "Tier 5"},
    {"min": 50, "price_per_credit": Decimal("88.178"), "label": "Tier 4"},
    {"min": 20, "price_per_credit": Decimal("105.445"), "label": "Tier 3"},
    {"min": 10, "price_per_credit": Decimal("122.29"), "label": "Tier 2"},
    {"min": 5, "price_per_credit": Decimal("139.58"), "label": "Tier 1"},
    {"min": 1, "price_per_credit": BASE_CREDIT_PRICE, "label": "Standard"},
)
INVOICE_PRICING_CONFIG_FILE = os.path.join("database", "invoice_pricing_config.json")


def invoice_price_per_credit() -> Decimal:
    raw = os.getenv("INVOICE_CREDIT_PRICE_USD", os.getenv("INVOICE_CREDIT_PRICE", str(BASE_CREDIT_PRICE)))
    try:
        price = Decimal(str(raw)).quantize(Decimal("0.01"))
    except (InvalidOperation, TypeError):
        price = BASE_CREDIT_PRICE
    return price if price > 0 else BASE_CREDIT_PRICE


def invoice_currency() -> str:
    return str(get_invoice_pricing_config().get("currency") or os.getenv("INVOICE_CREDIT_CURRENCY", "AUD")).upper()


def get_invoice_pricing_config() -> Dict[str, Any]:
    default = {
        "currency": os.getenv("INVOICE_CREDIT_CURRENCY", "AUD").strip().upper() or "AUD",
        "base_price_per_credit": float(BASE_CREDIT_PRICE),
        "tiers": invoice_pricing_tiers(default_only=True),
        "invoice_order_status": os.getenv("WOOCOMMERCE_INVOICE_ORDER_STATUS", "pending"),
        "reference_submitted_status": os.getenv("WOOCOMMERCE_INVOICE_REFERENCE_STATUS", "on-hold"),
    }
    try:
        if os.path.exists(INVOICE_PRICING_CONFIG_FILE):
            with open(INVOICE_PRICING_CONFIG_FILE, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                default.update({k: v for k, v in stored.items() if v is not None})
    except Exception as e:
        logger.warning("[invoice] Could not read pricing config: %s", e)
    return default


def update_invoice_pricing_config(data: Dict[str, Any]) -> Dict[str, Any]:
    currency = (data.get("currency") or "AUD").strip().upper()
    if len(currency) != 3:
        raise ValueError("currency must be a 3-letter code")

    raw_tiers = data.get("tiers") or []
    tiers = []
    for item in raw_tiers:
        min_credits = int(item.get("min_credits") or item.get("min") or 0)
        price = Decimal(str(item.get("calculation_price_per_credit") or item.get("price_per_credit") or "0"))
        if min_credits <= 0 or price <= 0:
            raise ValueError("Each tier needs min_credits and positive price_per_credit")
        tiers.append({
            "min_credits": min_credits,
            "price_per_credit": float(price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "calculation_price_per_credit": float(price),
            "label": (item.get("label") or f"{min_credits}+ credits").strip(),
        })
    if not tiers:
        raise ValueError("At least one pricing tier is required")
    if not any(t["min_credits"] == 1 for t in tiers):
        raise ValueError("Pricing tiers must include a min_credits=1 base tier")

    config = {
        "currency": currency,
        "base_price_per_credit": float(Decimal(str(data.get("base_price_per_credit") or BASE_CREDIT_PRICE))),
        "tiers": sorted(tiers, key=lambda row: row["min_credits"]),
        "invoice_order_status": (data.get("invoice_order_status") or "pending").strip().lower(),
        "reference_submitted_status": (data.get("reference_submitted_status") or "on-hold").strip().lower(),
    }
    os.makedirs(os.path.dirname(INVOICE_PRICING_CONFIG_FILE), exist_ok=True)
    with open(INVOICE_PRICING_CONFIG_FILE, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
    return get_invoice_pricing_config()


def invoice_pricing_tiers(default_only: bool = False) -> list[Dict[str, Any]]:
    if not default_only:
        stored = get_invoice_pricing_config().get("tiers")
        if stored:
            base = _configured_base_price()
            return [
                {
                    "min_credits": int(tier["min_credits"]),
                    "price_per_credit": float(Decimal(str(tier.get("price_per_credit"))).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
                    "calculation_price_per_credit": float(Decimal(str(tier.get("calculation_price_per_credit", tier.get("price_per_credit"))))),
                    "label": tier.get("label") or f"{tier['min_credits']}+ credits",
                    "discount_percent": float(_discount_percent(Decimal(str(tier.get("price_per_credit"))), base)),
                }
                for tier in sorted(stored, key=lambda item: int(item["min_credits"]))
            ]
    return [
        {
            "min_credits": tier["min"],
            "price_per_credit": float(tier["price_per_credit"].quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)),
            "calculation_price_per_credit": float(tier["price_per_credit"]),
            "label": tier["label"],
            "discount_percent": float(_discount_percent(tier["price_per_credit"])),
        }
        for tier in sorted(INVOICE_PRICING_TIERS, key=lambda item: item["min"])
    ]


def calculate_invoice_pricing(credits: int) -> Dict[str, Any]:
    quantity = max(1, int(credits or 1))
    tiers = sorted(get_invoice_pricing_config().get("tiers") or invoice_pricing_tiers(default_only=True), key=lambda item: int(item["min_credits"]), reverse=True)
    tier = next(t for t in tiers if quantity >= int(t["min_credits"]))
    calculation_price = Decimal(str(tier.get("calculation_price_per_credit", tier.get("price_per_credit"))))
    price_per_credit = Decimal(str(tier["price_per_credit"])).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    total_amount = (calculation_price * Decimal(quantity)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    base_price = _configured_base_price()
    return {
        "credits": quantity,
        "price_per_credit": price_per_credit,
        "amount_total": total_amount,
        "discount_percent": _discount_percent(price_per_credit, base_price),
        "tier_label": tier["label"],
        "base_price_per_credit": base_price,
    }


def _configured_base_price() -> Decimal:
    try:
        return Decimal(str(get_invoice_pricing_config().get("base_price_per_credit") or BASE_CREDIT_PRICE))
    except Exception:
        return BASE_CREDIT_PRICE


def _discount_percent(price_per_credit: Decimal, base_price: Decimal = BASE_CREDIT_PRICE) -> Decimal:
    if base_price <= 0:
        return Decimal("0.0")
    return (((base_price - price_per_credit) / base_price) * Decimal("100")).quantize(Decimal("0.1"))


def create_invoice_payment_request(
    user: Dict[str, Any],
    data: Dict[str, Any],
    ip_address: Optional[str],
    user_agent: Optional[str],
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    purchase_type = (data.get("purchase_type") or "manual_credits").strip().lower()
    if purchase_type not in VALID_PURCHASE_TYPES:
        return None, "purchase_type must be manual_credits or bulk_credits", 400

    try:
        credits = int(data.get("credits_requested") or data.get("credits") or 0)
    except (TypeError, ValueError):
        return None, "credits_requested must be a valid number", 400

    if credits <= 0:
        return None, "credits_requested must be greater than 0", 400

    pricing = calculate_invoice_pricing(credits)
    price_per_credit = pricing["price_per_credit"]
    total_amount = pricing["amount_total"]
    amount_cents = int(total_amount * 100)
    config = get_invoice_pricing_config()
    currency = (config.get("currency") or "USD").strip().lower() or "usd"
    package_id = f"invoice:{purchase_type}:{uuid.uuid4().hex[:12]}"
    woo_status = (config.get("invoice_order_status") or "pending").strip().lower() or "pending"

    session = SessionLocal()
    try:
        db_user = session.query(User).filter(User.id == uuid.UUID(str(user["id"]))).first()
        if not db_user:
            return None, "User not found", 404
        user_email = db_user.email

        payment = PaymentTransaction(
            user_id=db_user.id,
            package_id=package_id,
            stripe_price_id=None,
            credits=credits,
            amount_total=amount_cents,
            currency=currency,
            status="pending",
            stripe_payment_method_type="bank_transfer_invoice",
            invoice_product_name=f"{credits} Validation Credits",
            invoice_product_description=f"{purchase_type.replace('_', ' ').title()} invoice request",
            ip_address=ip_address,
        )
        session.add(payment)
        session.commit()
        session.refresh(payment)
        payment_id = str(payment.id)
    except Exception as e:
        session.rollback()
        logger.exception("[invoice] Failed to create local payment transaction: %s", e)
        return None, "Failed to create invoice payment request", 500
    finally:
        session.close()

    order_id = sync_woocommerce_order_for_payment(payment_id, target_status=woo_status)
    if not order_id:
        return None, "Failed to create WooCommerce invoice order. Please try again.", 502

    payload = {
        "payment_id": payment_id,
        "woocommerce_order_id": order_id,
        "email": user_email,
        "purchase_type": purchase_type,
        "credits_requested": credits,
        "price_per_credit": float(price_per_credit),
        "amount_total": float(total_amount),
        "base_price_per_credit": float(pricing["base_price_per_credit"]),
        "discount_percent": float(pricing["discount_percent"]),
        "tier_label": pricing["tier_label"],
        "currency": currency.upper(),
        "status": "pending",
    }

    _send_invoice_created_email(user_email if "user_email" in locals() else user.get("email"), payload)

    log_audit(
        user_id=str(user["id"]),
        action_type="PAYMENT_INITIATED",
        description=f"Invoice payment request created for {credits} credits via WooCommerce order {order_id}",
        ip_address=ip_address,
        user_agent=user_agent,
        metadata=payload,
    )

    return payload, None, 201


def list_user_invoice_payment_requests(user_id: str, limit: int = 50) -> list[Dict[str, Any]]:
    session = SessionLocal()
    try:
        rows = (
            session.query(PaymentTransaction)
            .filter(
                PaymentTransaction.user_id == uuid.UUID(str(user_id)),
                PaymentTransaction.package_id.like("invoice:%"),
            )
            .order_by(PaymentTransaction.created_at.desc())
            .limit(max(1, min(int(limit or 50), 100)))
            .all()
        )
        refresh_invoice_orders_from_woocommerce([payment.id for payment in rows])
        rows = (
            session.query(PaymentTransaction)
            .filter(
                PaymentTransaction.user_id == uuid.UUID(str(user_id)),
                PaymentTransaction.package_id.like("invoice:%"),
            )
            .order_by(PaymentTransaction.created_at.desc())
            .limit(max(1, min(int(limit or 50), 100)))
            .all()
        )
        return [_payment_to_invoice_dict(payment) for payment in rows]
    except Exception as e:
        logger.exception("[invoice] Could not list invoice requests for user %s: %s", user_id, e)
        return []
    finally:
        session.close()


def submit_invoice_payment_reference(
    user_id: str,
    payment_id: str,
    data: Dict[str, Any],
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    reference = (data.get("payment_reference") or data.get("transaction_id") or "").strip()
    if not reference:
        return None, "payment_reference is required", 400

    payment_date = _parse_optional_datetime(data.get("payment_date"))
    notes = (data.get("notes") or "").strip() or None
    receipt_url = (data.get("receipt_url") or "").strip() or None

    session = SessionLocal()
    try:
        payment = session.query(PaymentTransaction).filter(
            PaymentTransaction.id == uuid.UUID(str(payment_id)),
            PaymentTransaction.user_id == uuid.UUID(str(user_id)),
            PaymentTransaction.package_id.like("invoice:%"),
        ).first()
        if not payment:
            return None, "Invoice payment request not found", 404
        if payment.status == "completed":
            return _payment_to_invoice_dict(payment), None, 200

        payment.invoice_payment_reference = reference[:255]
        payment.invoice_payment_date = payment_date
        payment.invoice_payment_notes = notes
        payment.invoice_receipt_url = receipt_url
        payment.invoice_reference_submitted_at = datetime.now(timezone.utc)
        payment.status = "processing"
        payment.updated_at = datetime.now(timezone.utc)
        session.commit()
        payload = _payment_to_invoice_dict(payment)
    except ValueError:
        session.rollback()
        return None, "Invalid invoice request id", 400
    except Exception as e:
        session.rollback()
        logger.exception("[invoice] Failed to submit invoice reference: %s", e)
        return None, "Failed to submit payment reference", 500
    finally:
        session.close()

    try:
        sync_woocommerce_order_for_payment(
            payment_id,
            target_status=(get_invoice_pricing_config().get("reference_submitted_status") or "on-hold"),
        )
    except Exception as e:
        logger.warning("[invoice] Could not update WooCommerce order with payment reference: %s", e)

    log_audit(
        user_id=str(user_id),
        action_type="MANUAL_PAYMENT_TRANSACTION_SUBMITTED",
        description=f"Invoice payment reference submitted for WooCommerce order {payload.get('woocommerce_order_id')}",
        ip_address=ip_address,
        user_agent=user_agent,
        metadata={
            "payment_id": payment_id,
            "woocommerce_order_id": payload.get("woocommerce_order_id"),
            "payment_reference": reference,
        },
    )

    return payload, None, 200


def refresh_invoice_orders_from_woocommerce(payment_ids: Iterable[Any]) -> None:
    """
    Pull latest Woo status for local invoice transactions.

    This is a fallback for cases where WooCommerce sends its own email but its
    webhook is not delivered to this Flask app. Completed orders are passed
    through the same allocation path as webhooks, preserving idempotency.
    """
    ids = [uuid.UUID(str(pid)) for pid in payment_ids if pid]
    if not ids:
        return

    session = SessionLocal()
    try:
        payments = (
            session.query(PaymentTransaction)
            .filter(
                PaymentTransaction.id.in_(ids),
                PaymentTransaction.package_id.like("invoice:%"),
                PaymentTransaction.woocommerce_order_id.isnot(None),
            )
            .all()
        )
    finally:
        session.close()

    for payment in payments:
        if payment.status == "completed" and payment.woocommerce_order_status == "completed":
            continue
        order = get_woocommerce_order(payment.woocommerce_order_id)
        if not order:
            continue
        process_woocommerce_order_completed(
            order,
            event_id=f"woocommerce_order_pull_{order.get('id')}_{order.get('status')}",
        )


def complete_invoice_order_from_admin(
    payment_id: str,
    admin_id: Optional[str],
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Tuple[Optional[Dict[str, Any]], Optional[str], int]:
    """Admin verification action: mark Woo order completed and allocate credits."""
    session = SessionLocal()
    try:
        payment = session.query(PaymentTransaction).filter(
            PaymentTransaction.id == uuid.UUID(str(payment_id)),
            PaymentTransaction.package_id.like("invoice:%"),
        ).first()
        if not payment:
            return None, "Invoice order not found", 404
        if payment.status == "completed":
            return _payment_to_invoice_dict(payment), None, 200
        if not payment.woocommerce_order_id:
            return None, "Invoice order is not synced to WooCommerce yet", 400
        order_id = payment.woocommerce_order_id
        if admin_id:
            payment.invoice_payment_verified_by = uuid.UUID(str(admin_id))
            payment.updated_at = datetime.now(timezone.utc)
            session.commit()
    except ValueError:
        return None, "Invalid invoice order id", 400
    finally:
        session.close()

    synced_order_id = sync_woocommerce_order_for_payment(payment_id, target_status="completed")
    if not synced_order_id:
        return None, "Could not complete WooCommerce order", 502

    order = get_woocommerce_order(order_id) or {"id": order_id, "status": "completed"}
    payload, status_code = process_woocommerce_order_completed(
        order,
        event_id=f"admin_completed_wc_order_{order_id}",
        ip_address=ip_address,
        user_agent=user_agent,
    )
    if status_code >= 400:
        return None, payload.get("error") or "Could not allocate credits", status_code

    log_audit(
        user_id=str(admin_id) if admin_id else None,
        action_type="PAYMENT_SUCCESS",
        description=f"Admin completed WooCommerce invoice order {order_id}",
        ip_address=ip_address,
        user_agent=user_agent,
        metadata={"payment_id": payment_id, "woocommerce_order_id": order_id},
    )

    session = SessionLocal()
    try:
        payment = session.query(PaymentTransaction).filter(PaymentTransaction.id == uuid.UUID(str(payment_id))).first()
        return _payment_to_invoice_dict(payment), None, 200
    finally:
        session.close()


def process_woocommerce_order_completed(
    order: Dict[str, Any],
    event_id: str,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
) -> Tuple[Dict[str, Any], int]:
    order_id = order.get("id")
    status = (order.get("status") or "").lower()
    if status != "completed":
        _sync_non_completed_order_status(order)
        return {"success": True, "status": status, "message": "Order status synced; credits wait for WooCommerce completed"}, 200

    session = SessionLocal()
    try:
        payment = _find_payment_for_woo_order(session, order)
        if not payment:
            return {"error": "No matching Validation360 payment transaction found for WooCommerce order"}, 404

        event_key = f"woocommerce_order_completed_{order_id or payment.woocommerce_order_id}"
        existing = session.query(PaymentEvent).filter(PaymentEvent.stripe_event_id == event_key).first()
        if existing:
            payment.woocommerce_order_id = int(order_id) if order_id else payment.woocommerce_order_id
            payment.woocommerce_order_status = status
            if payment.status != "completed":
                payment.status = "completed"
                payment.completed_at = payment.completed_at or datetime.now(timezone.utc)
            payment.updated_at = datetime.now(timezone.utc)
            session.commit()
            return {"success": True, "status": "already_processed", "credits": payment.credits}, 200

        user = session.query(User).filter(User.id == payment.user_id).first()
        if not user:
            return {"error": "Payment user not found"}, 404

        payment.woocommerce_order_id = int(order_id) if order_id else payment.woocommerce_order_id
        payment.woocommerce_order_status = status
        payment.status = "completed"
        payment.completed_at = datetime.now(timezone.utc)
        payment.updated_at = datetime.now(timezone.utc)

        event = PaymentEvent(
            stripe_event_id=event_key,
            stripe_session_id=f"wc_order_{order_id}",
            payment_transaction_id=payment.id,
            user_id=payment.user_id,
            event_type="woocommerce.order.completed",
            raw_event_snapshot=order,
            processed_at=datetime.now(timezone.utc),
        )
        session.add(event)
        session.flush()

        log = PaymentLog(
            user_id=payment.user_id,
            payment_transaction_id=payment.id,
            stripe_session_id=f"wc_order_{order_id}",
            credits_added=payment.credits,
            status="completed",
        )
        session.add(log)
        session.flush()

        if not add_credits(
            client_id=str(payment.user_id),
            amount=payment.credits,
            reason="WOOCOMMERCE_INVOICE_PAYMENT",
            payment_transaction_id=str(payment.id),
            db_session=session,
        ):
            raise RuntimeError("Credit allocation failed")

        session.commit()

        _send_credits_added_email(user.email, {
            "woocommerce_order_id": order_id,
            "credits_added": payment.credits,
            "amount_total": float(Decimal(payment.amount_total or 0) / Decimal(100)),
            "currency": (payment.currency or "AUD").upper(),
        })

        log_audit(
            user_id=str(payment.user_id),
            action_type="PAYMENT_SUCCESS",
            description=f"WooCommerce invoice order {order_id} completed; {payment.credits} credits added",
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={
                "woocommerce_order_id": order_id,
                "payment_id": str(payment.id),
                "credits_added": payment.credits,
            },
        )

        return {"success": True, "status": "completed", "credits": payment.credits}, 200
    except Exception as e:
        session.rollback()
        logger.exception("[invoice] Failed to process WooCommerce completion: %s", e)
        return {"error": "Failed to process WooCommerce order update"}, 500
    finally:
        session.close()


def _find_payment_for_woo_order(session, order: Dict[str, Any]) -> Optional[PaymentTransaction]:
    order_id = order.get("id")
    payment_id = _meta_value(order, "validation360_payment_id")
    if payment_id:
        try:
            payment = session.query(PaymentTransaction).filter(PaymentTransaction.id == uuid.UUID(str(payment_id))).first()
            if payment:
                return payment
        except ValueError:
            pass
    if order_id:
        return session.query(PaymentTransaction).filter(PaymentTransaction.woocommerce_order_id == int(order_id)).first()
    return None


def _payment_to_invoice_dict(payment: PaymentTransaction) -> Dict[str, Any]:
    pricing = calculate_invoice_pricing(payment.credits)
    return {
        "id": str(payment.id),
        "woocommerce_order_id": payment.woocommerce_order_id,
        "woocommerce_order_status": payment.woocommerce_order_status,
        "status": payment.status,
        "purchase_type": _invoice_type_from_package_id(payment.package_id),
        "product_name": payment.invoice_product_name,
        "product_description": payment.invoice_product_description,
        "credits_requested": payment.credits,
        "price_per_credit": float(Decimal(payment.amount_total or 0) / Decimal(100) / Decimal(max(payment.credits or 1, 1))),
        "base_price_per_credit": float(pricing["base_price_per_credit"]),
        "discount_percent": float(pricing["discount_percent"]),
        "tier_label": pricing["tier_label"],
        "amount_total": float(Decimal(payment.amount_total or 0) / Decimal(100)),
        "currency": (payment.currency or "AUD").upper(),
        "payment_reference": payment.invoice_payment_reference,
        "payment_date": payment.invoice_payment_date.isoformat() if payment.invoice_payment_date else None,
        "receipt_url": payment.invoice_receipt_url,
        "payment_verified_by": str(payment.invoice_payment_verified_by) if payment.invoice_payment_verified_by else None,
        "reference_submitted_at": payment.invoice_reference_submitted_at.isoformat() if payment.invoice_reference_submitted_at else None,
        "created_at": payment.created_at.isoformat() if payment.created_at else None,
        "completed_at": payment.completed_at.isoformat() if payment.completed_at else None,
    }


def _invoice_type_from_package_id(package_id: Optional[str]) -> str:
    if not package_id or not package_id.startswith("invoice:"):
        return "invoice"
    parts = package_id.split(":")
    return parts[1] if len(parts) > 1 else "invoice"


def _parse_optional_datetime(value: Any) -> Optional[datetime]:
    if not value:
        return None
    text = str(value).strip()
    try:
        if len(text) == 10:
            return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def _sync_non_completed_order_status(order: Dict[str, Any]) -> None:
    order_id = order.get("id")
    if not order_id:
        return
    session = SessionLocal()
    try:
        payment = _find_payment_for_woo_order(session, order)
        if payment:
            status = (order.get("status") or "").lower()
            payment.woocommerce_order_status = status
            if status in ("cancelled", "failed", "refunded"):
                payment.status = "cancelled" if status == "cancelled" else "failed"
            elif status == "processing":
                payment.status = "processing"
            else:
                payment.status = "pending"
            payment.updated_at = datetime.now(timezone.utc)
            session.commit()
    except Exception:
        session.rollback()
    finally:
        session.close()


def _meta_value(order: Dict[str, Any], key: str) -> Optional[str]:
    for item in order.get("meta_data") or []:
        if item.get("key") == key:
            value = item.get("value")
            return str(value) if value is not None else None
    return None


def _send_invoice_created_email(email: Optional[str], payload: Dict[str, Any]) -> None:
    if not email:
        return
    subject = "Validation360 invoice request generated"
    discount_percent = Decimal(str(payload.get("discount_percent") or 0))
    discount_display = f"{discount_percent:.1f}% off" if discount_percent > 0 else "No discount"
    body = (
        f"Your invoice request has been created.\n\n"
        f"WooCommerce Order: {payload['woocommerce_order_id']}\n"
        f"Credits: {payload['credits_requested']}\n"
        f"Discount: {discount_display}\n"
        f"Amount: {payload['amount_total']:.2f} {payload['currency']}\n\n"
        "Please complete payment via bank transfer. Credits will be added once payment is confirmed.\n\n"
        "Bank Transfer BSB: 084004\n"
        "Account No.: 504311056\n"
        "Account Name: 360RTO Solutions Pty Ltd"
    )
    html = f"""
        <p>Your invoice request has been created.</p>
        <ul>
            <li><strong>Order:</strong> {payload['woocommerce_order_id']}</li>
            <li><strong>Credits:</strong> {payload['credits_requested']}</li>
            <li><strong>Discount:</strong> {discount_display}</li>
            <li><strong>Amount:</strong> {payload['amount_total']:.2f} {payload['currency']}</li>
        </ul>
        <p>Please complete payment via bank transfer. Credits will be added once payment is confirmed.</p>
        <p><strong>Bank Transfer Details:</strong></p>
        <p>BSB: 084004<br>
           Account No.: 504311056<br>
           Account Name: 360RTO Solutions Pty Ltd</p>
    """
    try:
        sender = os.getenv('MAIL_INVOICE_DEFAULT_SENDER') or email_app.config.get('MAIL_DEFAULT_SENDER')
        EmailService.send_html_email(email_app, subject, [email], body, html, sender=sender)
    except Exception as e:
        logger.warning("[invoice] Could not send invoice-created email to %s: %s", email, e)


def _send_credits_added_email(email: Optional[str], payload: Dict[str, Any]) -> None:
    if not email:
        return
    subject = "Validation360 credits added successfully"
    body = (
        f"Your payment has been confirmed.\n\n"
        f"WooCommerce Order: {payload['woocommerce_order_id']}\n"
        f"Credits added: {payload['credits_added']}\n\n"
        "Your credits are now available in your Validation360 wallet."
    )
    html = f"""
        <p>Your payment has been confirmed.</p>
        <ul>
            <li><strong>Order:</strong> {payload['woocommerce_order_id']}</li>
            <li><strong>Credits added:</strong> {payload['credits_added']}</li>
        </ul>
        <p>Your credits are now available in your Validation360 wallet.</p>
    """
    try:
        sender = os.getenv('MAIL_INVOICE_DEFAULT_SENDER') or email_app.config.get('MAIL_DEFAULT_SENDER')
        EmailService.send_html_email(email_app, subject, [email], body, html, sender=sender)
    except Exception as e:
        logger.warning("[invoice] Could not send credits-added email to %s: %s", email, e)
