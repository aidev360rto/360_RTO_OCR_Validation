import os
import sys
import logging
import time
from datetime import datetime, timezone

# Add the project root to sys.path
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from dotenv import load_dotenv
load_dotenv()

from database.engine import SessionLocal
from database.models import User
from crm_integration.zoho_service import ZohoCRMService

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler("zoho_sync.log"),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger("zoho_cron")

def run_zoho_sync():
    """
    Periodic task to sync all active users with Zoho CRM.
    This ensures that data like available credits, total validations, 
    and subscription status is consistently updated even if real-time 
    hooks are missed.
    """
    logger.info("Starting Zoho CRM background synchronization...")
    zoho_service = ZohoCRMService()
    db = SessionLocal()
    
    try:
        # Fetch all active users
        users = db.query(User).filter(User.status == 'active').all()
        logger.info(f"Found {len(users)} active users to sync.")
        
        success_count = 0
        fail_count = 0
        
        for user in users:
            try:
                logger.info(f"Syncing user {user.email} (ID: {user.id})...")
                success = zoho_service.upsert_validation_360_record(str(user.id))
                if success:
                    success_count += 1
                else:
                    fail_count += 1
                
                # Small delay to avoid aggressive rate limiting
                time.sleep(0.5)
                
            except Exception as e:
                logger.error(f"Failed to sync user {user.email}: {e}")
                fail_count += 1
        
        # Fetch all un-synced or failed Zoho Form leads
        from database.models import ZohoFormLead, DemoSession
        from crm_integration.zoho_webhook_controller import _sync_lead_to_crm
        from sqlalchemy import or_

        pending_leads = db.query(ZohoFormLead).filter(
            or_(
                ZohoFormLead.crm_synced.is_(False),
                ZohoFormLead.status.in_(['received', 'failed'])
            )
        ).all()

        if pending_leads:
            logger.info(f"Found {len(pending_leads)} un-synced Zoho Form leads to process.")
            for lead in pending_leads:
                try:
                    logger.info(f"Syncing form lead {lead.email} (ID: {lead.id})...")
                    _sync_lead_to_crm(str(lead.id))
                    time.sleep(0.5)
                except Exception as le:
                    logger.error(f"Failed to sync form lead {lead.id}: {le}")

        # Fetch all Demo Sessions with valid emails that need sync
        un_synced_demos = db.query(DemoSession).filter(
            DemoSession.email.isnot(None),
            DemoSession.email != '',
            or_(
                DemoSession.zoho_record_id.is_(None),
                DemoSession.status.in_(['demo_processing', 'demo_done', 'converted', 'upgraded'])
            )
        ).all()
        if un_synced_demos:
            logger.info(f"Found {len(un_synced_demos)} DemoSessions to process for Zoho CRM.")
            for demo in un_synced_demos:
                try:
                    logger.info(f"Syncing DemoSession {demo.email} (ID: {demo.id}, status: {demo.status})...")
                    zoho_service.upsert_demo_session_record(str(demo.id))
                    time.sleep(0.5)
                except Exception as de:
                    logger.error(f"Failed to sync DemoSession {demo.id}: {de}")

        logger.info(f"Sync completed. Success: {success_count}, Failed: {fail_count}")
        
    except Exception as e:
        logger.error(f"Global sync error: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    run_zoho_sync()
