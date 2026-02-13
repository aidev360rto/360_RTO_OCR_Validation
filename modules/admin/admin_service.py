"""
Admin Service Module
Business logic for admin operations including user management,
document management, credit management, and analytics using SQLAlchemy ORM
"""
import logging
import uuid
import json
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash
from sqlalchemy import func, case, desc, or_

from database.engine import SessionLocal
from database.models import (
    User, Role, Document, CreditWallet, CreditLedger, 
    AgentExecution, ProcessingRun, BrandingProfile
)
from utils.user_service import get_user_by_email, get_all_roles, validate_email, validate_password

logger = logging.getLogger(__name__)

def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}

# ===== User Management =====

def get_all_users(limit=100, offset=0, search=None, role_filter=None, status_filter=None):
    """
    Get paginated list of all users with optional filters
    """
    session = SessionLocal()
    try:
        query = session.query(User)
        
        if search:
            search_term = f"%{search}%"
            query = query.filter(
                or_(
                    User.email.ilike(search_term),
                    User.first_name.ilike(search_term),
                    User.last_name.ilike(search_term)
                )
            )
        
        if role_filter:
            query = query.filter(User.role_id == role_filter)
            
        if status_filter:
            query = query.filter(User.status == status_filter)
            
        # Get total count
        total_count = query.count()
        
        # Get users with roles
        # Join with Role to get role name, similar to original SQL
        users = query.outerjoin(Role).order_by(desc(User.created_at)).limit(limit).offset(offset).all()
        
        users_list = []
        for user in users:
            u_dict = _to_dict(user)
            u_dict['role_name'] = user.role.name if user.role else None
            # Ensure UUIDs are strings
            u_dict['id'] = str(u_dict['id'])
            if u_dict['role_id']:
                u_dict['role_id'] = str(u_dict['role_id'])
            users_list.append(u_dict)
            
        return users_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting users: {str(e)}")
        return [], 0
    finally:
        session.close()


def create_user_admin(email, password, first_name, last_name, role_id, status='active'):
    """
    Create a new user (admin function)
    """
    session = SessionLocal()
    try:
        email = email.strip().lower()
        
        # Check existing (using ORM helper or direct query)
        if session.query(User).filter(func.lower(User.email) == email).first():
            return False, None, "User with this email already exists"
        
        if not validate_email(email):
            return False, None, "Invalid email format"
        
        is_valid, error_msg = validate_password(password)
        if not is_valid:
            return False, None, error_msg
        
        password_hash = generate_password_hash(password)
        
        new_user = User(
            email=email,
            password=password_hash,
            first_name=first_name,
            last_name=last_name,
            status=status,
            role_id=uuid.UUID(role_id) if isinstance(role_id, str) else role_id
        )
        
        session.add(new_user)
        session.commit()
        session.refresh(new_user)
        
        logger.info(f"Admin created user: {email}")
        return True, _to_dict(new_user), ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error creating user (admin): {str(e)}")
        return False, None, f"Error creating user: {str(e)}"
    finally:
        session.close()


def update_user_admin(user_id, email=None, first_name=None, last_name=None, role_id=None, status=None):
    """
    Update user details (admin function)
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        user = session.query(User).filter(User.id == user_id).first()
        if not user:
            return False, "User not found"
            
        updates_made = False
        
        if email is not None:
            email = email.strip().lower()
            if not validate_email(email):
                return False, "Invalid email format"
            user.email = email
            updates_made = True
        
        if first_name is not None:
            user.first_name = first_name.strip()
            updates_made = True
            
        if last_name is not None:
            user.last_name = last_name.strip()
            updates_made = True
            
        if role_id is not None:
            user.role_id = uuid.UUID(role_id) if isinstance(role_id, str) else role_id
            updates_made = True
            
        if status is not None:
            user.status = status
            updates_made = True
            
        if not updates_made:
            return False, "No fields to update"
            
        user.updated_at = func.now()
        session.commit()
        
        logger.info(f"Admin updated user: {user_id}")
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error updating user (admin): {str(e)}")
        return False, f"Error updating user: {str(e)}"
    finally:
        session.close()


def delete_user_admin(user_id):
    """
    Delete user (admin function)
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        user = session.query(User).filter(User.id == user_id).first()
        if not user:
            return False, "User not found"
            
        session.delete(user)
        session.commit()
        
        logger.info(f"Admin deleted user: {user_id}")
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error deleting user (admin): {str(e)}")
        return False, f"Error deleting user: {str(e)}"
    finally:
        session.close()


# ===== Document Management =====

