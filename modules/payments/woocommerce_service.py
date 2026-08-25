"""
WooCommerce order creation/update for payment attempts.

Environment:
  WOOCOMMERCE_STORE_URL       e.g. https://validation360.au
  WOOCOMMERCE_CONSUMER_KEY    WooCommerce REST API consumer key
  WOOCOMMERCE_CONSUMER_SECRET WooCommerce REST API consumer secret
  WOOCOMMERCE_PRODUCT_ID      Optional product id to use for all credit purchases
"""

import base64
import json
import logging
import os
import uuid
from datetime import datetime, timezone
from decimal import Decimal, ROUND_HALF_UP
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urljoin
from urllib.request import Request, urlopen

import stripe

from database.engine import SessionLocal
from database.models import PaymentTransaction, User, WooCommerceOrderSyncLog
from modules.payments.stripe_sync import get_active_plan_by_price_id


logger = logging.getLogger(__name__)
INVOICE_BASE_CREDIT_PRICE = Decimal("172.90")
INVOICE_PRICING_CONFIG_FILE = os.path.join("database", "invoice_pricing_config.json")
DEFAULT_INVOICE_TIERS = (
    {"min_credits": 100, "price_per_credit": Decimal("70.889"), "label": "Tier 5"},
    {"min_credits": 50, "price_per_credit": Decimal("88.178"), "label": "Tier 4"},
    {"min_credits": 20, "price_per_credit": Decimal("105.445"), "label": "Tier 3"},
    {"min_credits": 10, "price_per_credit": Decimal("122.29"), "label": "Tier 2"},
    {"min_credits": 5, "price_per_credit": Decimal("139.58"), "label": "Tier 1"},
    {"min_credits": 1, "price_per_credit": INVOICE_BASE_CREDIT_PRICE, "label": "Standard"},
)


def _debug(message: str) -> None:
    logger.info(message)
    print(message, flush=True)


def sync_woocommerce_order_for_payment(payment_id: str, target_status: str | None = None) -> int | None:
    """
    Create or update a WooCommerce order for a PaymentTransaction.

    Pending Stripe checkout sessions become pending WooCommerce orders. Later
    Stripe events update the same order to completed, failed, cancelled, etc.
    Failures are stored on the transaction and never undo local credit changes.
    """
    if not _is_configured():
        _debug(f"[woocommerce] payment={payment_id} skipped: WooCommerce env vars are not configured")
        _mark_order_status(
            payment_id,
            "not_configured",
            "WooCommerce env vars are missing. Set WOOCOMMERCE_STORE_URL, WOOCOMMERCE_CONSUMER_KEY, and WOOCOMMERCE_CONSUMER_SECRET.",
        )
        return None

    action_status = target_status
    db = SessionLocal()
    try:
        payment = (
            db.query(PaymentTransaction)
            .filter(PaymentTransaction.id == payment_id)
            .with_for_update()
            .first()
        )
        if not payment:
            logger.warning(f"[woocommerce] PaymentTransaction not found: {payment_id}")
            print(f"[woocommerce] payment={payment_id} not found in payment_transactions", flush=True)
            return None

        action_status = action_status or _woocommerce_status_for_payment(payment.status)
        _debug(
            "[woocommerce] sync start "
            f"payment={payment_id} db_status={payment.status} target_wc_status={action_status} "
            f"stripe_session={payment.stripe_session_id} existing_wc_order={payment.woocommerce_order_id}"
        )

        if payment.woocommerce_order_id:
            order_id = payment.woocommerce_order_id
            payment.woocommerce_order_status = f"updating_{action_status}"
            payment.woocommerce_order_error = None
            db.commit()
            return _update_existing_order(payment_id, order_id, action_status)

        if payment.woocommerce_order_status in ("creating", f"updating_{action_status}"):
            _debug(f"[woocommerce] payment={payment_id} skipped: order sync already in progress")
            return None

        payment.woocommerce_order_status = "creating"
        payment.woocommerce_order_error = None
        db.commit()
    except Exception as e:
        db.rollback()
        logger.exception(f"[woocommerce] Could not mark order creation for payment {payment_id}: {e}")
        return None
    finally:
        db.close()

    db = SessionLocal()
    try:
        payment = db.query(PaymentTransaction).filter(PaymentTransaction.id == payment_id).first()
        if not payment:
            return None

        user = db.query(User).filter(User.id == payment.user_id).first()
        if not user:
            raise RuntimeError(f"User not found for payment {payment_id}")

        plan = _plan_for_payment(payment)

        payload = _build_order_payload(payment, user, plan, action_status)
        _debug(
            "[woocommerce] creating order "
            f"payment={payment_id} wc_status={action_status} amount_cents={payment.amount_total} "
            f"currency={payment.currency} email={user.email}"
        )
        response = _send_order_with_log(
            payment_id=str(payment.id),
            action="create",
            target_status=action_status,
            order_id=None,
            payload=payload,
            send=lambda: _post_order(payload),
        )
        order_id = int(response["id"])

        payment.woocommerce_order_id = order_id
        payment.woocommerce_order_status = response.get("status") or "created"
        payment.woocommerce_order_error = None
        payment.woocommerce_order_created_at = datetime.now(timezone.utc)
        db.commit()

        _debug(f"[woocommerce] created order={order_id} payment={payment_id} wc_status={payment.woocommerce_order_status}")
        return order_id
    except Exception as e:
        db.rollback()
        _mark_order_failed(payment_id, str(e))
        logger.exception(f"[woocommerce] Failed to create order for payment {payment_id}: {e}")
        print(f"[woocommerce] payment={payment_id} failed: {e}", flush=True)
        return None
    finally:
        db.close()


