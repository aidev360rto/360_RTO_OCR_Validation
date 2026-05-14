"""
Audit Service Module
Provides functionality for logging and retrieving system audit logs

Action Types:
- LOGIN: User login
- LOGOUT: User logout
- LOGIN_FAILED: Failed login attempt
- PASSWORD_CHANGE: Password changed
- ROLE_CHANGE: Role changed
- CREDIT_ADD: Credits added
- CREDIT_DEDUCT: Credits deducted
- ACCESS_DENIED: Access denied
- USER_TRACKING: User tracking

Module Names:
- AUTH: Authentication module
- USERS: User management
- DOCUMENTS: Document management
- CREDITS: Credit system
- ADMIN: Admin actions
- SETTINGS: Settings changes
"""
import uuid
import logging
import json
from datetime import datetime, timedelta
from typing import Optional, List, Dict, Any
from sqlalchemy import desc, func, or_
from database.engine import SessionLocal
from database.models import SystemAuditLog, User

logger = logging.getLogger(__name__)

# Constants
DEFAULT_RETENTION_DAYS = 180  # 6 months
ACTION_TYPES = {
    # Authentication
    'LOGIN': 'AUTH',
    'LOGOUT': 'AUTH',
    'LOGIN_FAILED': 'AUTH',
    'PASSWORD_CHANGE': 'AUTH',
    'PASSWORD_RESET': 'AUTH',
    'PASSWORD_RESET_REQUEST': 'AUTH',
    
    # User Management
    'USER_CREATE': 'USERS',
    'USER_UPDATE': 'USERS',
    'USER_DELETE': 'USERS',
    'USER_ACTIVATE': 'USERS',
    'USER_DEACTIVATE': 'USERS',
    'ROLE_CHANGE': 'USERS',
    'USER_TRACKING': 'USERS',
    
    # Documents
    'DOCUMENT_UPLOAD': 'DOCUMENTS',
    'DOCUMENT_DELETE': 'DOCUMENTS',
    'DOCUMENT_DOWNLOAD': 'DOCUMENTS',
    # 'DOCUMENT_VIEW': 'DOCUMENTS',
    'VALIDATION_FAILED': 'DOCUMENTS',
    'VALIDATION_SUCCESS': 'DOCUMENTS',
    'DEMO_GENERATE': 'DOCUMENTS',
    
    # Credits & Payments
    'CREDIT_ADD': 'CREDITS',
    'CREDIT_DEDUCT': 'CREDITS',
    # 'CREDIT_PURCHASE_SUCCESS': 'CREDITS',
    'CREDIT_PURCHASE_FAILED': 'CREDITS',
    'PAYMENT_INITIATED': 'PAYMENTS',
    'PAYMENT_SUCCESS': 'PAYMENTS',
    'MANUAL_PAYMENT_REQUESTED': 'PAYMENTS',
    'MANUAL_PAYMENT_TRANSACTION_SUBMITTED': 'PAYMENTS',
    'MANUAL_PAYMENT_CANCELLED': 'PAYMENTS',
    
    # Admin
    # 'ADMIN_ACTION': 'ADMIN',
    'ACCESS_DENIED': 'ADMIN',
    'SECURITY_ALERT': 'ADMIN',
    
    # Settings
    # 'SETTINGS_UPDATE': 'SETTINGS',
    
    # Subscription
    'SUBSCRIPTION_CREATE': 'SUBSCRIPTION',
    'SUBSCRIPTION_CANCELLED': 'SUBSCRIPTION',
    'SUBSCRIPTION_UPDATE': 'SUBSCRIPTION',
    'SUBSCRIPTION_RENEWAL': 'SUBSCRIPTION',
    'SUBSCRIPTION_EXPIRED': 'SUBSCRIPTION',
    'SUBSCRIPTION_UPGRADE_SUCCESS': 'SUBSCRIPTION',
    'SUBSCRIPTION_UPGRADE_FAILED': 'SUBSCRIPTION',
    'SUBSCRIPTION_DOWNGRADE_SCHEDULED': 'SUBSCRIPTION',
    'SUBSCRIPTION_CREDIT_EXPIRED': 'SUBSCRIPTION',
    'STRIPE_CUSTOMER_LINKED': 'ACCOUNTS',
    
}


def log_audit(
    user_id: Optional[str],
    action_type: str,
    description: str,
    ip_address: Optional[str] = None,
    user_agent: Optional[str] = None,
    metadata: Optional[Dict[str, Any]] = None
) -> bool:
    """
    Log an audit event to the system_audit_logs table using SQLAlchemy
    """
    session = SessionLocal()
    try:
        # Get module name from action type
        module_name = ACTION_TYPES.get(action_type, 'UNKNOWN')
        
        # Convert user_id string to UUID if present
        uid = uuid.UUID(user_id) if user_id and isinstance(user_id, str) else user_id
        
        new_log = SystemAuditLog(
            user_id=uid,
            action_type=action_type,
            module_name=module_name,
            description=description,
            ip_address=ip_address,
            user_agent=user_agent,
            log_metadata=metadata
        )
        
        session.add(new_log)
        session.commit()
        
        logger.info(f"Audit log: {action_type} by user {user_id}")
        return True
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error logging audit event: {str(e)}")
        return False
    finally:
        session.close()


