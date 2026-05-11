"""
WooCommerce order creation/update for Stripe payment attempts.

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

        plan = get_active_plan_by_price_id(payment.package_id) or {
            "name": f"{payment.credits} Validation Credits",
            "credits": payment.credits,
            "plan_type": "one_off",
            "stripe_price_id": payment.package_id,
            "stripe_product_id": None,
        }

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


def _is_configured() -> bool:
    return all([
        os.getenv("WOOCOMMERCE_STORE_URL") or os.getenv("WOOCOMMERCE_API_URL"),
        os.getenv("WOOCOMMERCE_CONSUMER_KEY"),
        os.getenv("WOOCOMMERCE_CONSUMER_SECRET"),
    ])


def _build_order_payload(payment: PaymentTransaction, user: User, plan: dict, status: str) -> dict:
    amount = _money(payment.amount_total)
    item_name = plan.get("name") or f"{payment.credits} Validation Credits"
    billing_interval = _billing_interval(plan)
    set_paid = status in ("completed", "processing")
    stripe_details = _stripe_payment_details(payment)
    cardholder_name = stripe_details.get("cardholder_name") or _full_name(user)
    country = stripe_details.get("country") or os.getenv("WOOCOMMERCE_DEFAULT_SHIPPING_COUNTRY", "").strip().upper()
    first_name, last_name = _user_name_parts(user)

    payload = {
        "status": status,
        "set_paid": set_paid,
        "currency": (payment.currency or "AUD").upper(),
        "payment_method": "stripe",
        "payment_method_title": "Stripe",
        "transaction_id": payment.payment_intent_id or payment.stripe_session_id or str(payment.id),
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
            {"key": "stripe_session_id", "value": payment.stripe_session_id or ""},
            {"key": "stripe_payment_intent_id", "value": payment.payment_intent_id or ""},
            {"key": "stripe_price_id", "value": payment.package_id},
            {"key": "credits_added", "value": str(payment.credits)},
            {"key": "validation360_user_id", "value": str(payment.user_id)},
            {"key": "validation360_payment_status", "value": payment.status},
            {"key": "plan_name", "value": item_name},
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
            {"key": "billing_interval", "value": billing_interval},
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
        plan = get_active_plan_by_price_id(payment.package_id) or {
            "name": f"{payment.credits} Validation Credits",
            "interval": None,
        }
        billing_interval = _billing_interval(plan)

        payload = {
            "status": status,
            "set_paid": status in ("completed", "processing"),
            "transaction_id": payment.payment_intent_id or payment.stripe_session_id or str(payment.id),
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
                {"key": "stripe_session_id", "value": payment.stripe_session_id or ""},
                {"key": "stripe_payment_intent_id", "value": payment.payment_intent_id or ""},
                {"key": "validation360_payment_status", "value": payment.status},
                {"key": "plan_name", "value": plan.get("name") or f"{payment.credits} Validation Credits"},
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


def _send_order_request(api_url: str, method: str, payload: dict) -> dict:
    body = json.dumps(payload).encode("utf-8")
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
        return json.loads(response.read().decode("utf-8"))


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