def create_woocommerce_order_for_payment(payment_id: str) -> int | None:
    """Backward-compatible wrapper for existing call sites."""
    return sync_woocommerce_order_for_payment(payment_id)


def get_woocommerce_order(order_id: int) -> dict | None:
    """Fetch a WooCommerce order by id using the configured REST credentials."""
    if not order_id or not _is_configured():
        return None
    try:
        return _get_order(int(order_id))
    except Exception as e:
        logger.warning(f"[woocommerce] Could not fetch order {order_id}: {e}")
        return None


def _is_configured() -> bool:
    return all([
        os.getenv("WOOCOMMERCE_STORE_URL") or os.getenv("WOOCOMMERCE_API_URL"),
        os.getenv("WOOCOMMERCE_CONSUMER_KEY"),
        os.getenv("WOOCOMMERCE_CONSUMER_SECRET"),
    ])


def _plan_for_payment(payment: PaymentTransaction) -> dict:
    plan = get_active_plan_by_price_id(payment.package_id)
    if plan:
        return plan

    invoice_type = _invoice_type_from_package_id(payment.package_id)
    if invoice_type:
        label = "Bulk Credits" if invoice_type == "bulk_credits" else "Manual Credits"
        return {
            "name": payment.invoice_product_name or f"{payment.credits} {label}",
            "description": payment.invoice_product_description,
            "credits": payment.credits,
            "plan_type": "invoice",
            "stripe_price_id": payment.package_id,
            "stripe_product_id": None,
            "invoice_type": invoice_type,
        }

    return {
        "name": f"{payment.credits} Validation Credits",
        "credits": payment.credits,
        "plan_type": "one_off",
        "stripe_price_id": payment.package_id,
        "stripe_product_id": None,
    }


def _invoice_type_from_package_id(package_id: str | None) -> str | None:
    if not package_id or not package_id.startswith("invoice:"):
        return None
    parts = package_id.split(":")
    return parts[1] if len(parts) > 1 else "manual_credits"


def _is_invoice_payment(payment: PaymentTransaction, plan: dict | None = None) -> bool:
    return bool(_invoice_type_from_package_id(payment.package_id) or (plan or {}).get("plan_type") == "invoice")


