"""
modules/payments/__init__.py

Exports the Flask Blueprints for registration in app.py:
  - payments_bp           → checkout session creation (/api/payments/*)
  - stripe_webhook_bp     → Stripe webhook receiver (/stripe/webhook)
  - woocommerce_webhook_bp → WooCommerce order webhook receiver (/woocommerce/webhook)
  - annual_mgr_bp         → annual subscription monthly credit manager (/admin/annual-credits/*)
"""

from .routes import payments_bp
from .webhook import stripe_webhook_bp
from .woocommerce_webhook import woocommerce_webhook_bp
from .annual_subscription_manager import annual_mgr_bp

__all__ = ["payments_bp", "stripe_webhook_bp", "woocommerce_webhook_bp", "annual_mgr_bp"]