def get_audit_logs(
    limit: int = 100,
    offset: int = 0,
    user_id: Optional[str] = None,
    action_type: Optional[str] = None,
    module_name: Optional[str] = None,
    start_date: Optional[str] = None,
    end_date: Optional[str] = None,
    search: Optional[str] = None,
    status: Optional[str] = None,
    organization_id: Optional[str] = None
) -> tuple[List[Dict[str, Any]], int]:
    """
    Get audit logs with filtering and pagination using SQLAlchemy
    """
    session = SessionLocal()
    try:
        query = session.query(
            SystemAuditLog.id,
            SystemAuditLog.user_id,
            SystemAuditLog.action_type,
            SystemAuditLog.module_name,
            SystemAuditLog.description,
            SystemAuditLog.ip_address,
            SystemAuditLog.user_agent,
            SystemAuditLog.log_metadata,
            SystemAuditLog.created_at,
            User.email.label('user_email'),
            User.first_name,
            User.last_name
        ).outerjoin(User, SystemAuditLog.user_id == User.id)
        
        if organization_id:
            query = query.filter(User.organization_id == organization_id)
        
        # Apply filters
        if user_id:
            query = query.filter(SystemAuditLog.user_id == user_id)
        
        if action_type:
            query = query.filter(SystemAuditLog.action_type == action_type)
        
        if module_name:
            query = query.filter(SystemAuditLog.module_name == module_name)
        
        if start_date:
            try:
                dt_start = datetime.fromisoformat(start_date)
                query = query.filter(SystemAuditLog.created_at >= dt_start)
            except (ValueError, TypeError):
                pass
        
        if end_date:
            try:
                # Include the end of the day for date-only strings
                dt_end = datetime.fromisoformat(end_date)
                if len(end_date) <= 10:  # YYYY-MM-DD
                    dt_end = dt_end.replace(hour=23, minute=59, second=59)
                query = query.filter(SystemAuditLog.created_at <= dt_end)
            except (ValueError, TypeError):
                pass
        
        if search:
            search = search.strip()
            search_term = f"%{search}%"
            query = query.filter(
                or_(
                    SystemAuditLog.description.ilike(search_term),
                    SystemAuditLog.action_type.ilike(search_term),
                    SystemAuditLog.module_name.ilike(search_term),
                    User.email.ilike(search_term)
                )
            )

        if status:
            # We categorize actions ending in _FAILED or DENIED as failures
            # Others are considered successes
            failure_patterns = ['%_FAILED', '%_DENIED', 'ACCESS_DENIED']
            if status == 'failure':
                query = query.filter(
                    or_(*[SystemAuditLog.action_type.ilike(p) for p in failure_patterns])
                )
            elif status == 'success':
                for p in failure_patterns:
                    query = query.filter(~SystemAuditLog.action_type.ilike(p))
        
        # Get total count before pagination
        total = query.count()
        
        # Apply pagination and sorting
        logs_rows = query.order_by(desc(SystemAuditLog.created_at)).limit(limit).offset(offset).all()
        
        # Convert to list of dicts
        logs = []
        for row in logs_rows:
            log_dict = {
                'id': str(row.id),
                'user_id': str(row.user_id) if row.user_id else None,
                'action_type': row.action_type,
                'module_name': row.module_name,
                'description': row.description,
                'ip_address': row.ip_address,
                'user_agent': row.user_agent,
                'metadata': row.log_metadata,
                'created_at': row.created_at.isoformat() if row.created_at else None,
                'user_email': row.user_email,
                'first_name': row.first_name,
                'last_name': row.last_name
            }
            logs.append(log_dict)
            
        return logs, total
        
    except Exception as e:
        logger.error(f"Error getting audit logs: {str(e)}")
        return [], 0
    finally:
        session.close()