def _invoice_discount_meta(payment: PaymentTransaction) -> tuple[str, str]:
    credits = max(1, int(payment.credits or 1))
    config = _invoice_pricing_config()
    tiers = config.get("tiers") or DEFAULT_INVOICE_TIERS
    tier = next(
        item for item in sorted(tiers, key=lambda row: int(row.get("min_credits") or row.get("min") or 1), reverse=True)
        if credits >= int(item.get("min_credits") or item.get("min") or 1)
    )
    base_price = _decimal_or_default(config.get("base_price_per_credit"), INVOICE_BASE_CREDIT_PRICE)
    price_per_credit = _decimal_or_default(tier.get("price_per_credit"), INVOICE_BASE_CREDIT_PRICE)
    if base_price <= 0:
        discount = Decimal("0.0")
    else:
        discount = (((base_price - price_per_credit) / base_price) * Decimal("100")).quantize(Decimal("0.1"))
    if discount < 0:
        discount = Decimal("0.0")
    return f"{discount:.1f}", str(tier.get("label") or "")


def _invoice_pricing_config() -> dict:
    config = {
        "base_price_per_credit": float(INVOICE_BASE_CREDIT_PRICE),
        "tiers": DEFAULT_INVOICE_TIERS,
    }
    try:
        if os.path.exists(INVOICE_PRICING_CONFIG_FILE):
            with open(INVOICE_PRICING_CONFIG_FILE, "r", encoding="utf-8") as fh:
                stored = json.load(fh)
            if isinstance(stored, dict):
                config.update({key: value for key, value in stored.items() if value is not None})
    except Exception as e:
        logger.warning("[woocommerce] Could not read invoice pricing config for discount metadata: %s", e)
    return config


def _decimal_or_default(value, default: Decimal) -> Decimal:
    try:
        result = Decimal(str(value))
        return result if result > 0 else default
    except Exception:
        return default


