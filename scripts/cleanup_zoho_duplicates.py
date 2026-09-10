"""
Zoho CRM Duplicate Cleanup Utility
==================================
Scans Zoho CRM Validation_360 module for any duplicate records sharing the same email address.
Merges/deletes duplicate records in Zoho CRM, leaving only the primary record (oldest ID),
and updates local PostgreSQL tables (User, DemoSession, ZohoFormLead) to use the primary record ID.

Usage:
    python scripts/cleanup_zoho_duplicates.py
"""

import sys
import os
import logging
import requests

sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))
from dotenv import load_dotenv
load_dotenv()

from database.engine import SessionLocal
from database.models import User, DemoSession, ZohoFormLead
from crm_integration.zoho_service import ZohoCRMService
from sqlalchemy import func

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("zoho_cleanup")


def cleanup_duplicates():
    logger.info("Starting Zoho CRM Validation_360 duplicate cleanup...")
    zoho = ZohoCRMService()
    token = zoho._get_access_token()
    if not token:
        logger.error("Failed to authenticate with Zoho CRM. Check OAuth env vars.")
        return

    headers = {
        "Authorization": f"Zoho-oauthtoken {token}",
        "Content-Type": "application/json"
    }

    db = SessionLocal()
    try:
        # Collect all unique emails from User, DemoSession, ZohoFormLead
        user_emails = [u.email.lower().strip() for u in db.query(User.email).filter(User.email.isnot(None)).all()]
        demo_emails = [d.email.lower().strip() for d in db.query(DemoSession.email).filter(DemoSession.email.isnot(None)).all()]
        lead_emails = [l.email.lower().strip() for l in db.query(ZohoFormLead.email).filter(ZohoFormLead.email.isnot(None)).all()]

        all_emails = sorted(list(set(user_emails + demo_emails + lead_emails)))
        logger.info(f"Checking {len(all_emails)} unique email addresses for duplicates in Zoho CRM...")

        duplicates_found = 0
        duplicates_removed = 0

        for email in all_emails:
            search_url = f"{zoho.api_domain}/crm/v2/Validation_360/search"
            search_params = {"criteria": f"(Email:equals:{email})"}
            try:
                res = requests.get(search_url, headers=headers, params=search_params)
                if res.status_code == 200:
                    data = res.json()
                    records = data.get("data") or []
                    if len(records) > 1:
                        duplicates_found += (len(records) - 1)
                        records.sort(key=lambda x: x.get("id", ""))
                        primary_id = records[0]["id"]
                        duplicate_ids = [r["id"] for r in records[1:]]

                        logger.info(f"Email '{email}': Found {len(records)} records in Zoho CRM. Keeping {primary_id}, deleting duplicates: {duplicate_ids}")

                        # Delete duplicates in Zoho CRM
                        delete_url = f"{zoho.api_domain}/crm/v2/Validation_360?ids={','.join(duplicate_ids)}"
                        del_res = requests.delete(delete_url, headers=headers)
                        if del_res.status_code in [200, 201, 202]:
                            duplicates_removed += len(duplicate_ids)
                            logger.info(f"Successfully deleted duplicate records {duplicate_ids} from Zoho CRM.")
                        else:
                            logger.error(f"Failed to delete duplicates for {email}: {del_res.text}")

                        # Update local PostgreSQL DB rows with primary_id
                        zoho._propagate_zoho_ids(email, record_id=primary_id, db=db)
                    elif len(records) == 1:
                        primary_id = records[0]["id"]
                        zoho._propagate_zoho_ids(email, record_id=primary_id, db=db)

            except Exception as e:
                logger.error(f"Error checking email '{email}': {e}")

        logger.info(f"Cleanup complete. Total duplicate records found: {duplicates_found}, Total removed: {duplicates_removed}")

    finally:
        db.close()


if __name__ == "__main__":
    cleanup_duplicates()
