"""
modules/payments/__init__.py

Exports the two Flask Blueprints for registration in app.py:
  - payments_bp    → checkout session creation (/api/payments/*)
  - stripe_webhook_bp → Stripe webhook receiver (/stripe/webhook)
"""

from .routes import payments_bp
from .webhook import stripe_webhook_bp

__all__ = ["payments_bp", "stripe_webhook_bp"]