def _build_order_payload(payment: PaymentTransaction, user: User, plan: dict, status: str) -> dict:
    amount = _money(payment.amount_total)
    item_name = plan.get("name") or f"{payment.credits} Validation Credits"
    item_description = plan.get("description") or ""
    billing_interval = _billing_interval(plan)
    set_paid = status in ("completed", "processing")
    stripe_details = _stripe_payment_details(payment)
    cardholder_name = stripe_details.get("cardholder_name") or _full_name(user)
    country = stripe_details.get("country") or os.getenv("WOOCOMMERCE_DEFAULT_SHIPPING_COUNTRY", "").strip().upper()
    first_name, last_name = _user_name_parts(user)

    is_invoice = _is_invoice_payment(payment, plan)
    invoice_discount_percent, invoice_tier_label = _invoice_discount_meta(payment) if is_invoice else ("0.0", "")
    payment_method = "bacs" if is_invoice else "stripe"
    payment_method_title = "Bank Transfer / Invoice" if is_invoice else "Stripe"
    transaction_id = (
        f"invoice-{payment.woocommerce_order_id or payment.id}"
        if is_invoice
        else payment.payment_intent_id or payment.stripe_session_id or str(payment.id)
    )

    payload = {
        "status": status,
        "set_paid": set_paid,
        "currency": (payment.currency or "AUD").upper(),
        "payment_method": payment_method,
        "payment_method_title": payment_method_title,
        "transaction_id": transaction_id,
        "billing": {
            "first_name": first_name,
            "last_name": last_name,
            "email": user.email,
            "phone": user.phone or "",
            **({"country": country} if country else {}),
        },
        "shipping": {
            "first_name": first_name,
            "last_name": last_name,
            **({"country": country} if country else {}),
        },
        "customer_note": f"Validation360 credits purchase: {payment.credits} credits",
        "meta_data": [
            {"key": "validation360_payment_id", "value": str(payment.id)},
            {"key": "validation360_order_source", "value": "invoice_payment" if is_invoice else "stripe_checkout"},
            {"key": "stripe_session_id", "value": payment.stripe_session_id or ""},
            {"key": "stripe_payment_intent_id", "value": payment.payment_intent_id or ""},
            {"key": "stripe_price_id", "value": payment.package_id},
            {"key": "credits_added", "value": str(payment.credits)},
            {"key": "invoice_discount_percent", "value": invoice_discount_percent},
            {"key": "invoice_tier_label", "value": invoice_tier_label},
            {"key": "validation360_user_id", "value": str(payment.user_id)},
            {"key": "validation360_payment_status", "value": payment.status},
            {"key": "payment_reference", "value": payment.invoice_payment_reference or ""},
            {"key": "payment_reference_submitted_at", "value": payment.invoice_reference_submitted_at.isoformat() if payment.invoice_reference_submitted_at else ""},
            {"key": "payment_verified_by", "value": str(payment.invoice_payment_verified_by or "")},
            {"key": "credits_allocated", "value": "true" if payment.status == "completed" else "false"},
            {"key": "plan_name", "value": item_name},
            {"key": "invoice_product_description", "value": item_description},
            {"key": "invoice_type", "value": plan.get("invoice_type") or ""},
            {"key": "billing_interval", "value": billing_interval},
            {"key": "cardholder_name", "value": cardholder_name},
            {"key": "_wc_order_attribution_source_type", "value": "utm"},
            {"key": "_wc_order_attribution_utm_source", "value": "Validation360 App"},
            {"key": "_wc_order_attribution_utm_medium", "value": "app_checkout"},
            {"key": "_wc_order_attribution_device_type", "value": "unknown"},
            {"key": "_wc_order_attribution_session_pages", "value": "1"},
            {"key": "_wc_order_attribution_session_count", "value": "1"},
        ],
    }

    payload["fee_lines"] = [{
        "name": item_name,
        "tax_status": "none",
        "total": amount,
        "meta_data": [
            {"key": "stripe_price_id", "value": payment.package_id},
            {"key": "credits_added", "value": str(payment.credits)},
            {"key": "invoice_discount_percent", "value": invoice_discount_percent},
            {"key": "invoice_tier_label", "value": invoice_tier_label},
            {"key": "validation360_payment_id", "value": str(payment.id)},
            {"key": "billing_interval", "value": billing_interval},
            {"key": "invoice_product_description", "value": item_description},
        ],
    }]

    return payload


