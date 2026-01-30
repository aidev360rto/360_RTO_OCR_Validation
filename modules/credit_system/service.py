import logging
from typing import Optional, Dict, Any, Tuple
import uuid
from utils.database import get_db_connection, execute_query, execute_update, execute_many

logger = logging.getLogger(__name__)

def get_wallet(client_id: str) -> Optional[Dict[str, Any]]:
    """
    Get credit wallet for a client.
    """
    try:
        result = execute_query(
            "SELECT * FROM credit_wallet WHERE client_id = %s",
            (client_id,)
        )
        if result:
            return result[0]
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                wallet_id = str(uuid.uuid4())
                cur.execute(
                    """
                    INSERT INTO credit_wallet (id, client_id, total_credits, used_credits, available_credits)
                    VALUES (%s, %s, 0, 0, 0)
                    ON CONFLICT (client_id) DO NOTHING
                    RETURNING *
                    """,
                    (wallet_id, client_id)
                )
                row = cur.fetchone()
                if row:
                    columns = [desc[0] for desc in cur.description]
                    return dict(zip(columns, row))
                
        result = execute_query(
            "SELECT * FROM credit_wallet WHERE client_id = %s",
            (client_id,)
        )
        return result[0] if result else None

    except Exception as e:
        logger.error(f"Error getting wallet for {client_id}: {e}")
        return None

def get_ledger(client_id: str, limit: int = 50) -> list:
    """
    Get ledger history for a client.
    """
    try:
        return execute_query(
            """
            SELECT * FROM credit_ledger 
            WHERE client_id = %s 
            ORDER BY created_at DESC 
            LIMIT %s
            """,
            (client_id, limit)
        )
    except Exception as e:
        logger.error(f"Error getting ledger for {client_id}: {e}")
        return []

def add_credits(client_id: str, amount: int, reason: str = 'PURCHASE', reference_id: Optional[str] = None) -> bool:
    """
    Add credits to a wallet (Admin/Purchase).
    """
    if amount <= 0:
        return False
        
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                wallet_id = str(uuid.uuid4())
                cur.execute(
                    """
                    INSERT INTO credit_wallet (id, client_id, total_credits, used_credits, available_credits, expires_at)
                    VALUES (%s, %s, %s, 0, %s, CURRENT_TIMESTAMP + INTERVAL '1 year')
                    ON CONFLICT (client_id) 
                    DO UPDATE SET
                        total_credits = credit_wallet.total_credits + %s,
                        available_credits = credit_wallet.available_credits + %s,
                        updated_at = CURRENT_TIMESTAMP,
                        expires_at = CURRENT_TIMESTAMP + INTERVAL '1 year'
                    RETURNING available_credits
                    """,
                    (wallet_id, client_id, amount, amount, amount, amount)
                )
                row = cur.fetchone()
                if not row:
                    return False
                new_balance = row[0]

                ledger_id = str(uuid.uuid4())
                cur.execute(
                    """
                    INSERT INTO credit_ledger (
                        id, client_id, reference_id, entry_type, amount, reason, balance_after
                    ) VALUES (%s, %s, %s, 'CREDIT', %s, %s, %s)
                    """,
                    (ledger_id, client_id, reference_id, amount, reason, new_balance)
                )
                
                conn.commit()
                return True
    except Exception as e:
        logger.error(f"Error adding credits for {client_id}: {e}")
        return False

