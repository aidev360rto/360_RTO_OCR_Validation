import sys
import os
import uuid
import logging

# Add project root to path
sys.path.append(os.path.abspath(os.getcwd()))

from crm_integration.zoho_service import ZohoCRMService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def test_sync():
    user_id = "42de384d-49f7-4e2c-a3ac-46d48d4b8f9e"
    service = ZohoCRMService()
    logger.info(f"Syncing user {user_id}...")
    success = service.upsert_validation_360_record(user_id)
    if success:
        logger.info("Sync SUCCESSFUL")
    else:
        logger.error("Sync FAILED")

if __name__ == "__main__":
    test_sync()