def _update_existing_order(payment_id: str, order_id: int, status: str) -> int | None:
    db = SessionLocal()
    try:
        payment = db.query(PaymentTransaction).filter(PaymentTransaction.id == payment_id).first()
        if not payment:
            return None
        user = db.query(User).filter(User.id == payment.user_id).first()
        if not user:
            raise RuntimeError(f"User not found for payment {payment_id}")

        stripe_details = _stripe_payment_details(payment)
        cardholder_name = stripe_details.get("cardholder_name") or _full_name(user)
        country = stripe_details.get("country") or os.getenv("WOOCOMMERCE_DEFAULT_SHIPPING_COUNTRY", "").strip().upper()
        first_name, last_name = _user_name_parts(user)
        plan = _plan_for_payment(payment)
        billing_interval = _billing_interval(plan)
        is_invoice = _is_invoice_payment(payment, plan)
        invoice_discount_percent, invoice_tier_label = _invoice_discount_meta(payment) if is_invoice else ("0.0", "")
        transaction_id = (
            f"invoice-{payment.woocommerce_order_id or payment.id}"
            if is_invoice
            else payment.payment_intent_id or payment.stripe_session_id or str(payment.id)
        )

        payload = {
            "status": status,
            "set_paid": status in ("completed", "processing"),
            "payment_method": "bacs" if is_invoice else "stripe",
            "payment_method_title": "Bank Transfer / Invoice" if is_invoice else "Stripe",
            "transaction_id": transaction_id,
            "billing": {
                "first_name": first_name,
                "last_name": last_name,
                "email": user.email,
                "phone": user.phone or "",
                **({"country": country} if country else {}),
            },
            "shipping": {
                "first_name": first_name,
                "last_name": last_name,
                **({"country": country} if country else {}),
            },
            "meta_data": [
                {"key": "validation360_payment_id", "value": str(payment.id)},
                {"key": "validation360_order_source", "value": "invoice_payment" if is_invoice else "stripe_checkout"},
                {"key": "stripe_session_id", "value": payment.stripe_session_id or ""},
                {"key": "stripe_payment_intent_id", "value": payment.payment_intent_id or ""},
                {"key": "validation360_payment_status", "value": payment.status},
                {"key": "invoice_discount_percent", "value": invoice_discount_percent},
                {"key": "invoice_tier_label", "value": invoice_tier_label},
                {"key": "payment_reference", "value": payment.invoice_payment_reference or ""},
                {"key": "payment_reference_submitted_at", "value": payment.invoice_reference_submitted_at.isoformat() if payment.invoice_reference_submitted_at else ""},
                {"key": "payment_verified_by", "value": str(payment.invoice_payment_verified_by or "")},
                {"key": "credits_allocated", "value": "true" if payment.status == "completed" else "false"},
                {"key": "plan_name", "value": plan.get("name") or f"{payment.credits} Validation Credits"},
                {"key": "invoice_product_description", "value": plan.get("description") or ""},
                {"key": "invoice_type", "value": plan.get("invoice_type") or ""},
                {"key": "billing_interval", "value": billing_interval},
                {"key": "cardholder_name", "value": cardholder_name},
                {"key": "_wc_order_attribution_source_type", "value": "utm"},
                {"key": "_wc_order_attribution_utm_source", "value": "Validation360 App"},
                {"key": "_wc_order_attribution_utm_medium", "value": "app_checkout"},
                {"key": "_wc_order_attribution_device_type", "value": "unknown"},
                {"key": "_wc_order_attribution_session_pages", "value": "1"},
                {"key": "_wc_order_attribution_session_count", "value": "1"},
            ],
        }
        response = _send_order_with_log(
            payment_id=str(payment.id),
            action="update",
            target_status=status,
            order_id=order_id,
            payload=payload,
            billing_interval=billing_interval,
            send=lambda: _put_order(order_id, payload),
        )
        payment.woocommerce_order_status = response.get("status") or status
        payment.woocommerce_order_error = None
        if not payment.woocommerce_order_created_at:
            payment.woocommerce_order_created_at = datetime.now(timezone.utc)
        db.commit()
        _debug(f"[woocommerce] updated order={order_id} payment={payment_id} wc_status={status}")
        return order_id
    except Exception as e:
        db.rollback()
        _mark_order_failed(payment_id, str(e))
        logger.exception(f"[woocommerce] Failed to update order {order_id} for payment {payment_id}: {e}")
        print(f"[woocommerce] payment={payment_id} order={order_id} update failed: {e}", flush=True)
        return None
    finally:
        db.close()


def _post_order(payload: dict) -> dict:
    return _send_order_request(_orders_url(), "POST", payload)


def _put_order(order_id: int, payload: dict) -> dict:
    return _send_order_request(f"{_orders_url()}/{order_id}", "PUT", payload)


def _get_order(order_id: int) -> dict:
    return _send_order_request(f"{_orders_url()}/{order_id}", "GET", None)


def _send_order_with_log(
    payment_id: str,
    action: str,
    target_status: str,
    order_id: int | None,
    payload: dict,
    send,
    billing_interval: str | None = None,
) -> dict:
    response = None
    error = None
    logged_order_id = order_id
    try:
        response = send()
        if response.get("id"):
            logged_order_id = int(response["id"])
        return response
    except Exception as e:
        error = str(e)
        raise
    finally:
        _log_order_sync_attempt(
            payment_id=payment_id,
            order_id=logged_order_id,
            action=action,
            target_status=target_status,
            billing_interval=billing_interval or _billing_interval_from_payload(payload),
            request_payload=payload,
            response_payload=response,
            error_message=error,
        )


