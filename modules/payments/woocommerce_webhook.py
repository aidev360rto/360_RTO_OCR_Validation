import base64
import hashlib
import hmac
import json
import logging
import os

from flask import Blueprint, jsonify, request

from modules.payments.invoice_service import process_woocommerce_order_completed

logger = logging.getLogger(__name__)

woocommerce_webhook_bp = Blueprint("woocommerce_webhook", __name__)


@woocommerce_webhook_bp.route("/woocommerce/webhook", methods=["POST"])
def woocommerce_webhook():
    """
    Receive WooCommerce order webhooks.

    Configure WooCommerce to send Order updated events here. When the order
    status becomes completed/processing, credits are allocated idempotently.
    If WOOCOMMERCE_WEBHOOK_SECRET is configured, X-WC-Webhook-Signature is
    verified using WooCommerce's base64 HMAC-SHA256 body signature.
    """
    raw_body = request.get_data() or b""
    if not _valid_signature(raw_body):
        return jsonify({"error": "Invalid WooCommerce webhook signature"}), 401

    try:
        order = json.loads(raw_body.decode("utf-8") or "{}")
    except json.JSONDecodeError:
        return jsonify({"error": "Invalid JSON payload"}), 400

    event_id = (
        request.headers.get("X-WC-Webhook-Delivery-ID")
        or request.headers.get("X-WC-Webhook-ID")
        or f"wc_order_{order.get('id')}_{order.get('status')}"
    )

    logger.info("[woocommerce-webhook] Received order update id=%s status=%s", order.get("id"), order.get("status"))
    payload, status_code = process_woocommerce_order_completed(
        order,
        event_id=str(event_id),
        ip_address=request.remote_addr,
        user_agent=request.headers.get("User-Agent"),
    )
    return jsonify(payload), status_code


def _valid_signature(raw_body: bytes) -> bool:
    secret = os.getenv("WOOCOMMERCE_WEBHOOK_SECRET", "").strip()
    if not secret:
        return True

    provided = request.headers.get("X-WC-Webhook-Signature", "").strip()
    if not provided:
        return False

    digest = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).digest()
    expected = base64.b64encode(digest).decode("ascii")
    return hmac.compare_digest(expected, provided)
