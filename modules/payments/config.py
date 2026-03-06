"""
modules/payments/config.py

Single source of truth for credit package definitions.
Imported by stripe_service.py and webhook.py so pricing is
never duplicated or derived from untrusted client input.

price_cents is in the smallest currency unit (cents for USD).
"""

CREDIT_PACKAGES = {
    "starter": {
        "name": "Starter",
        "credits": 10,
        "price_cents": 2000,   # $20.00 AUD
        "currency": "aud",
    },
    "pro": {
        "name": "Pro",
        "credits": 50,
        "price_cents": 8000,   # $80.00 AUD
        "currency": "aud",
    },
    "enterprise": {
        "name": "Enterprise",
        "credits": 200,
        "price_cents": 25000,  # $250.00 AUD
        "currency": "aud",
    },
}
