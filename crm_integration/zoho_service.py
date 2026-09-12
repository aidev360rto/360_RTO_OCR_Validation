import os
import logging
import requests
import datetime
import uuid
import json
import threading
from sqlalchemy import func, desc
from database.engine import SessionLocal
from database.models import (
    User, CreditWallet, Subscription, StripePrice, StripeProduct,
    PaymentTransaction, PaymentLog, PaymentRefund, Document,
    ValidationJob, UserToken, ZohoSyncLog, DemoSession, ZohoFormLead,
    CouponRedemption, ReportReview
)
import time

logger = logging.getLogger(__name__)

_email_locks = {}
_locks_guard = threading.Lock()

def _clean_env(key, default=None):
    val = os.getenv(key) or os.getenv(f"{key} ") or os.getenv(f" {key}")
    if val:
        return val.strip().strip('"').strip("'")
    return default

class ZohoCRMService:
    def __init__(self):
        self.client_id = _clean_env("ZOHO_CLIENT_ID")
        self.client_secret = _clean_env("ZOHO_CLIENT_SECRET")
        self.refresh_token = _clean_env("ZOHO_REFRESH_TOKEN")
        self.api_domain = _clean_env("ZOHO_API_DOMAIN", "https://www.zohoapis.com")
        self.access_token = None

    def _get_access_token(self):
        """Fetch a fresh access token using the refresh token."""
        accounts_url = _clean_env("ZOHO_ACCOUNTS_URL", "https://accounts.zoho.com")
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

    def _format_date(self, dt):
        """Format a datetime object to ISO string for Zoho CRM."""
        if not dt:
            return None
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        return dt.isoformat(timespec='seconds')

    def _first_zoho_result(self, response):
        try:
            data = response.json().get("data") or []
        except ValueError:
            return {}
        return data[0] if data else {}

    def _get_email_lock(self, email: str):
        key = (email or "").strip().lower()
        with _locks_guard:
            if key not in _email_locks:
                _email_locks[key] = threading.RLock()
            return _email_locks[key]

    def _find_shadowed_record_ids(self, email: str, db=None):
        """
        Search local PostgreSQL DB across User, DemoSession, and ZohoFormLead 
        for any existing zoho_record_id or zoho_contact_id associated with this email.
        """
        if not email:
            return None, None
        
        clean_email = email.strip().lower()
        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        try:
            record_id = None
            contact_id = None

            # 1. Check User table
            user = db.query(User).filter(func.lower(User.email) == clean_email).first()
            if user:
                if user.zoho_record_id:
                    record_id = user.zoho_record_id
                if user.zoho_contact_id:
                    contact_id = user.zoho_contact_id

            # 2. Check DemoSession table
            if not record_id or not contact_id:
                demo = db.query(DemoSession).filter(func.lower(DemoSession.email) == clean_email).order_by(desc(DemoSession.created_at)).first()
                if demo:
                    if not record_id and demo.zoho_record_id:
                        record_id = demo.zoho_record_id
                    if not contact_id and demo.zoho_contact_id:
                        contact_id = demo.zoho_contact_id

            # 3. Check ZohoFormLead table
            if not record_id or not contact_id:
                lead = db.query(ZohoFormLead).filter(func.lower(ZohoFormLead.email) == clean_email).order_by(desc(ZohoFormLead.created_at)).first()
                if lead:
                    if not record_id and lead.crm_record_id:
                        record_id = lead.crm_record_id
                    if not contact_id and lead.crm_contact_id:
                        contact_id = lead.crm_contact_id

            return record_id, contact_id
        except Exception as e:
            logger.warning(f"Error finding shadowed record IDs for email {email}: {e}")
            return None, None
        finally:
            if close_db:
                db.close()

    def _propagate_zoho_ids(self, email: str, record_id: str = None, contact_id: str = None, db=None):
        """
        Propagate newly created or updated Zoho Record ID and Contact ID to all
        local DB tables (User, DemoSession, ZohoFormLead) matching the email.
        """
        if not email:
            return
        clean_email = email.strip().lower()
        close_db = False
        if db is None:
            db = SessionLocal()
            close_db = True

        try:
            if record_id:
                db.query(User).filter(func.lower(User.email) == clean_email, (User.zoho_record_id != record_id) | (User.zoho_record_id.is_(None))).update({"zoho_record_id": record_id}, synchronize_session=False)
                db.query(DemoSession).filter(func.lower(DemoSession.email) == clean_email, (DemoSession.zoho_record_id != record_id) | (DemoSession.zoho_record_id.is_(None))).update({"zoho_record_id": record_id}, synchronize_session=False)
                db.query(ZohoFormLead).filter(func.lower(ZohoFormLead.email) == clean_email, (ZohoFormLead.crm_record_id != record_id) | (ZohoFormLead.crm_record_id.is_(None))).update({"crm_record_id": record_id}, synchronize_session=False)

            if contact_id:
                db.query(User).filter(func.lower(User.email) == clean_email, (User.zoho_contact_id != contact_id) | (User.zoho_contact_id.is_(None))).update({"zoho_contact_id": contact_id}, synchronize_session=False)
                db.query(DemoSession).filter(func.lower(DemoSession.email) == clean_email, (DemoSession.zoho_contact_id != contact_id) | (DemoSession.zoho_contact_id.is_(None))).update({"zoho_contact_id": contact_id}, synchronize_session=False)
                db.query(ZohoFormLead).filter(func.lower(ZohoFormLead.email) == clean_email, (ZohoFormLead.crm_contact_id != contact_id) | (ZohoFormLead.crm_contact_id.is_(None))).update({"crm_contact_id": contact_id}, synchronize_session=False)

            db.commit()
        except Exception as e:
            logger.warning(f"Error propagating Zoho IDs for email {email}: {e}")
            if close_db:
                db.rollback()
        finally:
            if close_db:
                db.close()

    def sync_in_background(self, user_id: str):
        """Execute the Zoho sync in a separate thread for a full User."""
        try:
            thread = threading.Thread(
                target=self.upsert_validation_360_record,
                args=(user_id,),
                daemon=True
            )
            thread.start()
            logger.info(f"Zoho background sync started for user {user_id}")
        except Exception as e:
            logger.error(f"Failed to start Zoho background sync for user {user_id}: {e}")

    def sync_demo_session_in_background(self, demo_session_id: str):
        """Execute the Zoho sync in a separate thread for a DemoSession."""
        try:
            thread = threading.Thread(
                target=self.upsert_demo_session_record,
                args=(demo_session_id,),
                daemon=True
            )
            thread.start()
            logger.info(f"Zoho background demo sync started for session {demo_session_id}")
        except Exception as e:
            logger.error(f"Failed to start Zoho background demo sync for session {demo_session_id}: {e}")

    def upsert_contact(self, user_id: str):
        """Ensure a standard Contact exists in Zoho CRM for the given User."""
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.id == uuid.UUID(user_id)).first()
            if not user:
                return None

            email_lock = self._get_email_lock(user.email)
            with email_lock:
                data = self._gather_contact_data(user)
                if not self.access_token:
                    self._get_access_token()
                    
                headers = {
                    "Authorization": f"Zoho-oauthtoken {self.access_token}",
                    "Content-Type": "application/json"
                }

                if not user.zoho_contact_id:
                    _, shadow_contact_id = self._find_shadowed_record_ids(user.email, db)
                    if shadow_contact_id:
                        user.zoho_contact_id = shadow_contact_id
                        db.commit()

                if not user.zoho_contact_id:
                    search_url = f"{self.api_domain}/crm/v2/Contacts/search"
                    search_params = {"criteria": f"(Email:equals:{user.email})"}
                    try:
                        search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 401:
                            if self._get_access_token():
                                headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                                search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 200:
                            search_data = search_res.json()
                            if search_data.get("data"):
                                user.zoho_contact_id = search_data["data"][0]["id"]
                                db.commit()
                    except Exception as e:
                        logger.warning(f"Error searching contact: {e}")

                if user.zoho_contact_id:
                    data["id"] = user.zoho_contact_id

                # Upsert Contact
                url = f"{self.api_domain}/crm/v2/Contacts/upsert"
                payload = {"data": [data], "duplicate_check_fields": ["Email"]}
                res = requests.post(url, headers=headers, json=payload)
                
                if res.status_code in [200, 201, 202]:
                    resp_json = res.json()
                    if resp_json.get("data") and resp_json["data"][0].get("details"):
                        new_id = resp_json["data"][0]["details"].get("id")
                        if new_id:
                            user.zoho_contact_id = new_id
                            db.commit()
                            self._propagate_zoho_ids(user.email, contact_id=new_id, db=db)
                    return user.zoho_contact_id
                return None
        finally:
            db.close()

    def upsert_demo_contact(self, demo_session_id: str):
        """Ensure a standard Contact exists in Zoho CRM for the given DemoSession."""
        db = SessionLocal()
        try:
            demo = db.query(DemoSession).filter(DemoSession.id == uuid.UUID(demo_session_id)).first()
            if not demo:
                return None

            email_lock = self._get_email_lock(demo.email)
            with email_lock:
                data = self._gather_demo_contact_data(demo)
                if not self.access_token:
                    self._get_access_token()
                    
                headers = {
                    "Authorization": f"Zoho-oauthtoken {self.access_token}",
                    "Content-Type": "application/json"
                }

                if not demo.zoho_contact_id:
                    _, shadow_contact_id = self._find_shadowed_record_ids(demo.email, db)
                    if shadow_contact_id:
                        demo.zoho_contact_id = shadow_contact_id
                        db.commit()

                if not demo.zoho_contact_id:
                    search_url = f"{self.api_domain}/crm/v2/Contacts/search"
                    search_params = {"criteria": f"(Email:equals:{demo.email})"}
                    try:
                        search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 401:
                            if self._get_access_token():
                                headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                                search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 200:
                            search_data = search_res.json()
                            if search_data.get("data"):
                                demo.zoho_contact_id = search_data["data"][0]["id"]
                                db.commit()
                    except Exception as e:
                        logger.warning(f"Error searching demo contact: {e}")

                if demo.zoho_contact_id:
                    data["id"] = demo.zoho_contact_id

                url = f"{self.api_domain}/crm/v2/Contacts/upsert"
                payload = {"data": [data], "duplicate_check_fields": ["Email"]}
                res = requests.post(url, headers=headers, json=payload)
                
                if res.status_code in [200, 201, 202]:
                    resp_json = res.json()
                    if resp_json.get("data") and resp_json["data"][0].get("details"):
                        new_id = resp_json["data"][0]["details"].get("id")
                        if new_id:
                            demo.zoho_contact_id = new_id
                            db.commit()
                            self._propagate_zoho_ids(demo.email, contact_id=new_id, db=db)
                    return demo.zoho_contact_id
                return None
        finally:
            db.close()

    def upsert_demo_session_record(self, demo_session_id: str):
        """Synchronizes a DemoSession lead to Zoho CRM Validation_360 module."""
        db = SessionLocal()
        try:
            demo = db.query(DemoSession).filter(DemoSession.id == uuid.UUID(demo_session_id)).first()
            if not demo:
                logger.error(f"Demo session {demo_session_id} not found for Zoho sync")
                return False

            if not demo.email:
                logger.warning(f"Demo session {demo_session_id} has no email address; skipping Zoho CRM sync.")
                return False

            email_lock = self._get_email_lock(demo.email)
            with email_lock:
                # --- LINK TO CONTACT ---
                contact_id = self.upsert_demo_contact(demo_session_id)
                demo = db.query(DemoSession).filter(DemoSession.id == uuid.UUID(demo_session_id)).first()
                
                data = self._gather_demo_session_data(demo_session_id)
                if not data:
                    return False

                if contact_id:
                    data["Related_Contact"] = contact_id

                if not self.access_token:
                    self._get_access_token()
                    
                headers = {
                    "Authorization": f"Zoho-oauthtoken {self.access_token}",
                    "Content-Type": "application/json"
                }

                # --- ID SHADOWING & DEDUPLICATION ---
                # Check local DB cross-table shadowing
                shadow_record_id, _ = self._find_shadowed_record_ids(demo.email, db)
                if shadow_record_id and not demo.zoho_record_id:
                    demo.zoho_record_id = shadow_record_id
                    db.commit()

                # 1. Use the shadowed ID if we have it locally
                if demo.zoho_record_id:
                    data["id"] = demo.zoho_record_id
                    logger.info(f"Using shadowed Zoho record ID {demo.zoho_record_id} for demo session {demo_session_id}")
                else:
                    # 2. Fallback: Search by Email if no ID shadowed yet
                    search_url = f"{self.api_domain}/crm/v2/Validation_360/search"
                    search_params = {"criteria": f"(Email:equals:{data['Email']})"}
                    
                    try:
                        search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 401:
                            if self._get_access_token():
                                headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                                search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 200:
                            search_data = search_res.json()
                            if search_data.get("data") and len(search_data["data"]) > 0:
                                records = search_data["data"]
                                records.sort(key=lambda x: x.get("id", ""))
                                
                                existing_id = records[0]["id"]
                                data["id"] = existing_id
                                demo.zoho_record_id = existing_id
                                db.commit()
                                logger.info(f"Found existing Zoho record {existing_id} for demo email {data['Email']} via search")
                                
                                if len(records) > 1:
                                    duplicate_ids = [r["id"] for r in records[1:]]
                                    delete_url = f"{self.api_domain}/crm/v2/Validation_360?ids={','.join(duplicate_ids)}"
                                    requests.delete(delete_url, headers=headers)
                                    logger.info(f"Deleted duplicate Validation_360 records in Zoho: {duplicate_ids}")
                    except Exception as e:
                        logger.warning(f"Error deduplicating demo record: {e}")

                # --- UPSERT ---
                url = f"{self.api_domain}/crm/v2/Validation_360/upsert"
                payload = {
                    "data": [data],
                    "duplicate_check_fields": ["Email"]
                }

                res = requests.post(url, headers=headers, json=payload)
                if res.status_code == 401:
                    if self._get_access_token():
                        headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                        res = requests.post(url, headers=headers, json=payload)

                result = self._first_zoho_result(res)
                if (
                    res.status_code in [200, 201, 202]
                    and result.get("code") == "INVALID_DATA"
                    and "id" in (result.get("message") or "").lower()
                    and data.get("id")
                ):
                    logger.warning(f"Zoho demo record ID {data['id']} is invalid for session {demo_session_id}; retrying without shadowed ID")
                    data.pop("id", None)
                    demo.zoho_record_id = None
                    db.commit()
                    payload = {
                        "data": [data],
                        "duplicate_check_fields": ["Email"]
                    }
                    res = requests.post(url, headers=headers, json=payload)
                    result = self._first_zoho_result(res)

                if res.status_code in [200, 201, 202] and result.get("status") == "success":
                    resp_json = res.json()
                    logger.info(f"Zoho demo sync successful for session {demo_session_id}")
                    
                    # PERSIST NEWLY CREATED ID (ID SHADOWING & PROPAGATION)
                    if result.get("details"):
                        new_id = result["details"].get("id")
                        if new_id:
                            demo.zoho_record_id = new_id
                            db.commit()
                            self._propagate_zoho_ids(demo.email, record_id=new_id, contact_id=contact_id, db=db)
                            logger.info(f"Shadowed and propagated new Zoho Record ID {new_id} for demo session {demo_session_id}")

                    self._log_sync_attempt(None, "Validation_360", "demo_upsert", "SUCCESS", data, resp_json)
                    return True
                else:
                    logger.error(f"Zoho demo sync failed for session {demo_session_id}: {res.text}")
                    self._log_sync_attempt(None, "Validation_360", "demo_upsert", "FAILED", data, res.json() if res.status_code != 404 else {"error": "Not Found"}, error_message=res.text)
                    return False
                
        except Exception as e:
            logger.error(f"Unexpected error in upsert_demo_session_record: {e}")
            return False
        finally:
            db.close()

    def upsert_validation_360_record(self, user_id: str):
        """Aggregate data for a user and push it to the Validation_360 module."""
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.id == uuid.UUID(user_id)).first()
            if not user:
                logger.error(f"User {user_id} not found for Zoho sync.")
                return False

            email_lock = self._get_email_lock(user.email)
            with email_lock:
                contact_id = self.upsert_contact(user_id)
                
                data = self._gather_user_data(user_id)
                if not data:
                    logger.error(f"No data gathered for user {user_id}. Skipping Zoho sync.")
                    return False

                if contact_id:
                    data["Related_Contact"] = contact_id

                if not self.access_token:
                    self._get_access_token()
                    
                headers = {
                    "Authorization": f"Zoho-oauthtoken {self.access_token}",
                    "Content-Type": "application/json"
                }

                # --- ID SHADOWING & DEDUPLICATION ---
                shadow_record_id, _ = self._find_shadowed_record_ids(user.email, db)
                if shadow_record_id and not user.zoho_record_id:
                    user.zoho_record_id = shadow_record_id
                    db.commit()

                # 1. Use the shadowed ID if we have it locally
                if user.zoho_record_id:
                    data["id"] = user.zoho_record_id
                    logger.info(f"Using shadowed Zoho record ID {user.zoho_record_id} for user {user_id}")
                else:
                    # 2. Fallback: Search by Email if no ID shadowed yet
                    search_url = f"{self.api_domain}/crm/v2/Validation_360/search"
                    search_params = {"criteria": f"(Email:equals:{data['Email']})"}
                    
                    try:
                        search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 401:
                            if self._get_access_token():
                                headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                                search_res = requests.get(search_url, headers=headers, params=search_params)
                        if search_res.status_code == 200:
                            search_data = search_res.json()
                            if search_data.get("data") and len(search_data["data"]) > 0:
                                records = search_data["data"]
                                records.sort(key=lambda x: x.get("id", ""))
                                
                                existing_id = records[0]["id"]
                                data["id"] = existing_id
                                user.zoho_record_id = existing_id
                                db.commit()
                                logger.info(f"Found existing Zoho record {existing_id} for user email {data['Email']} via search")
                                
                                if len(records) > 1:
                                    duplicate_ids = [r["id"] for r in records[1:]]
                                    delete_url = f"{self.api_domain}/crm/v2/Validation_360?ids={','.join(duplicate_ids)}"
                                    requests.delete(delete_url, headers=headers)
                                    logger.info(f"Deleted duplicate Validation_360 records in Zoho: {duplicate_ids}")
                    except Exception as e:
                        logger.warning(f"Error deduplicating user record: {e}")

                url = f"{self.api_domain}/crm/v2/Validation_360/upsert"
                payload = {
                    "data": [data],
                    "duplicate_check_fields": ["Email"]
                }

                res = requests.post(url, headers=headers, json=payload)
                if res.status_code == 401:
                    if self._get_access_token():
                        headers["Authorization"] = f"Zoho-oauthtoken {self.access_token}"
                        res = requests.post(url, headers=headers, json=payload)

                result = self._first_zoho_result(res)
                if (
                    res.status_code in [200, 201, 202]
                    and result.get("code") == "INVALID_DATA"
                    and "id" in (result.get("message") or "").lower()
                    and data.get("id")
                ):
                    logger.warning(f"Zoho record ID {data['id']} is invalid for user {user_id}; retrying without shadowed ID")
                    data.pop("id", None)
                    user.zoho_record_id = None
                    db.commit()
                    payload = {
                        "data": [data],
                        "duplicate_check_fields": ["Email"]
                    }
                    res = requests.post(url, headers=headers, json=payload)
                    result = self._first_zoho_result(res)

                if res.status_code in [200, 201, 202] and result.get("status") == "success":
                    resp_json = res.json()
                    logger.info(f"Zoho sync successful for user {user_id}")
                    
                    if result.get("details"):
                        new_id = result["details"].get("id")
                        if new_id:
                            user.zoho_record_id = new_id
                            db.commit()
                            self._propagate_zoho_ids(user.email, record_id=new_id, contact_id=contact_id, db=db)
                            logger.info(f"Shadowed and propagated new Zoho Record ID {new_id} for user {user_id}")

                    self._log_sync_attempt(user_id, "Validation_360", "upsert", "SUCCESS", data, resp_json)
                    return True
                else:
                    logger.error(f"Zoho sync failed for user {user_id}. Status: {res.status_code}, Response: {res.text}")
                    self._log_sync_attempt(user_id, "Validation_360", "upsert", "FAILED", data, res.json() if res.status_code != 404 else {"error": "Not Found"}, error_message=res.text)
                    return False
                
        except Exception as e:
            logger.error(f"Unexpected error in upsert_validation_360_record: {e}")
            return False
        finally:
            db.close()


    def _log_sync_attempt(self, user_id, module, action, status, payload, response, error_message=None):
        """Record a Zoho sync attempt in the local audit log with detailed field mapping."""
        db = SessionLocal()
        try:
            # Create the log object with common fields
            log = ZohoSyncLog(
                user_id=uuid.UUID(user_id) if user_id else None,
                module_name=module,
                action=action,
                status=status,
                request_payload=payload,
                response_data=response,
                error_message=error_message
            )

            # Map individual fields from payload if available
            if payload:
                log.email = payload.get("Email")
                log.external_user_id = payload.get("External_User_ID")
                log.full_name = payload.get("Name")
                
                # Section A - Identity
                log.first_name = payload.get("First_Name")
                log.last_name = payload.get("Last_Name")
                log.phone = payload.get("Phone")
                log.lead_source = payload.get("Lead_Source")
                log.account_status = payload.get("Current_Stage")
                log.signup_at = payload.get("Signup_At")
                log.organization = payload.get("Company_Name")
                
                # Section B - Demo
                log.demo_taken = payload.get("Demo_Taken")
                log.demo_date = payload.get("Demo_Date")
                log.demo_status = payload.get("Demo_Status")
                log.demo_terms_accepted = payload.get("Demo_Terms_Accepted")
                log.demo_converted = payload.get("Demo_Converted")
                
                # Section C - Subscription
                log.current_stage = payload.get("Current_Stage")
                log.subscription_status = payload.get("Subscription_Status")
                log.plan_name = payload.get("Plan_Name")
                log.plan_interval = payload.get("Plan_Interval")
                log.subscription_start_date = payload.get("Subscription_Start_Date")
                log.subscription_renewal_date = payload.get("Subscription_Renewal_Date")
                log.subscription_cancelled = payload.get("Subscription_Cancelled")
                log.subscription_cancellation_date = payload.get("Subscription_Cancellation_Date")
                log.subscription_end_date = payload.get("Subscription_End_Date")
                log.stripe_customer_id = payload.get("Stripe_Customer_ID")
                log.stripe_subscription_id = payload.get("Stripe_Subscription_ID")
                
                # Section D - Credits & Usage
                log.available_credits = payload.get("Available_Credits")
                log.total_credits_purchased = payload.get("Total_Credits_Purchased")
                log.total_subscription_credits_purchased = payload.get("Total_Subscription_credits_Purchased")
                log.credits_used_lifetime = payload.get("Credits_Used_Lifetime")
                log.credit_type = payload.get("Credit_Type")
                log.credit_reset_date = payload.get("Credit_Reset_Date")
                log.credit_end_date = payload.get("Credit_End_Date")
                log.topup_count = payload.get("Topup_Count")
                log.total_topup_spend = payload.get("Total_Topup_Spend")
                log.total_validations_run = payload.get("Total_Validations_Run")
                log.total_documents_uploaded = payload.get("Total_Documents_Uploaded")
                log.last_validation_date = payload.get("Last_Validation_Date")
                
                # Section E - Activity
                log.last_login_date = payload.get("Last_Login_Date")
                log.last_active_date = payload.get("Last_Active_Date")
                log.lead_stage = payload.get("Validation360_Lead_Stage")

                # Section F - Payments
                log.total_payments_made = payload.get("Total_Payments_Made")
                log.last_payment_date = payload.get("Last_Payment_Date")
                log.last_payment_amount_aud = payload.get("Last_Payment_Amount_AUD")
                log.payment_method = payload.get("Payment_Method")
                log.has_refund = payload.get("Has_Refund")
                log.refund_amount = payload.get("Refund_Amount")

                # Section G - Coupons & Discounts
                log.last_redeemed_coupon = payload.get("Last_Redeemed_Coupon_Code")
                log.last_coupon_discount_amount = payload.get("Last_Coupon_Discount_Amount")
                log.coupon_redeemed_at = payload.get("Coupon_Redeemed_At")
                log.total_coupon_redemptions_count = payload.get("Total_Coupon_Redemptions_Count")
                log.total_coupon_discount_savings = payload.get("Total_Coupon_Discount_Savings")
                log.has_used_coupon = payload.get("Has_Used_Coupon")
                log.last_discount_type = payload.get("Last_Discount_Type")
                log.first_redeemed_coupon = payload.get("First_Redeemed_Coupon_Code")
                log.first_coupon_redeemed_at = payload.get("First_Coupon_Redeemed_At")
                log.is_promo_user = payload.get("Is_Promo_User")
                log.promo_redemption_status = payload.get("Promo_Redemption_Status")

                # Section H - Report Ratings & Reviews
                log.latest_rating = payload.get("Latest_Rating")
                log.latest_review_text = payload.get("Latest_Review_Feedback")
                log.average_rating = payload.get("Average_Rating")
                log.total_reviews_count = payload.get("Total_Reviews_Count")

            db.add(log)
            db.commit()
        except Exception as e:
            logger.error(f"Failed to save detailed ZohoSyncLog: {e}")
        finally:
            db.close()

    def _gather_demo_session_data(self, demo_session_id: str):
        """Gather data from a DemoSession for the Validation_360 module layout."""
        db = SessionLocal()
        try:
            demo = db.query(DemoSession).filter(DemoSession.id == uuid.UUID(demo_session_id)).first()
            if not demo:
                logger.error(f"Demo session {demo_session_id} not found for Zoho sync")
                return None

            prefix = demo.email.split('@')[0] if demo.email else "Demo"
            full_name = f"{prefix} (demo user)"
            demo_taken = bool(demo.trainer_guide_path) or demo.status in [
                'demo_processing', 'demo_done', 'upgraded', 'full_processing', 'completed', 'converted'
            ]
            
            zoho_data = {
                "External_User_ID": str(demo.id),
                "Email": demo.email,
                "Name": full_name,
                "Current_Stage": "ACTIVE",
                "First_Name": prefix,
                "Last_Name": "(demo user)",
                "Phone": None,
                "Lead_Source": "wordpress website" if demo.origin_source in ["wp", "wordpress", None] else demo.origin_source,
                "Signup_At": self._format_date(demo.created_at),
                "UTM_Source": demo.utm_source,
                "UTM_Medium": demo.utm_medium,
                "UTM_Campaign": demo.utm_campaign,
                "UTM_Content": demo.utm_content,
                "UTM_Term": demo.utm_term,
                "Validation360_Lead_Stage": (
                    "Signup - User registered on app" if (demo.is_registered or demo.status == 'converted') else
                    "Demo - Demo used" if (demo.status == 'demo_done' or demo_taken) else 
                    "Lead - Website visit"
                ),
                
                # Section C - Demo Journey
                "Demo_Taken": demo_taken,
                "Demo_Status": "demo completed" if demo.status == 'demo_done' else ("not started" if not demo_taken else demo.status),
                "Demo_Date": self._format_date(demo.created_at) if demo_taken else None,
                "Demo_Terms_Accepted": demo.accept_terms,
                "Demo_Converted": bool(demo.is_registered),

                # Section D - Report Reviews
                "Latest_Rating": (
                    db.query(ReportReview.rating)
                    .filter(ReportReview.demo_session_id == demo.id)
                    .order_by(desc(ReportReview.created_at))
                    .scalar()
                ),
                "Latest_Review_Feedback": (
                    db.query(ReportReview.review_text)
                    .filter(ReportReview.demo_session_id == demo.id)
                    .order_by(desc(ReportReview.created_at))
                    .scalar()
                ),
                "Average_Rating": (
                    float(db.query(func.avg(ReportReview.rating))
                    .filter(ReportReview.demo_session_id == demo.id)
                    .scalar()) if db.query(func.count(ReportReview.id))
                    .filter(ReportReview.demo_session_id == demo.id).scalar() > 0 else None
                ),
                "Total_Reviews_Count": (
                    db.query(func.count(ReportReview.id))
                    .filter(ReportReview.demo_session_id == demo.id)
                    .scalar() or 0
                )
            }

            return {k: v for k, v in zoho_data.items() if v is not None}
        finally:
            db.close()

    def _gather_contact_data(self, user):
        """Gather core identity data for the Contacts module."""
        first = user.first_name or ""
        last = user.last_name or user.email.split('@')[0]
        db = SessionLocal()
        try:
            demo_session = db.query(DemoSession).filter(
                func.lower(DemoSession.email) == user.email.lower()
            ).order_by(desc(DemoSession.created_at)).first()
            form_lead = db.query(ZohoFormLead).filter(
                func.lower(ZohoFormLead.email) == user.email.lower()
            ).order_by(desc(ZohoFormLead.created_at)).first()

            utm_source = user.utm_source or (demo_session.utm_source if demo_session else None) or (form_lead.utm_source if form_lead else None)
            utm_medium = user.utm_medium or (demo_session.utm_medium if demo_session else None) or (form_lead.utm_medium if form_lead else None)
            utm_campaign = user.utm_campaign or (demo_session.utm_campaign if demo_session else None) or (form_lead.utm_campaign if form_lead else None)
            utm_content = user.utm_content or (demo_session.utm_content if demo_session else None) or (form_lead.utm_content if form_lead else None)
            utm_term = user.utm_term or (demo_session.utm_term if demo_session else None) or (form_lead.utm_term if form_lead else None)
        finally:
            db.close()

        return {
            "First_Name": first,
            "Last_Name": f"{last} (app user)".strip(),
            "Email": user.email,
            "Phone": user.phone,
            "Lead_Source": "wordpress website" if user.origin_source in ["wp", "wordpress", None] else user.origin_source,
            "Validation360_Signup_Date": self._format_date(user.created_at),
            "Company_Name": user.organization.name if user.organization else None,
            "utm_source": utm_source,
            "utm_medium": utm_medium,
            "utm_campaign": utm_campaign,
            "utm_content": utm_content,
            "utm_term": utm_term
        }

    def _gather_demo_contact_data(self, demo):
        """Gather core identity data for a DemoSession Contact."""
        prefix = demo.email.split('@')[0] if demo.email else "Demo"
        return {
            "First_Name": prefix,
            "Last_Name": "(demo user)",
            "Email": demo.email,
            "Lead_Source": "wordpress website" if demo.origin_source in ["wp", "wordpress", None] else demo.origin_source or "Demo",
            "Validation360_Signup_Date": self._format_date(demo.created_at),
            "Company_Name": None,  # DemoSession currently does not capture company name
            "utm_source": demo.utm_source,
            "utm_medium": demo.utm_medium,
            "utm_campaign": demo.utm_campaign,
            "utm_content": demo.utm_content,
            "utm_term": demo.utm_term
        }

    def _gather_user_data(self, user_id: str):
        """Gather all necessary metrics for the Validation_360 module layout."""
        db = SessionLocal()
        try:
            user = db.query(User).filter(User.id == uuid.UUID(user_id)).first()
            if not user:
                return None

            wallet = db.query(CreditWallet).filter(CreditWallet.client_id == user.id).first()
            sub = db.query(Subscription).filter(Subscription.user_id == user.id, Subscription.status == 'active').first()

            from database.models import DemoSession
            demo_session = db.query(DemoSession).filter(DemoSession.email == user.email).order_by(desc(DemoSession.created_at)).first()
            form_lead = db.query(ZohoFormLead).filter(
                func.lower(ZohoFormLead.email) == user.email.lower()
            ).order_by(desc(ZohoFormLead.created_at)).first()
            utm_source = user.utm_source or (demo_session.utm_source if demo_session else None) or (form_lead.utm_source if form_lead else None)
            utm_medium = user.utm_medium or (demo_session.utm_medium if demo_session else None) or (form_lead.utm_medium if form_lead else None)
            utm_campaign = user.utm_campaign or (demo_session.utm_campaign if demo_session else None) or (form_lead.utm_campaign if form_lead else None)
            utm_content = user.utm_content or (demo_session.utm_content if demo_session else None) or (form_lead.utm_content if form_lead else None)
            utm_term = user.utm_term or (demo_session.utm_term if demo_session else None) or (form_lead.utm_term if form_lead else None)
            
            total_validations = db.query(func.count(ValidationJob.id)).filter(ValidationJob.client_id == user.id, ValidationJob.status == 'SUCCESS').scalar() or 0
            total_docs = db.query(func.count(Document.id)).filter(Document.uploaded_by == user.id).scalar() or 0
            
            # Last validation date
            last_validation = db.query(ValidationJob.completed_at).filter(ValidationJob.client_id == user.id, ValidationJob.status == 'SUCCESS').order_by(desc(ValidationJob.completed_at)).first()
            
            # Payment history
            total_payments = db.query(func.count(PaymentTransaction.id)).filter(PaymentTransaction.user_id == user.id, PaymentTransaction.status == 'completed').scalar() or 0
            last_payment = db.query(PaymentTransaction).filter(PaymentTransaction.user_id == user.id, PaymentTransaction.status == 'completed').order_by(desc(PaymentTransaction.completed_at)).first()
            
            from database.models import CreditLedger

            from database.models import StripePrice
            topup_stats = db.query(
                func.count(PaymentTransaction.id).label('count'),
                func.sum(PaymentTransaction.amount_total).label('total')
            ).outerjoin(
                StripePrice, 
                PaymentTransaction.package_id == StripePrice.stripe_price_id
            ).filter(
                PaymentTransaction.user_id == user.id,
                PaymentTransaction.status == 'completed',
                (StripePrice.billing_interval == None)
            ).first()
            
            has_sub_credits = db.query(CreditLedger).filter(CreditLedger.client_id == user.id, CreditLedger.credit_type == 'subscription').first() is not None
            has_topup_credits = db.query(CreditLedger).filter(CreditLedger.client_id == user.id, CreditLedger.credit_type == 'one_off').first() is not None

            credit_type = "None"
            if has_sub_credits and has_topup_credits:
                credit_type = "subscription and one off"
            elif has_sub_credits:
                credit_type = "subscription"
            elif has_topup_credits:
                credit_type = "one off"

            if user.status == 'inactive':
                account_status = "INACTIVE"
            else:
                account_status = "ACTIVE"

            last_token = db.query(UserToken.last_activity_at).filter(UserToken.user_id == user.id).order_by(desc(UserToken.last_activity_at)).first()

            refund_stats = db.query(
                func.count(PaymentRefund.id).label('count'),
                func.sum(PaymentRefund.amount_refunded).label('total')
            ).filter(
                PaymentRefund.user_id == user.id,
                PaymentRefund.status == 'succeeded'
            ).first()

            has_refund = (refund_stats.count or 0) > 0
            total_refund_amount = (refund_stats.total or 0)

            # Coupon Redemptions
            coupon_stats = db.query(
                func.count(CouponRedemption.id).label('count'),
                func.sum(CouponRedemption.amount_saved).label('total_saved')
            ).filter(CouponRedemption.user_id == user.id).first()

            last_coupon = db.query(CouponRedemption).filter(
                CouponRedemption.user_id == user.id
            ).order_by(desc(CouponRedemption.redeemed_at)).first()

            first_coupon = db.query(CouponRedemption).filter(
                CouponRedemption.user_id == user.id
            ).order_by(CouponRedemption.redeemed_at).first()

            total_coupon_count = (coupon_stats.count or 0) if coupon_stats else 0
            total_coupon_savings = ((coupon_stats.total_saved or 0) / 100.0) if coupon_stats and coupon_stats.total_saved else 0.0
            has_used_coupon = total_coupon_count > 0

            first = user.first_name or ""
            last = user.last_name or user.email.split('@')[0]
            full_name = f"{first} {last}".strip() + " (app user)"

            zoho_data = {
                "External_User_ID": str(user.id),
                "Email": user.email,
                "Name": full_name,
                "First_Name": first,
                "Last_Name": f"{last} (app user)".strip(),
                "Phone": user.phone,
                
                # Section A — Identity & Profile
                "Lead_Source": "wordpress website" if user.origin_source in ["wp", "wordpress", None] else user.origin_source,
                "Signup_At": self._format_date(user.created_at),
                "Company_Name": user.organization.name if user.organization else None,
                "UTM_Source": utm_source,
                "UTM_Medium": utm_medium,
                "UTM_Campaign": utm_campaign,
                "UTM_Content": utm_content,
                "UTM_Term": utm_term,

                # Section B — Lifecycle Tracking (UPDATED)
                "Current_Stage": account_status,
                "Validation360_Lead_Stage": (
                    "Purchased both Credits and Subscription" if (sub and sub.status == 'active' and has_topup_credits) else
                    "Purchased Subscription - subscribed to monthly/yearly" if (sub and sub.status == 'active') else
                    "Purchased Credits - one-off/bundle credit purchased" if has_topup_credits else
                    "Signup - User registered on app"
                ),

                # Section C — Demo Journey
                # Only populate demo fields if a demo session actually exists
                "Demo_Taken": bool(demo_session and (demo_session.trainer_guide_path or demo_session.status in ['demo_processing', 'demo_done', 'upgraded', 'full_processing', 'completed', 'converted'])),
                "Demo_Status": ("demo completed" if demo_session.status == 'demo_done' else demo_session.status) if demo_session else None,
                "Demo_Date": self._format_date(demo_session.created_at) if demo_session else None,
                "Demo_Terms_Accepted": user.accept_terms if demo_session else None,
                "Demo_Converted": True if demo_session else False,

                # Section D — Subscription & Billing
                "Subscription_Status": sub.status if sub else "inactive",
                "Plan_Name": sub.price.product.name if (sub and sub.price and sub.price.product) else "One-off / No Active Plan",
                "Plan_Interval": ({"month": "Monthly", "year": "Annually"}.get(wallet.plan_interval)) if wallet else None,
                "Subscription_Start_Date": self._format_date(sub.current_period_start) if sub else None,
                "Subscription_Renewal_Date": self._format_date(sub.current_period_end) if sub else None,
                "Subscription_Cancelled": sub.cancel_at_period_end if sub else False,
                "Subscription_Cancellation_Date": self._format_date(sub.cancelled_at) if sub else None,
                "Stripe_Customer_ID": user.stripe_customer_id,
                "Stripe_Subscription_ID": user.stripe_subscription_id,
                "Subscription_End_Date": self._format_date(sub.current_period_end if sub else wallet.subscription_end_date) if (sub or wallet) else None,

                # Section E — Credits & Usage (UPDATED)
                "Available_Credits": wallet.available_credits if wallet else 0,
                "Total_Credits_Purchased": wallet.total_credits if wallet else 0,
                "Total_Subscription_credits_Purchased": db.query(func.sum(CreditLedger.amount)).filter(
                    CreditLedger.client_id == user.id,
                    CreditLedger.credit_type == 'subscription',
                    CreditLedger.entry_type == 'CREDIT'
                ).scalar() or 0,
                "Credits_Used_Lifetime": wallet.used_credits if wallet else 0,
                "Credit_Type": credit_type,
                "Credit_Reset_Date": self._format_date(wallet.next_credit_reset_date) if wallet else None,
                "Credit_End_Date": self._format_date(sub.current_period_end) if sub and sub.current_period_end else None,
                
                # Section F — Payments & Topups
                "Topup_Count": db.query(func.sum(CreditLedger.amount)).filter(
                    CreditLedger.client_id == user.id,
                    CreditLedger.credit_type == 'one_off',
                    CreditLedger.entry_type == 'CREDIT'
                ).scalar() or 0,
                "Total_Topup_Spend": (topup_stats.total / 100.0) if topup_stats.total else 0.0,

                # Section G — Engagement & Activity
                "Last_Login_Date": self._format_date(last_token[0]) if last_token else None,
                "Last_Active_Date": self._format_date(last_token[0]) if last_token else None,
                "Last_Validation_Date": self._format_date(last_validation[0]) if last_validation else None,
                "Total_Validations_Run": total_validations,
                "Total_Documents_Uploaded": total_docs,

                # Section G — Payment Summary
                "Total_Payments_Made": total_payments,
                "Last_Payment_Date": self._format_date(last_payment.completed_at) if last_payment else None,
                "Last_Payment_Amount_AUD": (last_payment.amount_total / 100.0) if last_payment else 0.0,
                "Payment_Method": last_payment.stripe_payment_method_type if last_payment else None,
                "Has_Refund": has_refund,
                "Refund_Amount": (total_refund_amount / 100.0),

                # Section H — Coupon Redemptions
                "Last_Redeemed_Coupon_Code": last_coupon.coupon_code if last_coupon else None,
                "Last_Coupon_Discount_Amount": (last_coupon.amount_saved / 100.0) if last_coupon else 0.0,
                "Coupon_Redeemed_At": self._format_date(last_coupon.redeemed_at) if last_coupon else None,
                "Total_Coupon_Redemptions_Count": total_coupon_count,
                "Total_Coupon_Discount_Savings": total_coupon_savings,
                "Has_Used_Coupon": has_used_coupon,
                "Last_Discount_Type": last_coupon.discount_type if last_coupon else None,
                "First_Redeemed_Coupon_Code": first_coupon.coupon_code if first_coupon else None,
                "First_Coupon_Redeemed_At": self._format_date(first_coupon.redeemed_at) if first_coupon else None,

                # Section I — Promo User Flag & Status
                "Is_Promo_User": bool(user.is_promo_user) or bool(form_lead),
                "Promo_Redemption_Status": "Redeemed" if has_used_coupon else ("Form Submitted (Unredeemed)" if (bool(user.is_promo_user) or bool(form_lead)) else "No Promo"),

                # Section J — Report Ratings & Reviews
                "Latest_Rating": (
                    db.query(ReportReview.rating)
                    .filter(ReportReview.user_id == user.id)
                    .order_by(desc(ReportReview.created_at))
                    .scalar()
                ),
                "Latest_Review_Feedback": (
                    db.query(ReportReview.review_text)
                    .filter(ReportReview.user_id == user.id)
                    .order_by(desc(ReportReview.created_at))
                    .scalar()
                ),
                "Average_Rating": (
                    float(db.query(func.avg(ReportReview.rating))
                    .filter(ReportReview.user_id == user.id)
                    .scalar()) if db.query(func.count(ReportReview.id))
                    .filter(ReportReview.user_id == user.id).scalar() > 0 else None
                ),
                "Total_Reviews_Count": (
                    db.query(func.count(ReportReview.id))
                    .filter(ReportReview.user_id == user.id)
                    .scalar() or 0
                )
            }


            # Optional: Clean up None values if Zoho doesn't like them
            return {k: v for k, v in zoho_data.items() if v is not None}

        finally:
            db.close()
