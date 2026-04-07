import os
import logging
import requests
import datetime
import uuid
import json
from sqlalchemy import func, desc
from database.engine import SessionLocal
from database.models import (
    User, CreditWallet, Subscription, StripePrice, StripeProduct,
    PaymentTransaction, PaymentLog, PaymentRefund, Document,
    ValidationJob, UserToken
)

logger = logging.getLogger(__name__)

class ZohoCRMService:
    def __init__(self):
        self.client_id = os.getenv("ZOHO_CLIENT_ID")
        self.client_secret = os.getenv("ZOHO_CLIENT_SECRET")
        self.refresh_token = os.getenv("ZOHO_REFRESH_TOKEN")
        self.api_domain = os.getenv("ZOHO_API_DOMAIN", "https://www.zohoapis.com")
        self.access_token = None

    def _get_access_token(self):
        """Fetch a fresh access token using the refresh token."""
        accounts_url = os.getenv("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.com")
        url = f"{accounts_url}/oauth/v2/token"
        params = {
            "refresh_token": self.refresh_token,
            "client_id": self.client_id,
            "client_secret": self.client_secret,
            "grant_type": "refresh_token"
        }
        res = requests.post(url, params=params)
        if res.status_code == 200:
            data = res.json()
            self.access_token = data.get("access_token")
            return self.access_token
        else:
            logger.error(f"Zoho OAuth failed: {res.text}")
            return None

    def upsert_validation_360_record(self, user_id: str):
        """Aggregate data for a user and push it to the Validation_360 module."""
        if not self.access_token:
            if not self._get_access_token():
                logger.error(f"Failed to obtain Zoho access token for user {user_id}")
                return False

        data = self._gather_user_data(user_id)
        if not data:
            logger.error(f"No data gathered for user {user_id}. Skipping Zoho sync.")
            return False

        headers = {
            "Authorization": f"Zoho-oauthtoken {self.access_token}",
            "Content-Type": "application/json"
        }

        # Attempt to find existing Zoho record by Email to explicitly update it (prevents duplicate inserts)
        search_url = f"{self.api_domain}/crm/v2/Validation_360/search"
        search_params = {"criteria": f"(Email:equals:{data['Email']})"}
        
        try:
            search_res = requests.get(search_url, headers=headers, params=search_params)
            if search_res.status_code == 200:
                search_data = search_res.json()
                if search_data.get("data") and len(search_data["data"]) > 0:
                    records = search_data["data"]
                    # Sort by id (string sorting works since Zoho v2 IDs are 19 digits)
                    # The smallest ID is the oldest / original record.
                    records.sort(key=lambda x: x.get("id", ""))
                    
                    existing_id = records[0]["id"]
                    data["id"] = existing_id
                    logger.info(f"Using existing Zoho record {existing_id} for email {data['Email']}")
                    
                    # Automated De-duplication: Delete newer ghost clones natively
                    if len(records) > 1:
                        duplicate_ids = [r["id"] for r in records[1:]]
                        logger.info(f"Found {len(duplicate_ids)} duplicate records for {data['Email']}. Deleting...")
                        delete_url = f"{self.api_domain}/crm/v2/Validation_360?ids={','.join(duplicate_ids)}"
                        del_res = requests.delete(delete_url, headers=headers)
                        if del_res.status_code in [200, 204]:
                            logger.info(f"Successfully deleted duplicate records: {duplicate_ids}")
                        else:
                            logger.warning(f"Failed to delete duplicate records: {del_res.text}")
                            
        except Exception as e:
            logger.warning(f"Error searching/deduplicating existing Zoho record: {e}")

        url = f"{self.api_domain}/crm/v2/Validation_360/upsert"
        payload = {
            "data": [data],
            "duplicate_check_fields": ["External_User_ID"]
        }

        try:
            logger.info(f"Syncing user {user_id} to Zoho CRM...")
            res = requests.post(url, headers=headers, json=payload)
            
            # Handle expired token gracefully
            if res.status_code == 401:
                logger.info("Zoho token expired. Refreshing and retrying...")
                if self._get_access_token():
                    headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                    res = requests.post(url, headers=headers, json=payload)
            
            if res.status_code in [200, 201, 202]:
                resp_json = res.json()
                logger.info(f"Zoho sync successful for user {user_id}: {json.dumps(resp_json)}")
                return True
            else:
                logger.error(f"Zoho sync failed for user {user_id}. Status: {res.status_code}, Response: {res.text}")
                return False
                
        except Exception as e:
            logger.error(f"Unexpected error during Zoho sync for user {user_id}: {str(e)}")
            return False

    def _gather_user_data(self, user_id: str):
        """Gather all necessary metrics for the Validation_360 module layout."""
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.id == uuid.UUID(user_id)).first()
            if not user:
                return None

            wallet = db.query(CreditWallet).filter(CreditWallet.client_id == user.id).first()
            sub = db.query(Subscription).filter(Subscription.user_id == user.id, Subscription.status == 'active').first()
            
            # Count total validations and documents
            total_validations = db.query(func.count(ValidationJob.id)).filter(ValidationJob.client_id == user.id, ValidationJob.status == 'SUCCESS').scalar() or 0
            total_docs = db.query(func.count(Document.id)).filter(Document.uploaded_by == user.id).scalar() or 0
            
            # Last validation date
            last_validation = db.query(ValidationJob.completed_at).filter(ValidationJob.client_id == user.id, ValidationJob.status == 'SUCCESS').order_by(desc(ValidationJob.completed_at)).first()
            
            # Payment history
            total_payments = db.query(func.count(PaymentTransaction.id)).filter(PaymentTransaction.user_id == user.id, PaymentTransaction.status == 'completed').scalar() or 0
            last_payment = db.query(PaymentTransaction).filter(PaymentTransaction.user_id == user.id, PaymentTransaction.status == 'completed').order_by(desc(PaymentTransaction.completed_at)).first()
            
            # Refund info
            has_refund = db.query(PaymentRefund).filter(PaymentRefund.user_id == user.id).first() is not None
            total_refund_amount = db.query(func.sum(PaymentRefund.amount_refunded)).filter(PaymentRefund.user_id == user.id).scalar() or 0

            # Last login (from tokens table)
            last_token = db.query(UserToken.last_activity_at).filter(UserToken.user_id == user.id).order_by(desc(UserToken.last_activity_at)).first()

            # Format dates to ISO string with timezone because Zoho requires aware datetimes
            def format_date(dt):
                if not dt:
                    return None
                import datetime
                if dt.tzinfo is None:
                    # Database dates are stored in UTC
                    dt = dt.replace(tzinfo=datetime.timezone.utc)
                # Zoho expects format like: 2026-04-07T10:36:18+05:30
                # isoformat() with aware datetime produces 2026-04-07T10:36:18+00:00
                return dt.isoformat(timespec='seconds')

            # Mapping based on Sections A-F
            zoho_data = {
                "External_User_ID": str(user.id),
                "Email": user.email,
                "Name": f"{user.first_name or ''} {user.last_name or ''}".strip() or user.email,
                
                # Section A — Identity & Profile
                "First_Name": user.first_name,
                "Last_Name": user.last_name,
                "Phone": user.phone,
                "Lead_Source": user.origin_source,
                "Account_Status": user.status,
                "Signup_At": format_date(user.created_at),

                # Section B — Demo Journey
                "Demo_Taken": user.is_demo,
                "Demo_Date": format_date(user.created_at) if user.is_demo else None,
                "Demo_Status": "Converted" if not user.is_demo else "Prospect",
                "Demo_Terms_Accepted": user.accept_terms,
                "Demo_Converted": not user.is_demo,
                "Demo_Source": user.origin_source,

                # Section C — Subscription & Billing State
                "Current_Stage": "Subscriber" if sub else "Free Tier",
                "Subscription_Status": sub.status if sub else "inactive",
                "Plan_Name": wallet.plan_id if wallet else None,
                "Plan_Interval": wallet.plan_interval if wallet else None,
                "Subscription_Start_Date": format_date(sub.current_period_start) if sub else None,
                "Subscription_Renewal_Date": format_date(sub.current_period_end) if sub else None,
                "Subscription_Cancelled": sub.cancel_at_period_end if sub else False,
                "Cancellation_Date": format_date(sub.cancelled_at) if sub else None,
                "Stripe_Customer_ID": user.stripe_customer_id,
                "Stripe_Subscription_ID": user.stripe_subscription_id,

                # Section D — Credits & Usage
                "Available_Credits": wallet.available_credits if wallet else 0,
                "Total_Credits_Purchased": wallet.total_credits if wallet else 0,
                "Credits_Used_Lifetime": wallet.used_credits if wallet else 0,
                "Subscription_Credits": wallet.subscription_credits if wallet else 0,
                "Credits_Used_This_Cycle": wallet.subscription_credits_used_in_cycle if wallet else 0,
                "Credit_Reset_Date": format_date(wallet.next_credit_reset_date) if wallet else None,
                "Subscription_End_Date": format_date(wallet.subscription_end_date) if wallet else None,
                "Is_Topup_User": wallet.total_credits > (wallet.subscription_credits or 0) if wallet else False,

                # Section E — Activity & Engagement
                "Last_Login_Date": format_date(last_token[0]) if last_token else None,
                "Last_Active_Date": format_date(last_token[0]) if last_token else None,
                "Total_Validations_Run": total_validations,
                "Total_Documents_Uploaded": total_docs,
                "Last_Validation_Date": format_date(last_validation[0]) if last_validation else None,

                # Section F — Payment History
                "Total_Payments_Made": total_payments,
                "Last_Payment_Date": format_date(last_payment.completed_at) if last_payment else None,
                "Last_Payment_Amount_AUD": (last_payment.amount_total / 100.0) if last_payment else 0.0,
                "Payment_Method": last_payment.stripe_payment_method_type if last_payment else None,
                "Has_Refund": has_refund,
                "Refund_Amount": (total_refund_amount / 100.0)
            }

            # Optional: Clean up None values if Zoho doesn't like them
            return {k: v for k, v in zoho_data.items() if v is not None}

        finally:
            db.close()
