import os
import stripe
from dotenv import load_dotenv

load_dotenv()
stripe.api_key = os.getenv("STRIPE_SECRET_KEY")

def test_coupon_checkout():
    price_id = "price_1ToNHv8SPRSHUJtvwH2K5lFh"
    coupon_id = "Zw4qnGdY"  # 100% Off Coupon
    
    print(f"Creating Checkout Session with Coupon: {coupon_id} (100% OFF)...")
    try:
        session = stripe.checkout.Session.create(
            payment_method_types=["card"],
            line_items=[{"price": price_id, "quantity": 1}],
            mode="payment",
            discounts=[{"coupon": coupon_id}],
            success_url="http://localhost:5000/profile-page?payment=success",
            cancel_url="http://localhost:5000/profile-page?payment=cancel",
        )
        print(f"\n[SUCCESS] $0.00 Stripe Checkout Session Created Successfully!")
        print(f"URL: {session.url}")
        print(f"Session ID: {session.id}")
        print(f"Amount Total: ${session.amount_total / 100:.2f}")
        print(f"Total Details: {session.total_details}")
    except Exception as e:
        print(f"[ERROR] Failed: {e}")

if __name__ == "__main__":
    test_coupon_checkout()
