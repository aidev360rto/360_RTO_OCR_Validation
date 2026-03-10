import logging
import uuid
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timedelta
from decimal import Decimal
from sqlalchemy import desc, func

from database.engine import SessionLocal
from database.models import (
    CreditWallet, CreditLedger, CreditPackage, ValidationJob, User
)
from modules.admin.audit_service import log_audit
from flask import request, has_request_context

logger = logging.getLogger(__name__)

def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}

def get_wallet(client_id: str) -> Optional[Dict[str, Any]]:
    """
    Get credit wallet for a client.
    """
    session = SessionLocal()
    try:
        if isinstance(client_id, str):
            client_id = uuid.UUID(client_id)
            
        wallet = session.query(CreditWallet).filter(CreditWallet.client_id == client_id).first()
        
        if wallet:
            return _to_dict(wallet)
        
        # Create new wallet if not exists (atomic insert attempt)
        try:
            new_wallet = CreditWallet(
                client_id=client_id,
                total_credits=0,
                used_credits=0,
                available_credits=0
            )
            session.add(new_wallet)
            session.commit()
            session.refresh(new_wallet)
            return _to_dict(new_wallet)
            
        except Exception as insert_error:
            # Handle race condition where wallet might have been created by another process
            session.rollback()
            wallet = session.query(CreditWallet).filter(CreditWallet.client_id == client_id).first()
            return _to_dict(wallet) if wallet else None
            
    except Exception as e:
        logger.error(f"Error getting wallet for {client_id}: {e}")
        return None
    finally:
        session.close()

def get_ledger(client_id: str, limit: int = 50) -> list:
    """
    Get ledger history for a client.
    """
    session = SessionLocal()
    try:
        if isinstance(client_id, str):
            client_id = uuid.UUID(client_id)
            
        entries = session.query(CreditLedger)\
            .filter(CreditLedger.client_id == client_id)\
            .order_by(desc(CreditLedger.created_at))\
            .limit(limit).all()
            
        result = []
        for entry in entries:
            d = _to_dict(entry)
            # Ensure UUIDs are strings
            d['id'] = str(d['id'])
            d['client_id'] = str(d['client_id'])
            if d['reference_id']:
                d['reference_id'] = str(d['reference_id'])
            result.append(d)
            
        return result
    except Exception as e:
        logger.error(f"Error getting ledger for {client_id}: {e}")
        return []
    finally:
        session.close()

def add_credits(client_id: str, amount: int, reason: str = 'PURCHASE', reference_id: Optional[str] = None) -> bool:
    """
    Add credits to a wallet (Admin/Purchase).
    """
    if amount <= 0:
        return False
        
    session = SessionLocal()
    try:
        if isinstance(client_id, str):
            client_id = uuid.UUID(client_id)
        if reference_id and isinstance(reference_id, str):
            reference_id = uuid.UUID(reference_id)
            
        wallet = session.query(CreditWallet).filter(CreditWallet.client_id == client_id).with_for_update().first()
        
        if not wallet:
            wallet = CreditWallet(
                client_id=client_id,
                total_credits=0,
                used_credits=0,
                available_credits=0,
                expires_at=datetime.utcnow() + timedelta(days=365)
            )
            session.add(wallet)

        wallet.total_credits += amount
        wallet.available_credits += amount
        wallet.updated_at = datetime.utcnow()
        wallet.expires_at = datetime.utcnow() + timedelta(days=365)
        
        new_balance = wallet.available_credits
        
        ledger = CreditLedger(
            client_id=client_id,
            reference_id=reference_id,
            entry_type='CREDIT',
            amount=amount,
            reason=reason,
            balance_after=new_balance
        )
        session.add(ledger)
        
        session.commit()

        try:
            has_request = False
            try:
                has_request = has_request_context()
            except ImportError:
                pass

            ip = None
            ua = None
            if has_request:
                ip = request.remote_addr
                ua = request.headers.get('User-Agent')

            log_audit(
                user_id=str(client_id),
                action_type='CREDIT_ADD',
                description=f"Credits added: {amount} ({reason})",
                ip_address=ip,
                user_agent=ua,
                metadata={'amount': amount, 'reason': reason, 'reference_id': str(reference_id) if reference_id else None, 'new_balance': new_balance}
            )
        except Exception as audit_err:
            logger.warning(f"Failed to log audit for credit addition: {audit_err}")

        return True
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error adding credits for {client_id}: {e}")
        return False
    finally:
        session.close()