def get_all_documents(limit=100, offset=0, search=None, user_filter=None, status_filter=None):
    """
    Get paginated list of all documents with optional filters
    """
    session = SessionLocal()
    try:
        query = session.query(Document)
        
        if search:
            search_term = f"%{search}%"
            query = query.filter(
                or_(
                    Document.document_name.ilike(search_term),
                    Document.uoc_code.ilike(search_term),
                    Document.unit_title.ilike(search_term)
                )
            )
            
        if user_filter:
            query = query.filter(Document.uploaded_by == user_filter)
            
        if status_filter:
            query = query.filter(Document.status == status_filter)
            
        total_count = query.count()
        
        # Join with User to get uploader info
        documents = query.outerjoin(User, Document.uploaded_by == User.id)\
            .order_by(desc(Document.uploaded_at))\
            .limit(limit).offset(offset).all()
            
        docs_list = []
        for doc in documents:
            d_dict = _to_dict(doc)
            # Add uploader info
            if doc.uploader:
                d_dict['uploaded_by_email'] = doc.uploader.email
                d_dict['uploaded_by_name'] = f"{doc.uploader.first_name or ''} {doc.uploader.last_name or ''}".strip()
            else:
                 d_dict['uploaded_by_email'] = None
                 d_dict['uploaded_by_name'] = None
            
            # Stringify UUIDs
            d_dict['id'] = str(d_dict['id'])
            if d_dict['uploaded_by']: d_dict['uploaded_by'] = str(d_dict['uploaded_by'])
            if d_dict.get('branding_profile_id'): d_dict['branding_profile_id'] = str(d_dict['branding_profile_id'])
            
            docs_list.append(d_dict)
            
        return docs_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting documents: {str(e)}")
        return [], 0
    finally:
        session.close()


def delete_document_admin(document_id):
    """
    Delete document and related data (admin function)
    """
    session = SessionLocal()
    try:
        if isinstance(document_id, str):
            document_id = uuid.UUID(document_id)
            
        doc = session.query(Document).filter(Document.id == document_id).first()
        if not doc:
            return False, "Document not found"
            
        session.delete(doc)
        session.commit()
        
        logger.info(f"Admin deleted document: {document_id}")
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error deleting document (admin): {str(e)}")
        return False, f"Error deleting document: {str(e)}"
    finally:
        session.close()


# ===== Credit Management =====

def get_all_credit_wallets(limit=100, offset=0):
    """
    Get all credit wallets with user info
    """
    session = SessionLocal()
    try:
        query = session.query(CreditWallet)
        total_count = query.count()
        
        wallets = query.outerjoin(User, CreditWallet.client_id == User.id)\
            .order_by(desc(CreditWallet.created_at))\
            .limit(limit).offset(offset).all()
            
        wallets_list = []
        for w in wallets:
            w_dict = _to_dict(w)
            if w.user:
                w_dict['user_email'] = w.user.email
                w_dict['user_name'] = f"{w.user.first_name or ''} {w.user.last_name or ''}".strip()
            else:
                w_dict['user_email'] = None
                w_dict['user_name'] = None
            
            w_dict['id'] = str(w_dict['id'])
            w_dict['client_id'] = str(w_dict['client_id'])
            wallets_list.append(w_dict)
            
        return wallets_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting credit wallets: {str(e)}")
        return [], 0
    finally:
        session.close()


