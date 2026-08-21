import uuid
from datetime import datetime, timezone
from database.engine import SessionLocal
from database.models import User, CouponRedemption
from modules.payments.webhook import _process_coupon_redemption
from crm_integration.zoho_service import ZohoCRMService

def run_test():
    db = SessionLocal()
    try:
        # Create test user
        test_user = User(
            id=uuid.uuid4(),
            email="test_all_coupons@example.com",
            password="hashed_test_password",
            first_name="Coupon",
            last_name="Tester",
            status="active"
        )
        db.add(test_user)
        db.commit()
        user_uuid = test_user.id

        mock_session_id = f"cs_test_{uuid.uuid4().hex[:8]}"
        mock_stripe_session = {
            "id": mock_session_id,
            "customer": "cus_test_123",
            "currency": "aud",
            "total_details": {
                "amount_discount": 1000,
                "breakdown": {
                    "discounts": [
                        {
                            "amount": 1000,
                            "discount": {
                                "id": "di_test_999",
                                "start": datetime.now(timezone.utc).timestamp(),
                                "promotion_code": {
                                    "id": "promo_123",
                                    "code": "SUMMER20"
                                },
                                "coupon": {
                                    "id": "coupon_summer20",
                                    "name": "Summer 20 Percent Off",
                                    "percent_off": 20.0,
                                    "currency": "aud"
                                }
                            }
                        }
                    ]
                }
            }
        }

        _process_coupon_redemption(
            db=db,
            user_uuid=user_uuid,
            stripe_customer_id="cus_test_123",
            stripe_obj=mock_stripe_session,
            stripe_session_id=mock_session_id,
            currency="aud"
        )
        db.commit()

        zoho = ZohoCRMService()
        payload = zoho._gather_user_data(str(user_uuid))
        print("--- GATHERED ZOHO COUPON FIELDS ---")
        for k in [
            "Last_Redeemed_Coupon_Code",
            "Last_Coupon_Discount_Amount",
            "Coupon_Redeemed_At",
            "Total_Coupon_Redemptions_Count",
            "Total_Coupon_Discount_Savings",
            "Has_Used_Coupon",
            "Last_Discount_Type",
            "First_Redeemed_Coupon_Code",
            "First_Coupon_Redeemed_At"
        ]:
            print(f"  {k}: {payload.get(k)}")

        assert payload.get("Last_Redeemed_Coupon_Code") == "SUMMER20"
        assert payload.get("Last_Coupon_Discount_Amount") == 10.0
        assert payload.get("Has_Used_Coupon") is True
        assert payload.get("Last_Discount_Type") == "percent_off"
        assert payload.get("First_Redeemed_Coupon_Code") == "SUMMER20"
        print("[SUCCESS] All Zoho Coupon Fields Verified Successfully!")

    finally:
        db.query(CouponRedemption).filter(CouponRedemption.user_id == user_uuid).delete()
        db.query(User).filter(User.id == user_uuid).delete()
        db.commit()
        db.close()

if __name__ == "__main__":
    run_test()
