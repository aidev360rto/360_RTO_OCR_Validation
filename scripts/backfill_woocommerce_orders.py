"""
Create WooCommerce orders for payment attempts that do not have one yet.

Run after setting:
  WOOCOMMERCE_STORE_URL
  WOOCOMMERCE_CONSUMER_KEY
  WOOCOMMERCE_CONSUMER_SECRET
"""

from pathlib import Path
import sys

from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT_DIR))

load_dotenv(ROOT_DIR / ".env", override=True)

from database.engine import SessionLocal
from database.models import PaymentTransaction
from modules.payments.woocommerce_service import sync_woocommerce_order_for_payment


def main() -> None:
    db = SessionLocal()
    try:
        payments = (
            db.query(PaymentTransaction)
            .filter(
                PaymentTransaction.status.in_(["pending", "processing", "completed", "failed", "cancelled", "expired"]),
                PaymentTransaction.woocommerce_order_id.is_(None),
            )
            .order_by(PaymentTransaction.completed_at.desc().nullslast())
            .all()
        )
        payment_ids = [str(payment.id) for payment in payments]
    finally:
        db.close()

    print(f"Found {len(payment_ids)} payment attempts without WooCommerce orders.")
    created = 0
    for payment_id in payment_ids:
        print(f"[backfill] syncing payment {payment_id}", flush=True)
        order_id = sync_woocommerce_order_for_payment(payment_id)
        if order_id:
            created += 1
            print(f"Created WooCommerce order {order_id} for payment {payment_id}")
        else:
            print(f"No WooCommerce order created for payment {payment_id}; check payment_transactions.woocommerce_order_error")

    print(f"Done. Created/updated {created}/{len(payment_ids)} WooCommerce orders.")


if __name__ == "__main__":
    main()