def check_and_lock_credit(client_id: str, document_id: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Pre-check credit availability and lock a validation job.
    Returns: (success, job_id, error_message)
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT available_credits FROM credit_wallet 
                    WHERE client_id = %s FOR UPDATE
                    """,
                    (client_id,)
                )
                row = cur.fetchone()
                
                if not row:
                    wallet_id = str(uuid.uuid4())
                    cur.execute(
                        "INSERT INTO credit_wallet (id, client_id) VALUES (%s, %s) RETURNING available_credits", 
                        (wallet_id, client_id)
                    )
                    row = cur.fetchone()
                
                available_credits = row[0] if row else 0

                if available_credits < 1:
                    return False, None, "Insufficient credits"

                job_id = str(uuid.uuid4())
                cur.execute(
                    """
                    INSERT INTO validation_jobs (id, client_id, document_id, status)
                    VALUES (%s, %s, %s, 'PENDING')
                    RETURNING id
                    """,
                    (job_id, client_id, document_id)
                )
                
                conn.commit()
                return True, job_id, None

    except Exception as e:
        logger.error(f"Error checking credit for {client_id}: {e}")
        return False, None, f"Credit check failed: {str(e)}"

def deduct_credit_success(job_id: str) -> bool:
    """
    Deduct credit after successful job completion.
    Idempotent: Checks if already deducted for this job.
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT client_id, status FROM validation_jobs WHERE id = %s",
                    (job_id,)
                )
                job = cur.fetchone()
                if not job:
                    return False
                client_id, current_status = job
                
                if current_status == 'SUCCESS':
                    return True

                cur.execute(
                    """
                    SELECT 1 FROM credit_ledger 
                    WHERE reference_id = %s AND reason = 'ATV_VALIDATION'
                    """,
                    (job_id,)
                )
                if cur.fetchone():
                    return True

                cur.execute(
                    """
                    UPDATE validation_jobs 
                    SET status = 'SUCCESS', completed_at = CURRENT_TIMESTAMP 
                    WHERE id = %s
                    """,
                    (job_id,)
                )

                cur.execute(
                    """
                    UPDATE credit_wallet 
                    SET 
                        used_credits = used_credits + 1,
                        available_credits = available_credits - 1,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE client_id = %s
                    RETURNING available_credits
                    """,
                    (client_id,)
                )
                wallet_row = cur.fetchone()
                if not wallet_row:
                    raise Exception("Wallet not found during deduction")
                
                balance_after = wallet_row[0]

                # 5. Add Ledger Entry
                ledger_id = str(uuid.uuid4())
                cur.execute(
                    """
                    INSERT INTO credit_ledger (
                        id, client_id, reference_id, entry_type, amount, reason, balance_after
                    ) VALUES (%s, %s, %s, 'DEBIT', 1, 'ATV_VALIDATION', %s)
                    """,
                    (ledger_id, client_id, job_id, balance_after)
                )

                conn.commit()
                return True

    except Exception as e:
        logger.error(f"Error deducting credit for job {job_id}: {e}")
        return False

def mark_job_failed(job_id: str) -> bool:
    """
    Mark job as FAILED. No credit deduction.
    """
    try:
        execute_update(
            """
            UPDATE validation_jobs 
            SET status = 'FAILED', completed_at = CURRENT_TIMESTAMP 
            WHERE id = %s
            """,
            (job_id,)
        )
        return True
    except Exception as e:
        logger.error(f"Error marking job failed {job_id}: {e}")
        return False

def finalize_credit_transaction(job_id: str, success: bool) -> bool:
    """
    High-level function to either deduct credit or mark job failed.
    """
    if success:
        return deduct_credit_success(job_id)
    else:
        return mark_job_failed(job_id)

def get_active_packages() -> list:
    """
    Get all active credit packages.
    """
    try:
        return execute_query("SELECT * FROM credit_packages WHERE is_active = TRUE ORDER BY price ASC")
    except Exception as e:
        logger.error(f"Error getting packages: {e}")
        return []

def get_all_users_wallets() -> list:
    """
    Get all users with their wallet balance.
    """
    try:
        # Join users and credit_wallet. 
        # CAUTION: This assumes users table exists and has id, email.
        return execute_query(
            """
            SELECT u.id, u.email, u.first_name, u.last_name, 
                   cw.total_credits, cw.used_credits, cw.available_credits
            FROM users u
            LEFT JOIN credit_wallet cw ON u.id = cw.client_id
            WHERE u.status = 'active'
            """
        )
    except Exception as e:
        logger.error(f"Error getting user wallets: {e}")
        return []

def purchase_package(client_id: str, package_id: str) -> bool:
    """
    Purchase a credit package.
    """
    try:
        # 1. Get Package
        packages = execute_query("SELECT * FROM credit_packages WHERE id = %s", (package_id,))
        if not packages:
            return False
        pkg = packages[0]
        
        # 2. Add Credits
        # We MUST use 'PURCHASE' as reason due to DB constraint.
        return add_credits(client_id, pkg['credits'], reason='PURCHASE', reference_id=package_id) 
        
    except Exception as e:
        logger.error(f"Error purchasing package: {e}")
        return False

def get_latest_active_plan(client_id: str) -> Optional[Dict[str, Any]]:
    """
    Get the most recently purchased active plan for a client.
    """
    try:
        query = """
            SELECT cp.name as plan_name, cl.created_at as purchase_date, cw.expires_at
            FROM credit_ledger cl
            JOIN credit_packages cp ON cl.reference_id = cp.id
            JOIN credit_wallet cw ON cl.client_id = cw.client_id
            WHERE cl.client_id = %s AND cl.reason = 'PURCHASE'
            ORDER BY cl.created_at DESC
            LIMIT 1
        """
        result = execute_query(query, (client_id,))
        if result:
            plan = result[0]
            if plan.get('purchase_date'):
                plan['purchase_date'] = plan['purchase_date'].isoformat()
            if plan.get('expires_at'):
                plan['expires_at'] = plan['expires_at'].isoformat()
            return plan
        return None
    except Exception as e:
        logger.error(f"Error getting latest active plan for {client_id}: {e}")
        return None
