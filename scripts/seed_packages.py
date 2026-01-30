import os
import sys
import uuid
import logging

# Add project root to path
sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from utils.database import get_db_connection

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

PACKAGES = [
    {"name": "Basic", "credits": 1, "price": 4.99},
    {"name": "Pro", "credits": 3, "price": 17.99},
    {"name": "Enterprise", "credits": 10, "price": 79.99}
]

def seed_packages():
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                for pkg in PACKAGES:
                    pkg_id = str(uuid.uuid4())
                    cur.execute(
                        """
                        INSERT INTO credit_packages (id, name, credits, price, is_active)
                        VALUES (%s, %s, %s, %s, TRUE)
                        ON CONFLICT (name) DO UPDATE 
                        SET credits = EXCLUDED.credits, price = EXCLUDED.price
                        """,
                        (pkg_id, pkg["name"], pkg["credits"], pkg["price"])
                    )
                conn.commit()
                logger.info("Packages seeded successfully.")
    except Exception as e:
        logger.error(f"Error seeding packages: {e}")

if __name__ == "__main__":
    seed_packages()
