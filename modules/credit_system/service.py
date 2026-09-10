import logging
import uuid
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from sqlalchemy import desc, func

from database.engine import SessionLocal
from database.models import (
    CreditWallet, CreditLedger, CreditPackage, ValidationJob, User, Subscription,
    StripePrice, StripeProduct
)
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
        
        # Enrich with active subscription info
        sub_info = session.query(Subscription, StripePrice, StripeProduct).join(
            StripePrice, Subscription.price_id == StripePrice.id
        ).join(
            StripeProduct, StripePrice.product_id == StripeProduct.id
        ).filter(
            Subscription.user_id == client_id,
            Subscription.status == 'active'
        ).first()

        res = None
        if wallet:
            res = _to_dict(wallet)
        else:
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
                res = _to_dict(new_wallet)
            except Exception as insert_error:
                session.rollback()
                wallet = session.query(CreditWallet).filter(CreditWallet.client_id == client_id).first()
                res = _to_dict(wallet)

        if res and sub_info:
            res['active_subscription'] = {
                'stripe_price_id': sub_info.StripePrice.stripe_price_id,
                'status': sub_info.Subscription.status,
                'plan_name': sub_info.StripeProduct.name,
                'credits': sub_info.StripeProduct.credits,
                'interval': sub_info.StripePrice.billing_interval,
                'current_period_end': sub_info.Subscription.current_period_end.isoformat() if sub_info.Subscription.current_period_end else None
            }
        
        return res
            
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
            if d['payment_transaction_id']:
                d['payment_transaction_id'] = str(d['payment_transaction_id'])
            if d['subscription_id']:
                d['subscription_id'] = str(d['subscription_id'])
            if d['validation_job_id']:
                d['validation_job_id'] = str(d['validation_job_id'])
            if d['expires_at']:
                d['expires_at'] = d['expires_at'].isoformat()
            result.append(d)
            
        return result
    except Exception as e:
        logger.error(f"Error getting ledger for {client_id}: {e}")
        return []
    finally:
        session.close()

def add_credits(
    client_id: str, 
    amount: int, 
    reason: str = 'PURCHASE', 
    payment_transaction_id: Optional[str] = None,
    subscription_id: Optional[str] = None,
    expires_at: Optional[datetime] = None,
    db_session=None
) -> bool:
    """
    Add credits to a wallet. New ledger-centric version.
    """
    if amount < 0:
        return False
        
    if amount == 0:
        logger.info(f"add_credits: Skipping allocation for zero amount (client={client_id})")
        return True
        
    session = db_session if db_session else SessionLocal()
    try:
        if isinstance(client_id, str):
            client_id = uuid.UUID(client_id)
        
        pt_id = uuid.UUID(payment_transaction_id) if payment_transaction_id and isinstance(payment_transaction_id, str) else payment_transaction_id
        sub_id = uuid.UUID(subscription_id) if subscription_id and isinstance(subscription_id, str) else subscription_id
            
        wallet = session.query(CreditWallet).filter(CreditWallet.client_id == client_id).with_for_update().first()
        
        if not wallet:
            wallet = CreditWallet(
                client_id=client_id,
                total_credits=0,
                used_credits=0,
                available_credits=0
            )
            session.add(wallet)

        wallet.total_credits += amount
        wallet.available_credits += amount
        wallet.updated_at = datetime.utcnow()
        
        new_balance = wallet.available_credits
        
        ledger = CreditLedger(
            client_id=client_id,
            payment_transaction_id=pt_id,
            subscription_id=sub_id,
            entry_type='CREDIT',
            credit_type='subscription' if sub_id else 'one_off',
            amount=amount,
            reason=reason,
            balance_after=new_balance,
            expires_at=expires_at
        )
        session.add(ledger)
        
        if not db_session:
            session.commit()
        else:
            session.flush()

        try:
            from modules.admin.audit_service import log_audit
            log_audit(
                user_id=str(client_id),
                action_type='CREDIT_ADD',
                description=f"Credits added: {amount} ({reason})",
                ip_address=request.remote_addr if has_request_context() else None,
                user_agent=request.headers.get('User-Agent') if has_request_context() else None,
                metadata={'amount': amount, 'reason': reason, 'payment_transaction_id': str(pt_id) if pt_id else None, 'subscription_id': str(sub_id) if sub_id else None, 'new_balance': new_balance}
            )
        except Exception as audit_err:
            logger.warning(f"Failed to log audit for credit addition: {audit_err}")

        return True
    except Exception as e:
        if not db_session:
            session.rollback()
        logger.error(f"Error adding credits for {client_id}: {e}")
        return False
    finally:
        if not db_session:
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
        # We now check the new Subscription table for status and periods.
        active_subscription = session.query(Subscription).filter(
            Subscription.user_id == client_id,
            Subscription.status == 'active'
        ).first()

        if active_subscription:
            now = datetime.now(timezone.utc)
            # If standard monthly reset window passed for an annual plan, drop credits.
            # We use ledger to track if we already dropped credits for the current "virtual" period.
            if active_subscription.current_period_end and now < active_subscription.current_period_end:
                # Logic to check if we need to drop credits for the current month
                # For brevity and robustness, we check if a drop happened in the last 30 days.
                # Including SUBSCRIPTION_START and SUBSCRIPTION_UPGRADE prevents immediate double drops.
                last_drop = session.query(CreditLedger).filter(
                    CreditLedger.client_id == client_id,
                    CreditLedger.subscription_id == active_subscription.id,
                    CreditLedger.reason.in_(['SUBSCRIPTION_MONTHLY_DROP', 'SUBSCRIPTION_START', 'SUBSCRIPTION_UPGRADE'])
                ).order_by(desc(CreditLedger.created_at)).first()

                needs_drop = False
                if not last_drop:
                    needs_drop = True
                else:
                    # Check if 30 days passed since last drop
                    # Ensure timezone-aware comparison
                    last_drop_at = last_drop.created_at
                    if last_drop_at.tzinfo is None:
                        last_drop_at = last_drop_at.replace(tzinfo=timezone.utc)
                    
                    if now >= last_drop_at + timedelta(days=30):
                        needs_drop = True

                if needs_drop:
                    price = session.query(StripePrice).filter(StripePrice.stripe_price_id == active_subscription.price.stripe_price_id).first()
                    if price and price.billing_interval == 'year':
                        product = session.query(StripeProduct).filter(StripeProduct.stripe_product_id == price.stripe_product_id).first()
                        if product:
                            add_credits(
                                client_id=str(client_id),
                                amount=product.credits,
                                reason='SUBSCRIPTION_MONTHLY_DROP',
                                subscription_id=str(active_subscription.id),
                                expires_at=now + timedelta(days=31), # Valid slightly longer than 30 days
                                db_session=session
                            )
                            logger.info(f"[credit] Annual plan lazy drop: {product.credits} for client {client_id}")

        if wallet.available_credits < 1:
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