def _send_order_request(api_url: str, method: str, payload: dict | None) -> dict:
    body = json.dumps(payload).encode("utf-8") if payload is not None else None
    token = base64.b64encode(
        f"{os.environ['WOOCOMMERCE_CONSUMER_KEY']}:{os.environ['WOOCOMMERCE_CONSUMER_SECRET']}".encode("utf-8")
    ).decode("ascii")

    headers = {
        "Authorization": f"Basic {token}",
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Validation360/1.0",
    }

    try:
        _debug(f"[woocommerce] API {method} {api_url}")
        return _open_json_request(api_url, method, body, headers)
    except HTTPError as e:
        if e.code in (401, 403):
            _debug(f"[woocommerce] API {method} failed with HTTP {e.code}; retrying with query-string credentials")
            try:
                return _open_json_request(_with_auth_query(api_url), method, body, {
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                    "User-Agent": "Validation360/1.0",
                })
            except HTTPError as retry_error:
                error_body = retry_error.read().decode("utf-8", errors="replace")
                print(f"[woocommerce] API retry failed HTTP {retry_error.code}: {error_body}", flush=True)
                raise RuntimeError(f"WooCommerce API returned HTTP {retry_error.code}: {error_body}") from retry_error
        error_body = e.read().decode("utf-8", errors="replace")
        print(f"[woocommerce] API failed HTTP {e.code}: {error_body}", flush=True)
        raise RuntimeError(f"WooCommerce API returned HTTP {e.code}: {error_body}") from e
    except URLError as e:
        raise RuntimeError(f"WooCommerce API request failed: {e.reason}") from e


def _open_json_request(api_url: str, method: str, body: bytes, headers: dict) -> dict:
    request = Request(api_url, data=body, method=method, headers=headers)
    with urlopen(request, timeout=20) as response:
        raw = response.read().decode("utf-8")
        status = response.status
        if not raw or not raw.strip():
            raise RuntimeError(
                f"WooCommerce API returned empty response (HTTP {status}). "
                f"URL: {api_url}  — This usually means the store URL is wrong, "
                f"the REST API is disabled, or a firewall/CDN is blocking the request."
            )
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            snippet = raw[:500]
            raise RuntimeError(
                f"WooCommerce API returned non-JSON response (HTTP {status}). "
                f"Body preview: {snippet}"
            )


def _with_auth_query(api_url: str) -> str:
    separator = "&" if "?" in api_url else "?"
    return api_url + separator + urlencode({
        "consumer_key": os.environ["WOOCOMMERCE_CONSUMER_KEY"],
        "consumer_secret": os.environ["WOOCOMMERCE_CONSUMER_SECRET"],
    })


def _orders_url() -> str:
    explicit_api_url = os.getenv("WOOCOMMERCE_API_URL", "").strip()
    if explicit_api_url:
        api_url = explicit_api_url.rstrip("/")
        return api_url if api_url.endswith("/orders") else api_url + "/orders"

    store_url = os.environ["WOOCOMMERCE_STORE_URL"].strip().rstrip("/") + "/"
    return urljoin(store_url, "wp-json/wc/v3/orders")