def check_and_lock_credit(client_id: str, document_id: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """
    Pre-check credit availability and lock a validation job.

    Credit priority:
      1. subscription_credits (reset each billing cycle)
      2. available_credits (one-off, never expire)

    For annual subscription plans, lazily delivers the monthly credit drop
    when next_credit_reset_date has passed but a new Stripe invoice has not yet fired.

    Returns: (success, job_id, error_message)
    """
    session = SessionLocal()
    try:
        if isinstance(client_id, str):
            client_id = uuid.UUID(client_id)
        if isinstance(document_id, str):
            document_id = uuid.UUID(document_id)

        wallet = session.query(CreditWallet).filter(
            CreditWallet.client_id == client_id
        ).with_for_update().first()

        if not wallet:
            wallet = CreditWallet(client_id=client_id)
            session.add(wallet)
            session.flush()

        # -- Lazy monthly credit drop for annual subscriptions --
        # Stripe only fires invoice.paid once a year for annual plans, so we
        # top up subscription_credits here whenever the reset window passes.
        now = datetime.utcnow()
        if (
            wallet.plan_interval == "year"
            and wallet.plan_id
            and wallet.next_credit_reset_date
            and wallet.subscription_end_date
            and now >= wallet.next_credit_reset_date.replace(tzinfo=None)
            and now < wallet.subscription_end_date.replace(tzinfo=None)
        ):
            from modules.payments.stripe_sync import get_active_plan_by_product_id
            plan = get_active_plan_by_product_id(wallet.plan_id)
            if plan:
                wallet.subscription_credits = plan["credits"]
                wallet.next_credit_reset_date = wallet.next_credit_reset_date.replace(tzinfo=None) + timedelta(days=30)
                session.add(CreditLedger(
                    client_id=client_id,
                    credit_type="subscription",
                    entry_type="CREDIT",
                    amount=plan["credits"],
                    reason="SUBSCRIPTION_MONTHLY_DROP",
                    balance_after=wallet.subscription_credits,
                ))
                logger.info(f"[credit] Annual plan monthly drop: {plan['credits']} credits for user={client_id}")

        total_available = wallet.subscription_credits + wallet.available_credits
        if total_available < 1:
            session.commit()
            return False, None, "Insufficient credits"

        job = ValidationJob(
            client_id=client_id,
            document_id=document_id,
            status='PENDING'
        )
        session.add(job)
        session.commit()
        
        return True, str(job.id), None

    except Exception as e:
        session.rollback()
        logger.error(f"Error checking credit for {client_id}: {e}")
        return False, None, f"Credit check failed: {str(e)}"
    finally:
        session.close()

def deduct_credit_success(job_id: str) -> bool:
    """
    Deduct 1 credit after successful job completion.
    Idempotent -- checks if already deducted for this job.

    Credit priority:
      1. subscription_credits (reset each cycle)
      2. available_credits (one-off, never expire)
    """
    session = SessionLocal()
    try:
        if isinstance(job_id, str):
            job_id = uuid.UUID(job_id)
            
        job = session.query(ValidationJob).filter(ValidationJob.id == job_id).first()
        if not job:
            return False
            
        if job.status == 'SUCCESS':
            return True

        existing_ledger = session.query(CreditLedger).filter(
            CreditLedger.reference_id == job_id,
            CreditLedger.reason == 'ATV_VALIDATION'
        ).first()
        
        if existing_ledger:
            if job.status != 'SUCCESS':
                job.status = 'SUCCESS'
                job.completed_at = datetime.utcnow()
                session.commit()
            return True

        wallet = session.query(CreditWallet).filter(
            CreditWallet.client_id == job.client_id
        ).with_for_update().first()
        if not wallet:
            raise Exception("Wallet not found during deduction")

        job.status = 'SUCCESS'
        job.completed_at = datetime.utcnow()
        wallet.used_credits += 1
        wallet.updated_at = datetime.utcnow()

        # Deduct subscription credits first; fall back to one-off
        if wallet.subscription_credits >= 1:
            wallet.subscription_credits -= 1
            credit_type_used = "subscription"
            balance_after = wallet.subscription_credits
        else:
            wallet.available_credits -= 1
            credit_type_used = "one_off"
            balance_after = wallet.available_credits

        session.add(CreditLedger(
            client_id=job.client_id,
            reference_id=job_id,
            credit_type=credit_type_used,
            entry_type='DEBIT',
            amount=1,
            reason='ATV_VALIDATION',
            balance_after=balance_after,
        ))

        session.commit()

        try:
            log_audit(
                user_id=str(job.client_id),
                action_type='VALIDATION_SUCCESS',
                description=f"Validation job completed: {job_id} (used {credit_type_used} credit)",
                ip_address=request.remote_addr if has_request_context() else None,
                user_agent=request.headers.get('User-Agent') if has_request_context() else None,
                metadata={'job_id': str(job_id), 'document_id': str(job.document_id), 'amount': 1, 'balance_after': balance_after, 'credit_type': credit_type_used}
            )
        except Exception as audit_err:
            logger.warning(f"Failed to log audit for credit deduction: {audit_err}")
            
        return True

    except Exception as e:
        session.rollback()
        logger.error(f"Error deducting credit for job {job_id}: {e}")
        return False
    finally:
        session.close()

def mark_job_failed(job_id: str, error_message: Optional[str] = None) -> bool:
    """
    Mark job as FAILED. No credit deduction.
    """
    session = SessionLocal()
    try:
        if isinstance(job_id, str):
            job_id = uuid.UUID(job_id)
            
        job = session.query(ValidationJob).filter(ValidationJob.id == job_id).first()
        if job:
            job.status = 'FAILED'
            job.completed_at = datetime.utcnow()
            session.commit()
             
            try:
                log_audit(
                    user_id=str(job.client_id),
                    action_type='VALIDATION_FAILED',
                    description=f"Validation job failed: {job_id}",
                    ip_address=request.remote_addr if has_request_context() else None,
                    user_agent=request.headers.get('User-Agent') if has_request_context() else None,
                    metadata={
                        'job_id': str(job_id), 
                        'document_id': str(job.document_id),
                        'error': error_message
                    }
                )
            except Exception as audit_err:
                logger.warning(f"Failed to log audit for job failure: {audit_err}")
                
            return True
        return False
    except Exception as e:
        session.rollback()
        logger.error(f"Error marking job failed {job_id}: {e}")
        return False
    finally:
        session.close()

def finalize_credit_transaction(job_id: str, success: bool, error_message: Optional[str] = None) -> bool:
    """
    High-level function to either deduct credit or mark job failed.
    """
    if success:
        return deduct_credit_success(job_id)
    else:
        return mark_job_failed(job_id, error_message=error_message)

def get_active_packages() -> list:
    """
    Get all active credit packages.
    """
    session = SessionLocal()
    try:
        packages = session.query(CreditPackage)\
            .filter(CreditPackage.is_active == True)\
            .order_by(CreditPackage.price.asc()).all()
            
        result = []
        for p in packages:
            d = _to_dict(p)
            d['id'] = str(d['id'])
            result.append(d)
        return result
    except Exception as e:
        logger.error(f"Error getting packages: {e}")
        return []
    finally:
        session.close()

def get_all_users_wallets() -> list:
    """
    Get all users with their wallet balance.
    """
    session = SessionLocal()
    try:
        results = session.query(
            User.id, User.email, User.first_name, User.last_name,
            CreditWallet.total_credits, CreditWallet.used_credits, CreditWallet.available_credits
        ).outerjoin(CreditWallet, User.id == CreditWallet.client_id)\
         .filter(User.status == 'active').all()
         
        wallets = []
        for row in results:
            wallets.append({
                'id': str(row.id),
                'email': row.email,
                'first_name': row.first_name,
                'last_name': row.last_name,
                'total_credits': row.total_credits or 0,
                'used_credits': row.used_credits or 0,
                'available_credits': row.available_credits or 0
            })
            
        return wallets
    except Exception as e:
        logger.error(f"Error getting user wallets: {e}")
        return []
    finally:
        session.close()

def purchase_package(client_id: str, package_id: str) -> bool:
    """
    Purchase a credit package.
    """
    session = SessionLocal()
    try:
        if isinstance(package_id, str):
            package_id = uuid.UUID(package_id)
            
        pkg = session.query(CreditPackage).filter(CreditPackage.id == package_id).first()
        if not pkg:
            return False
            
        credits_to_add = pkg.credits
        session.close()
        
        return add_credits(client_id, credits_to_add, reason='PURCHASE', reference_id=str(package_id))
        
    except Exception as e:
        if session: session.close()
        logger.error(f"Error purchasing package: {e}")
        return False

def get_latest_active_plan(client_id: str) -> Optional[Dict[str, Any]]:
    """
    Get the most recently purchased active plan for a client.
    """
    session = SessionLocal()
    try:
        if isinstance(client_id, str):
            client_id = uuid.UUID(client_id)

        result = session.query(
            CreditPackage.name.label('plan_name'),
            CreditLedger.created_at.label('purchase_date'),
            CreditWallet.expires_at
        ).join(CreditPackage, CreditLedger.reference_id == CreditPackage.id)\
         .join(CreditWallet, CreditLedger.client_id == CreditWallet.client_id)\
         .filter(
             CreditLedger.client_id == client_id,
             CreditLedger.reason == 'PURCHASE'
         ).order_by(desc(CreditLedger.created_at))\
         .limit(1).first()
         
        if result:
            return {
                'plan_name': result.plan_name,
                'purchase_date': result.purchase_date.isoformat() if result.purchase_date else None,
                'expires_at': result.expires_at.isoformat() if result.expires_at else None
            }
        return None
    except Exception as e:
        logger.error(f"Error getting latest active plan for {client_id}: {e}")
        return None
    finally:
        session.close()

def refund_document_credit(document_id: str) -> bool:
    """
    Refund credit if a document was successfully processed and is now being deleted.
    """
    session = SessionLocal()
    try:
        if isinstance(document_id, str):
            document_id = uuid.UUID(document_id)
            
        job = session.query(ValidationJob).filter(
            ValidationJob.document_id == document_id,
            ValidationJob.status == 'SUCCESS'
        ).first()
        
        if not job:
            return False
            
        wallet = session.query(CreditWallet).filter(CreditWallet.client_id == job.client_id).with_for_update().first()
        if not wallet:
             return False
        
        # Increment available, decrement used
        wallet.available_credits += 1
        if wallet.used_credits > 0:
            wallet.used_credits -= 1
        wallet.updated_at = datetime.utcnow()
        
        balance_after = wallet.available_credits
        
        ledger = CreditLedger(
            client_id=job.client_id,
            reference_id=document_id,
            entry_type='CREDIT',
            amount=1,
            reason='REFUND_DOCUMENT_DELETE',
            balance_after=balance_after
        )
        session.add(ledger)
        
        job.status = 'REFUNDED'
        
        session.commit()
        
        try:
            log_audit(
                user_id=str(job.client_id),
                action_type='CREDIT_ADD',
                description=f"Credits refunded due to document deletion: {document_id}",
                ip_address=request.remote_addr if request else None,
                user_agent=request.headers.get('User-Agent') if request else None,
                metadata={'document_id': str(document_id), 'amount': 1, 'balance_after': balance_after}
            )
        except Exception as audit_err:
            logger.warning(f"Failed to log audit for credit refund: {audit_err}")
            
        return True
    except Exception as e:
        session.rollback()
        logger.error(f"Error refunding credit for document {document_id}: {e}")
        return False
    finally:
        session.close()