def deduct_credit_success(job_id: str, ip_address: Optional[str] = None, user_agent: Optional[str] = None) -> bool:
    """
    Deduct 1 credit after successful job completion.
    Idempotent -- checks if already deducted for this job.

    Credit priority (NEW LOGIC):
      1. subscription_credits (credit_type='subscription') - used first
      2. one_off credits (credit_type='one_off') - used after subscription credits exhausted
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
        wallet.available_credits -= 1 # Overall pool decrement
        wallet.updated_at = datetime.utcnow()


        active_subscription = session.query(Subscription).filter(
            Subscription.user_id == job.client_id,
            Subscription.status == 'active'
        ).first()
        
        current_period_start = None
        if active_subscription and active_subscription.current_period_start:
            current_period_start = active_subscription.current_period_start
        
        subscription_credits_query = session.query(CreditLedger).filter(
            CreditLedger.client_id == job.client_id,
            CreditLedger.entry_type == 'CREDIT',
            CreditLedger.credit_type == 'subscription',
            (CreditLedger.expires_at > datetime.utcnow()) | (CreditLedger.expires_at == None)
        )
        
        if current_period_start:
            subscription_used = session.query(func.sum(CreditLedger.amount)).filter(
                CreditLedger.client_id == job.client_id,
                CreditLedger.entry_type == 'DEBIT',
                CreditLedger.credit_type == 'subscription',
                CreditLedger.created_at >= current_period_start
            ).scalar() or 0
            
            subscription_granted = session.query(func.sum(CreditLedger.amount)).filter(
                CreditLedger.client_id == job.client_id,
                CreditLedger.entry_type == 'CREDIT',
                CreditLedger.credit_type == 'subscription',
                CreditLedger.created_at >= current_period_start
            ).scalar() or 0
            
            subscription_available = subscription_granted - subscription_used
        else:
            # No active subscription, treat all subscription credits as available
            subscription_available = 1  # Will be determined by actual available credits
        
        # Determine which credit type to use
        credit_type_to_use = None
        sub_id_to_use = None
        
        # Check if subscription credits are available
        if subscription_available > 0:
            # Consume from subscription credits first
            credit_type_to_use = 'subscription'
            if active_subscription:
                sub_id_to_use = active_subscription.id
            
            # Find the specific subscription credit entry to consume (oldest first)
            consume_from = subscription_credits_query.order_by(
                CreditLedger.created_at.asc()
            ).first()
        else:
            # No subscription credits available, consume from one_off credits
            credit_type_to_use = 'one_off'
            consume_from = session.query(CreditLedger).filter(
                CreditLedger.client_id == job.client_id,
                CreditLedger.entry_type == 'CREDIT',
                CreditLedger.credit_type == 'one_off',
                (CreditLedger.expires_at > datetime.utcnow()) | (CreditLedger.expires_at == None)
            ).order_by(CreditLedger.expires_at.asc().nulls_last(), CreditLedger.created_at.asc()).first()
            
            if consume_from:
                sub_id_to_use = consume_from.subscription_id
        
        if not consume_from:
            consume_from = session.query(CreditLedger).filter(
                CreditLedger.client_id == job.client_id,
                CreditLedger.entry_type == 'CREDIT',
                (CreditLedger.expires_at > datetime.utcnow()) | (CreditLedger.expires_at == None)
            ).order_by(CreditLedger.expires_at.asc().nulls_last(), CreditLedger.created_at.asc()).first()
            
            if consume_from:
                credit_type_to_use = consume_from.credit_type
                sub_id_to_use = consume_from.subscription_id

        session.add(CreditLedger(
            client_id=job.client_id,
            validation_job_id=job_id,
            subscription_id=sub_id_to_use,
            credit_type=credit_type_to_use or 'one_off',
            entry_type='DEBIT',
            amount=1,
            reason='ATV_VALIDATION',
            balance_after=wallet.available_credits,
        ))

        if credit_type_to_use == 'subscription':
            wallet.subscription_credits_used_in_cycle = (wallet.subscription_credits_used_in_cycle or 0) + 1

        session.commit()

        try:
            from modules.admin.audit_service import log_audit
            log_audit(
                user_id=str(job.client_id),
                action_type='VALIDATION_SUCCESS',
                description=f"Validation job completed: {job_id} (used {credit_type_to_use or 'one_off'} credit)",
                ip_address=ip_address if ip_address else (request.remote_addr if has_request_context() else None),
                user_agent=user_agent if user_agent else (request.headers.get('User-Agent') if has_request_context() else None),
                metadata={'job_id': str(job_id), 'document_id': str(job.document_id), 'amount': 1, 'balance_after': wallet.available_credits, 'credit_type': credit_type_to_use or 'one_off'}
            )
        except Exception as audit_err:
            logger.warning(f"Failed to log audit for credit deduction: {audit_err}")

        # Sync validation metrics securely to Zoho (in background thread)
        try:
            from crm_integration.zoho_service import ZohoCRMService
            zoho_service = ZohoCRMService()
            zoho_service.sync_in_background(str(job.client_id))
        except Exception as ze:
            logger.error(f"Failed to sync validation success to Zoho CRM: {ze}")
            
        return True

    except Exception as e:
        session.rollback()
        logger.error(f"Error deducting credit for job {job_id}: {e}")
        return False
    finally:
        session.close()

def mark_job_failed(job_id: str, error_message: Optional[str] = None, ip_address: Optional[str] = None, user_agent: Optional[str] = None) -> bool:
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
                from modules.admin.audit_service import log_audit
                log_audit(
                    user_id=str(job.client_id),
                    action_type='VALIDATION_FAILED',
                    description=f"Validation job failed: {job_id}",
                    ip_address=ip_address if ip_address else (request.remote_addr if has_request_context() else None),
                    user_agent=user_agent if user_agent else (request.headers.get('User-Agent') if has_request_context() else None),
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

def finalize_credit_transaction(job_id: str, success: bool, error_message: Optional[str] = None, ip_address: Optional[str] = None, user_agent: Optional[str] = None) -> bool:
    """
    High-level function to either deduct credit or mark job failed.
    """
    if success:
        return deduct_credit_success(job_id, ip_address=ip_address, user_agent=user_agent)
    else:
        return mark_job_failed(job_id, error_message=error_message, ip_address=ip_address, user_agent=user_agent)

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
        
        return add_credits(client_id, credits_to_add, reason='PURCHASE')
        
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
            from modules.admin.audit_service import log_audit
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
            
        # Sync to Zoho CRM
        try:
            from crm_integration.zoho_service import ZohoCRMService
            zoho_service = ZohoCRMService()
            zoho_service.upsert_validation_360_record(str(job.client_id))
        except Exception as ze:
            logger.error(f"Failed to sync credit refund to Zoho CRM: {ze}")

        return True
    except Exception as e:
        session.rollback()
        logger.error(f"Error refunding credit for document {document_id}: {e}")
        return False
    finally:
        session.close()

