
import uuid
import sys
import os

# Add project root to path
sys.path.append(os.getcwd())

from database.engine import SessionLocal
from database.models import PaymentTransaction, Subscription, CreditLedger, User, PaymentEvent
from modules.payments.subscription_service import allocate_subscription_credits
from modules.payments.stripe_sync import get_active_plan_by_price_id
from datetime import datetime, timezone

def verify():
    user_id = "1a039a9a-314c-4bfa-8c5e-2c4ebdb95162"
    price_id = "price_1T9OR88SPRSHUJtvhrqvGSuW"
    
    db = SessionLocal()
    try:
        # 1. Setup Transaction
        payment = PaymentTransaction(
            user_id=uuid.UUID(user_id),
            package_id=price_id,
            credits=100,
            amount_total=1000,
            currency="aud",
            status="pending",
            stripe_session_id="test_session_" + str(uuid.uuid4())[:8]
        )
        db.add(payment)
        db.commit()
        db.refresh(payment)
        
        payment_id_str = str(payment.id)
        session_id = payment.stripe_session_id
        
        print(f"Created pending transaction: {payment_id_str}")
        
        # 2. Simulate polling logic from routes.py
        # We simulate that Stripe says it's PAID and it's a SUBSCRIPTION
        stripe_subscription_id = "sub_test_" + str(uuid.uuid4())[:8]
        
        # Use a deterministic synthetic event ID
        synthetic_event_id = f"poll_{session_id}"
        
        # This mirrors the logic in routes.py
        db2 = SessionLocal()
        try:
            # Check if user exists
            user_row = db2.query(User).filter(User.id == user_id).first()
            if not user_row:
                print("User not found")
                return

            # Idempotency lock
            pe = PaymentEvent(
                stripe_event_id=synthetic_event_id,
                stripe_session_id=session_id,
                payment_transaction_id=payment_id_str,
                user_id=user_id,
                processed_at=datetime.now(timezone.utc),
            )
            db2.add(pe)
            db2.commit()
            
            print(f"Created idempotency event: {synthetic_event_id}")
            
            # Now run the subscription allocation
            plan = get_active_plan_by_price_id(price_id)
            if not plan:
                print(f"Plan not found for price {price_id}")
                return
            
            # This is the core function we want to test
            sub = allocate_subscription_credits(
                db=db2,
                user_uuid=uuid.UUID(user_id),
                plan=plan,
                stripe_subscription_id=stripe_subscription_id,
                payment_transaction_id=payment_id_str,
            )
            db2.commit()
            
            print(f"Successfully ran allocate_subscription_credits. Sub ID: {sub.id}")
            
            # 3. Verification
            # Check Subscription table
            sub_verify = db2.query(Subscription).filter(Subscription.stripe_subscription_id == stripe_subscription_id).first()
            if sub_verify:
                print(f"VERIFIED: Subscription record created for {stripe_subscription_id}")
            else:
                print(f"FAILED: Subscription record NOT created for {stripe_subscription_id}")
                
            # Check CreditLedger table
            ledger_verify = db2.query(CreditLedger).filter(
                CreditLedger.client_id == uuid.UUID(user_id),
                CreditLedger.subscription_id == sub_verify.id,
                CreditLedger.reason == "SUBSCRIPTION_START"
            ).first()
            
            if ledger_verify:
                print(f"VERIFIED: CreditLedger entry created with amount {ledger_verify.amount}")
            else:
                print("FAILED: CreditLedger entry NOT created")
                
        except Exception as e:
            db2.rollback()
            print(f"Error during simulation: {e}")
        finally:
            db2.close()
            
    finally:
        db.close()

if __name__ == "__main__":
    verify()