def _money(cents: int) -> str:
    return str((Decimal(cents or 0) / Decimal("100")).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _billing_interval(plan: dict) -> str:
    return plan.get("interval") or plan.get("billing_interval") or "one_time"


def _billing_interval_from_payload(payload: dict) -> str | None:
    for meta in payload.get("meta_data") or []:
        if meta.get("key") == "billing_interval":
            return meta.get("value")
    return None


def _log_order_sync_attempt(
    payment_id: str,
    order_id: int | None,
    action: str,
    target_status: str,
    billing_interval: str | None,
    request_payload: dict,
    response_payload: dict | None = None,
    error_message: str | None = None,
) -> None:
    db = SessionLocal()
    try:
        log = WooCommerceOrderSyncLog(
            payment_transaction_id=uuid.UUID(payment_id),
            woocommerce_order_id=order_id,
            action=action,
            target_status=target_status,
            billing_interval=billing_interval,
            request_payload=request_payload,
            response_payload=response_payload,
            error_message=error_message[:4000] if error_message else None,
        )
        db.add(log)
        db.commit()
    except Exception as e:
        db.rollback()
        logger.warning(f"[woocommerce] Could not write WooCommerce sync log for payment {payment_id}: {e}")
    finally:
        db.close()


def _stripe_payment_details(payment: PaymentTransaction) -> dict:
    if not os.getenv("STRIPE_SECRET_KEY"):
        return {}

    stripe.api_key = stripe.api_key or os.getenv("STRIPE_SECRET_KEY")

    try:
        payment_intent = None
        session = None

        if payment.payment_intent_id:
            payment_intent = stripe.PaymentIntent.retrieve(
                payment.payment_intent_id,
                expand=["payment_method"],
            )
        elif payment.stripe_session_id:
            session = stripe.checkout.Session.retrieve(
                payment.stripe_session_id,
                expand=["payment_intent.payment_method"],
            )
            payment_intent = getattr(session, "payment_intent", None)

        details = {}
        if session:
            details.update(_compact_details(_details_from_checkout_session(session)))
        details.update(_compact_details(_details_from_payment_intent(payment_intent)))
        return details
    except Exception as e:
        logger.warning(f"[woocommerce] Could not read Stripe cardholder details for payment {payment.id}: {e}")
        return {}


def _details_from_payment_intent(payment_intent) -> dict:
    payment_method = getattr(payment_intent, "payment_method", None)
    billing_details = getattr(payment_method, "billing_details", None)
    address = getattr(billing_details, "address", None)

    return {
        "cardholder_name": _get_stripe_value(billing_details, "name"),
        "country": (_get_stripe_value(address, "country") or "").upper(),
    }


def _details_from_checkout_session(session) -> dict:
    customer_details = getattr(session, "customer_details", None)
    address = getattr(customer_details, "address", None)

    return {
        "cardholder_name": _get_stripe_value(customer_details, "name"),
        "country": (_get_stripe_value(address, "country") or "").upper(),
    }


def _get_stripe_value(obj, key: str):
    if not obj:
        return None
    if isinstance(obj, dict):
        return obj.get(key)
    return getattr(obj, key, None)


def _compact_details(details: dict) -> dict:
    return {key: value for key, value in details.items() if value}


def _full_name(user: User) -> str:
    return " ".join(part for part in [user.first_name, user.last_name] if part).strip()


def _user_name_parts(user: User) -> tuple[str, str]:
    return user.first_name or "", user.last_name or ""


def _woocommerce_status_for_payment(payment_status: str) -> str:
    return {
        "pending": "pending",
        "processing": "pending",
        "completed": "completed",
        "failed": "failed",
        "cancelled": "cancelled",
        "expired": "cancelled",
    }.get(payment_status or "pending", "pending")


def _mark_order_failed(payment_id: str, error: str) -> None:
    _mark_order_status(payment_id, "failed", error)


def _mark_order_status(payment_id: str, status: str, error: str | None = None) -> None:
    db = SessionLocal()
    try:
        payment = db.query(PaymentTransaction).filter(PaymentTransaction.id == payment_id).first()
        if payment:
            payment.woocommerce_order_status = status
            payment.woocommerce_order_error = error[:4000] if error else None
            db.commit()
    except Exception:
        db.rollback()
    finally:
        db.close()


def sync_woocommerce_product_price(stripe_product_id: str, name: str, price_cents: int) -> dict:
    """
    Finds a WooCommerce product by SKU or stripe_product_id custom field and updates its price.
    """
    if not _is_configured():
        return {"success": False, "error": "WooCommerce is not configured"}

    store_url = os.getenv("WOOCOMMERCE_STORE_URL") or os.getenv("WOOCOMMERCE_API_URL")
    key = os.getenv("WOOCOMMERCE_CONSUMER_KEY")
    secret = os.getenv("WOOCOMMERCE_CONSUMER_SECRET")

    if not store_url or not key or not secret:
        return {"success": False, "error": "WooCommerce credentials not configured"}

    store_url = store_url.strip()
    if store_url.endswith("/products") or store_url.endswith("/products/"):
        base_api_url = store_url.rstrip("/")
    else:
        base_api_url = store_url.rstrip("/") + "/wp-json/wc/v3/products"
    
    # Search URL by SKU first. Some stores may not use SKU, but still keep stripe_product_id as custom metadata.
    search_url = f"{base_api_url}?sku={stripe_product_id}"
    
    def send_req(api_url, method="GET", payload=None):
        body = json.dumps(payload).encode("utf-8") if payload is not None else None
        token = base64.b64encode(f"{key}:{secret}".encode("utf-8")).decode("ascii")
        headers = {
            "Authorization": f"Basic {token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Validation360/1.0",
        }
        try:
            req = Request(api_url, data=body, method=method, headers=headers)
            with urlopen(req, timeout=20) as res:
                return json.loads(res.read().decode("utf-8")), None
        except HTTPError as e:
            if e.code in (401, 403):
                sep = "&" if "?" in api_url else "?"
                qs_url = f"{api_url}{sep}consumer_key={key}&consumer_secret={secret}"
                try:
                    req2 = Request(qs_url, data=body, method=method, headers={
                        "Content-Type": "application/json",
                        "Accept": "application/json",
                        "User-Agent": "Validation360/1.0",
                    })
                    with urlopen(req2, timeout=20) as res2:
                        return json.loads(res2.read().decode("utf-8")), None
                except HTTPError as e2:
                    error_body = e2.read().decode("utf-8", errors="replace")
                    return None, f"WooCommerce HTTP {e2.code}: {error_body}"
                except Exception as retry_err:
                    return None, str(retry_err)
            error_body = e.read().decode("utf-8", errors="replace")
            return None, f"WooCommerce HTTP {e.code}: {error_body}"
        except Exception as e:
            return None, str(e)

    # Search WooCommerce product by SKU first.
    products, err = send_req(search_url, "GET")
    if err:
        return {"success": False, "error": f"Failed to search product in WooCommerce: {err}"}

    found_product = products[0] if products and len(products) > 0 else None

    # Fallback: match on stripe_product_id custom metadata.
    if not found_product:
        page = 1
        while True:
            page_url = f"{base_api_url}?per_page=100&page={page}"
            page_products, page_err = send_req(page_url, "GET")
            if page_err:
                return {"success": False, "error": f"Failed to search WooCommerce metadata: {page_err}"}
            if not page_products:
                break
            for product in page_products:
                meta_data = product.get("meta_data") or []
                for meta in meta_data:
                    if meta.get("key") == "stripe_product_id" and str(meta.get("value")) == str(stripe_product_id):
                        found_product = product
                        break
                if found_product:
                    break
            if found_product or len(page_products) < 100 or page >= 10:
                break
            page += 1

    price_str = f"{price_cents / 100:.2f}"

    if found_product:
        product_id = found_product["id"]
        update_url = f"{base_api_url}/{product_id}"
        payload = {
            "regular_price": price_str,
            "price": price_str,
        }
        if found_product.get("sale_price"):
            payload["sale_price"] = price_str
        res, err = send_req(update_url, "PUT", payload)
        if err:
            return {"success": False, "error": f"Failed to update product in WooCommerce: {err}"}
        return {"success": True, "action": "updated", "wc_product_id": res["id"]}

    return {
        "success": False,
        "error": (
            "WooCommerce product was not found by SKU or stripe_product_id metadata and will not be created automatically. "
            "Ensure the WooCommerce product SKU or stripe_product_id custom field matches the Stripe product ID and that the API credentials point to the correct store."
        )
    }