def get_audit_log_by_id(log_id: str, organization_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """
    Get a single audit log by ID using SQLAlchemy.
    When organization_id is provided, only returns the log if the user belongs to that organization.
    """
    session = SessionLocal()
    try:
        query = session.query(
            SystemAuditLog.id,
            SystemAuditLog.user_id,
            SystemAuditLog.action_type,
            SystemAuditLog.module_name,
            SystemAuditLog.description,
            SystemAuditLog.ip_address,
            SystemAuditLog.user_agent,
            SystemAuditLog.log_metadata,
            SystemAuditLog.created_at,
            User.email.label('user_email'),
            User.first_name,
            User.last_name
        ).outerjoin(User, SystemAuditLog.user_id == User.id)\
         .filter(SystemAuditLog.id == log_id)
        if organization_id:
            query = query.filter(User.organization_id == organization_id)
        row = query.first()
        
        if not row:
            return None
            
        return {
            'id': str(row.id),
            'user_id': str(row.user_id) if row.user_id else None,
            'action_type': row.action_type,
            'module_name': row.module_name,
            'description': row.description,
            'ip_address': row.ip_address,
            'user_agent': row.user_agent,
            'metadata': row.log_metadata,
            'created_at': row.created_at.isoformat() if row.created_at else None,
            'user_email': row.user_email,
            'first_name': row.first_name,
            'last_name': row.last_name
        }
        
    except Exception as e:
        logger.error(f"Error getting audit log by ID: {str(e)}")
        return None
    finally:
        session.close()


def cleanup_old_logs(retention_days: int = DEFAULT_RETENTION_DAYS) -> int:
    """
    Delete logs older than specified retention period using SQLAlchemy
    """
    session = SessionLocal()
    try:
        cutoff_date = datetime.utcnow() - timedelta(days=retention_days)
        
        # Count and then delete
        to_delete = session.query(SystemAuditLog).filter(SystemAuditLog.created_at < cutoff_date)
        deleted_count = to_delete.count()
        
        to_delete.delete(synchronize_session=False)
        session.commit()
        
        logger.info(f"Cleaned up {deleted_count} audit logs older than {retention_days} days")
        return deleted_count
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error cleaning up old logs: {str(e)}")
        return 0
    finally:
        session.close()


def get_audit_stats(days: int = 30, organization_id: Optional[str] = None) -> Dict[str, Any]:
    """
    Get audit statistics for the specified number of days using SQLAlchemy
    """
    session = SessionLocal()
    try:
        start_date = datetime.utcnow() - timedelta(days=days)
        base_filter = SystemAuditLog.created_at >= start_date
        # RBAC: restrict to organization scope
        if organization_id:
            base_query = session.query(SystemAuditLog).join(User, SystemAuditLog.user_id == User.id).filter(
                base_filter, User.organization_id == organization_id
            )
        else:
            base_query = session.query(SystemAuditLog).filter(base_filter)
        
        # Total count
        total = base_query.count() if not organization_id else session.query(SystemAuditLog).join(
            User, SystemAuditLog.user_id == User.id
        ).filter(base_filter, User.organization_id == organization_id).count()
        
        # Action type counts
        action_query = session.query(
            SystemAuditLog.action_type, 
            func.count(SystemAuditLog.id).label('count')
        ).filter(base_filter)
        if organization_id:
            action_query = action_query.join(User, SystemAuditLog.user_id == User.id).filter(User.organization_id == organization_id)
        action_results = action_query.group_by(SystemAuditLog.action_type).order_by(desc('count')).all()
        
        # Module counts
        module_query = session.query(
            SystemAuditLog.module_name, 
            func.count(SystemAuditLog.id).label('count')
        ).filter(base_filter)
        if organization_id:
            module_query = module_query.join(User, SystemAuditLog.user_id == User.id).filter(User.organization_id == organization_id)
        module_results = module_query.group_by(SystemAuditLog.module_name).order_by(desc('count')).all()
        
        # Daily counts
        daily_query = session.query(
            func.date(SystemAuditLog.created_at).label('date'),
            func.count(SystemAuditLog.id).label('count')
        ).filter(base_filter)
        if organization_id:
            daily_query = daily_query.join(User, SystemAuditLog.user_id == User.id).filter(User.organization_id == organization_id)
        daily_results_raw = daily_query.group_by(func.date(SystemAuditLog.created_at)).order_by(desc('date')).all()
        
        # Convert daily results to list of dicts with string dates
        daily_results = []
        for r in daily_results_raw:
            daily_results.append({
                'date': str(r.date),
                'count': r.count
            })
        
        # Active users count (unique user IDs in the period)
        active_users_query = session.query(func.count(SystemAuditLog.user_id.distinct()))\
            .filter(SystemAuditLog.created_at >= start_date)\
            .filter(SystemAuditLog.user_id != None)
        if organization_id:
            active_users_query = active_users_query.join(User, SystemAuditLog.user_id == User.id).filter(User.organization_id == organization_id)
        active_users_count = active_users_query.scalar()

        # Active accounts count (total users with status='active')
        active_accounts_query = session.query(func.count(User.id)).filter(User.status == 'active')
        if organization_id:
            active_accounts_query = active_accounts_query.filter(User.organization_id == organization_id)
        active_accounts_count = active_accounts_query.scalar()
        
        return {
            'total': total,
            'active_users': active_users_count,
            'active_accounts': active_accounts_count,
            'action_types': {r.action_type: r.count for r in action_results},
            'modules': {r.module_name: r.count for r in module_results},
            'daily': daily_results
        }
        
    except Exception as e:
        logger.error(f"Error getting audit stats: {str(e)}")
        return {
            'total': 0,
            'active_users': 0,
            'active_accounts': 0,
            'action_types': {},
            'modules': {},
            'daily': []
        }
    finally:
        session.close()


def get_action_types() -> List[str]:
    """Get list of all action types"""
    return list(ACTION_TYPES.keys())


def get_module_names() -> List[str]:
    """Get list of all module names"""
    return list(set(ACTION_TYPES.values()))
