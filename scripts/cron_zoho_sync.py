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
        
        logger.info(f"Sync completed. Success: {success_count}, Failed: {fail_count}")
        
    except Exception as e:
        logger.error(f"Global sync error: {e}")
    finally:
        db.close()

if __name__ == "__main__":
    run_zoho_sync()