def add_credits_to_user(user_id, credits, reason="Admin credit addition"):
    """
    Add credits to user wallet
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        wallet = session.query(CreditWallet).filter(CreditWallet.client_id == user_id).first()
        
        if wallet:
            wallet.available_credits += credits
            wallet.total_credits += credits
            wallet.updated_at = func.now()
            new_balance = wallet.available_credits
        else:
            new_balance = credits
            wallet = CreditWallet(
                client_id=user_id,
                total_credits=credits,
                used_credits=0,
                available_credits=credits
            )
            session.add(wallet)
            
        # Add ledger entry
        ledger = CreditLedger(
            client_id=user_id,
            entry_type='credit',
            amount=credits,
            reason=reason,
            balance_after=new_balance
        )
        session.add(ledger)
        
        session.commit()
        
        logger.info(f"Admin added {credits} credits to user {user_id}")
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error adding credits: {str(e)}")
        return False, f"Error adding credits: {str(e)}"
    finally:
        session.close()


def get_credit_ledger(user_id=None, limit=100, offset=0):
    """
    Get credit ledger entries
    """
    session = SessionLocal()
    try:
        query = session.query(CreditLedger)
        
        if user_id:
            if isinstance(user_id, str):
                user_id = uuid.UUID(user_id)
            query = query.filter(CreditLedger.client_id == user_id)
            
        total_count = query.count()
        
        ledger_entries = query.outerjoin(User, CreditLedger.client_id == User.id)\
            .order_by(desc(CreditLedger.created_at))\
            .limit(limit).offset(offset).all()
            
        ledger_list = []
        for l in ledger_entries:
            l_dict = _to_dict(l)
            if l.user:
                l_dict['user_email'] = l.user.email
                l_dict['user_name'] = f"{l.user.first_name or ''} {l.user.last_name or ''}".strip()
            
            l_dict['id'] = str(l_dict['id'])
            l_dict['client_id'] = str(l_dict['client_id'])
            if l_dict.get('reference_id'): l_dict['reference_id'] = str(l_dict['reference_id'])
            
            ledger_list.append(l_dict)
            
        return ledger_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting credit ledger: {str(e)}")
        return [], 0
    finally:
        session.close()


# ===== Agent Monitoring =====

def get_agent_executions(limit=100, offset=0, agent_filter=None, status_filter=None):
    """
    Get agent execution logs
    """
    session = SessionLocal()
    try:
        query = session.query(AgentExecution)
        
        if agent_filter:
            query = query.filter(AgentExecution.agent_key == agent_filter)
            
        if status_filter:
            query = query.filter(AgentExecution.status == status_filter)
            
        total_count = query.count()
        
        # Check explicit joins. AgentExec -> ProcessingRun -> Document
        executions = query.outerjoin(ProcessingRun, AgentExecution.processing_run_id == ProcessingRun.id)\
            .outerjoin(Document, ProcessingRun.document_id == Document.id)\
            .order_by(desc(AgentExecution.created_at))\
            .limit(limit).offset(offset).all()
            
        exec_list = []
        for ex in executions:
            e_dict = _to_dict(ex)
            
            # Enrich with document info via relationships
            if ex.processing_run and ex.processing_run.document:
                e_dict['document_id'] = str(ex.processing_run.document_id)
                e_dict['document_name'] = ex.processing_run.document.document_name
                e_dict['uoc_code'] = ex.processing_run.document.uoc_code
            else:
                e_dict['document_id'] = None
                e_dict['document_name'] = None
                e_dict['uoc_code'] = None
                
            e_dict['id'] = str(e_dict['id'])
            e_dict['processing_run_id'] = str(e_dict['processing_run_id'])
            
            exec_list.append(e_dict)
            
        return exec_list, total_count
        
    except Exception as e:
        logger.error(f"Error getting agent executions: {str(e)}")
        return [], 0
    finally:
        session.close()


def get_agent_statistics():
    """
    Get agent performance statistics
    """
    session = SessionLocal()
    try:
        # SELECT agent_key, count(*), sum(case when status='completed'...) ... GROUP BY agent_key
        stats = session.query(
            AgentExecution.agent_key,
            func.count(AgentExecution.id).label('total_executions'),
            func.sum(case((AgentExecution.status == 'completed', 1), else_=0)).label('successful'),
            func.sum(case((AgentExecution.status == 'failed', 1), else_=0)).label('failed'),
            func.avg(func.extract('EPOCH', AgentExecution.completed_at - AgentExecution.started_at)).label('avg_duration_seconds')
        ).filter(
            AgentExecution.started_at.isnot(None),
            AgentExecution.completed_at.isnot(None)
        ).group_by(AgentExecution.agent_key).order_by(AgentExecution.agent_key).all()
        
        result = []
        for s in stats:
            result.append({
                'agent_key': s.agent_key,
                'total_executions': s.total_executions,
                'successful': s.successful or 0,
                'failed': s.failed or 0,
                'avg_duration_seconds': float(s.avg_duration_seconds) if s.avg_duration_seconds else 0
            })
            
        return result
        
    except Exception as e:
        logger.error(f"Error getting agent statistics: {str(e)}")
        return []
    finally:
        session.close()


# ===== Analytics =====

def get_dashboard_stats():
    """
    Get dashboard overview statistics
    """
    session = SessionLocal()
    try:
        stats = {}
        
        stats['total_users'] = session.query(User).count()
        stats['active_users'] = session.query(User).filter(User.status == 'active').count()
        stats['total_documents'] = session.query(Document).count()
        
        credit_sum = session.query(func.sum(CreditWallet.total_credits)).scalar()
        stats['total_credits'] = credit_sum if credit_sum else 0
        
        stats['total_executions'] = session.query(AgentExecution).count()
        stats['successful_executions'] = session.query(AgentExecution).filter(AgentExecution.status == 'completed').count()
        
        return stats
        
    except Exception as e:
        logger.error(f"Error getting dashboard stats: {str(e)}")
        return {}
    finally:
        session.close()


def get_recent_activity(limit=10):
    """
    Get recent system activity from multiple sources
    """
    session = SessionLocal()
    try:
        activities = []
        
        # 1. Document Uploads
        try:
            docs = session.query(Document).outerjoin(User)\
                .filter(Document.uploaded_at.isnot(None))\
                .order_by(desc(Document.uploaded_at)).limit(limit).all()
                
            for d in docs:
                activities.append({
                    'activity_type': 'document_upload',
                    'description': f'📄 Uploaded document: {d.document_name}',
                    'user_email': d.uploader.email if d.uploader else None,
                    'user_name': f"{d.uploader.first_name or ''} {d.uploader.last_name or ''}".strip() if d.uploader else None,
                    'timestamp': d.uploaded_at,
                    'severity': 'info'
                })
        except Exception as e:
            logger.warning(f"Error fetching document activities: {str(e)}")

        # 2. User Registrations
        try:
            users = session.query(User).filter(User.created_at.isnot(None))\
                .order_by(desc(User.created_at)).limit(limit).all()
                
            for u in users:
                activities.append({
                    'activity_type': 'user_registration',
                    'description': f'👤 New user registered: {u.email}',
                    'user_email': u.email,
                    'user_name': f"{u.first_name or ''} {u.last_name or ''}".strip(),
                    'timestamp': u.created_at,
                    'severity': 'success'
                })
        except Exception as e:
            logger.warning(f"Error fetching user activities: {str(e)}")

        # 3. Credit Activities
        try:
            credits = session.query(CreditLedger).outerjoin(User)\
                .filter(CreditLedger.created_at.isnot(None))\
                .order_by(desc(CreditLedger.created_at)).limit(limit).all()
                
            for c in credits:
                is_credit = c.entry_type and c.entry_type.upper() == 'CREDIT'
                activities.append({
                    'activity_type': 'credit_addition' if is_credit else 'credit_deduction',
                    'description': f"💰 Credits added: +{c.amount} credits" if is_credit else f"💳 Credits used: -{c.amount} credits",
                    'user_email': c.user.email if c.user else None,
                    'user_name': f"{c.user.first_name or ''} {c.user.last_name or ''}".strip() if c.user else None,
                    'timestamp': c.created_at,
                    'severity': 'success' if is_credit else 'primary'
                })
        except Exception as e:
            logger.warning(f"Error fetching credit activities: {str(e)}")

        # 4. Agent Executions
        try:
            agents = session.query(AgentExecution).outerjoin(ProcessingRun).outerjoin(Document, ProcessingRun.document_id == Document.id).outerjoin(User, Document.uploaded_by == User.id)\
                .filter(AgentExecution.completed_at.isnot(None))\
                .order_by(desc(AgentExecution.completed_at)).limit(limit).all()
                
            for a in agents:
                is_success = a.status == 'completed'
                user = None
                if a.processing_run and a.processing_run.document and a.processing_run.document.uploader:
                    user = a.processing_run.document.uploader
                
                activities.append({
                    'activity_type': 'agent_execution' if is_success else 'agent_failure',
                    'description': f"{'✅' if is_success else '❌'} Agent {'completed' if is_success else 'failed'}: {a.agent_key}",
                    'user_email': user.email if user else None,
                    'user_name': f"{user.first_name or ''} {user.last_name or ''}".strip() if user else None,
                    'timestamp': a.completed_at,
                    'severity': 'success' if is_success else 'error'
                })
        except Exception as e:
            logger.warning(f"Error fetching agent activities: {str(e)}")
            
        # Sort combined results
        try:
            # Normalize dates
            valid_activities = []
            for a in activities:
                ts = a.get('timestamp')
                if ts:
                    if hasattr(ts, 'tzinfo') and ts.tzinfo is not None:
                        a['timestamp'] = ts.replace(tzinfo=None)
                    valid_activities.append(a)
            
            valid_activities.sort(key=lambda x: x['timestamp'], reverse=True)
            return valid_activities[:limit]
            
        except Exception as sort_err:
             logger.error(f"Error sorting activities: {str(sort_err)}")
             return activities[:limit]
        
    except Exception as e:
        logger.error(f"Error getting recent activity: {str(e)}")
        return []
    finally:
        session.close()

