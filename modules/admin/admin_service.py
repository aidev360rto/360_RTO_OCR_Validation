"""
Admin Service Module
Business logic for admin operations including user management,
document management, credit management, and analytics
"""
import logging
import uuid
from typing import Optional, Dict, Any, List, Tuple
from datetime import datetime, timedelta
from werkzeug.security import generate_password_hash
from utils.database import execute_query, execute_update, get_db_connection
from utils.user_service import get_user_by_email, get_all_roles, validate_email, validate_password
from utils.user_service import get_role_by_id
from utils.rbac import is_super_admin
logger = logging.getLogger(__name__)


# ===== User Management =====

def get_all_users(limit=100, offset=0, search=None, role_filter=None, status_filter=None, current_user_id=None):
    """
    Get paginated list of all users with optional filters
    
    Args:
        limit: Maximum number of users to return
        offset: Number of users to skip
        search: Search term for email, first_name, or last_name
        role_filter: Filter by role ID
        status_filter: Filter by status (active/inactive)
        current_user_id: Current user ID (for organization filtering)
    
    Returns:
        tuple: (users_list, total_count)
    """
    try:
        conditions = []
        params = []
        
        if search:
            conditions.append("(u.email ILIKE %s OR u.first_name ILIKE %s OR u.last_name ILIKE %s OR o.name ILIKE %s)")
            search_term = f"%{search}%"
            params.extend([search_term, search_term, search_term, search_term])
        
        if role_filter:
            conditions.append("u.role_id = %s")
            params.append(role_filter)
            
        if status_filter:
            conditions.append("u.status = %s")
            params.append(status_filter)
        
        if current_user_id:
            from utils.user_service import get_user_by_id
            from utils.rbac import is_super_admin
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("u.organization_id = %s")
                    params.append(current_user['organization_id'])
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        # Get total count
        count_query = f"""
            SELECT COUNT(*) as total
            FROM users u
            LEFT JOIN organizations o ON u.organization_id = o.id
            {where_clause}
        """
        count_result = execute_query(count_query, tuple(params))
        total_count = count_result[0]['total'] if count_result else 0
        
        # Get users with roles
        params.extend([limit, offset])
        query = f"""
            SELECT 
                u.id,
                u.email,
                u.first_name,
                u.last_name,
                u.phone,
                u.status,
                u.role_id,
                r.name as role_name,
                r.slug as role_slug,
                u.organization_id,
                o.name as organization_name,
                u.created_at,
                u.updated_at,
                COALESCE(cw.total_credits, 0) as total_credits,
                COALESCE(cw.used_credits, 0) as used_credits
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            LEFT JOIN organizations o ON u.organization_id = o.id
            LEFT JOIN credit_wallet cw ON u.id = cw.client_id
            {where_clause}
            ORDER BY o.name ASC, u.created_at DESC
            LIMIT %s OFFSET %s
        """
        
        users = execute_query(query, tuple(params))
        return users if users else [], total_count
        
    except Exception as e:
        logger.error(f"Error getting users: {str(e)}")
        return [], 0


def create_user_admin(email, password, first_name, last_name, role_id, status='active', current_user_id=None, organization_id=None):
    """
    Create a new user (admin function)
    
    Args:
        current_user_id: ID of the admin creating the user (for super admin check)
        organization_id: Organization ID for the new user (NULL for super admins)
    
    Returns:
        tuple: (success, user_data, error_message)
    """
    try:
        email = email.strip().lower()
        
        if get_user_by_email(email):
            return False, None, "User with this email already exists"
        
        if not validate_email(email):
            return False, None, "Invalid email format"
        
        is_valid, error_msg = validate_password(password)
        if not is_valid:
            return False, None, error_msg
        
        
        target_role = get_role_by_id(role_id)
        if target_role and target_role.get('slug') == 'super_admin':
            if not current_user_id or not is_super_admin(current_user_id):
                return False, None, "Only super admins can create other super admins"
            organization_id = None
        else:
            if organization_id is None and current_user_id:
                from utils.user_service import get_user_by_id
                current_user = get_user_by_id(current_user_id)
                if current_user:
                    organization_id = current_user.get('organization_id')
        
        password_hash = generate_password_hash(password)
        
        with get_db_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO users (email, password, first_name, last_name, status, role_id, organization_id)
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, email, first_name, last_name, status, role_id, organization_id, created_at
                    """,
                    (email, password_hash, first_name, last_name, status, role_id, organization_id)
                )
                row = cursor.fetchone()
                conn.commit()
        
        columns = [desc[0] for desc in cursor.description]
        user_data = dict(zip(columns, row)) if row else None
        
        logger.info(f"Admin created user: {email}")
        return True, user_data, ""
        
    except Exception as e:
        logger.error(f"Error creating user (admin): {str(e)}")
        return False, None, f"Error creating user: {str(e)}"


def update_user_admin(user_id, email=None, first_name=None, last_name=None, role_id=None, status=None):
    """
    Update user details (admin function)
    
    Returns:
        tuple: (success, error_message)
    """
    try:
        updates = []
        params = []
        
        if email is not None:
            email = email.strip().lower()
            if not validate_email(email):
                return False, "Invalid email format"
            updates.append("email = %s")
            params.append(email)
        
        if first_name is not None:
            updates.append("first_name = %s")
            params.append(first_name.strip())
        
        if last_name is not None:
            updates.append("last_name = %s")
            params.append(last_name.strip())
        
        if role_id is not None:
            updates.append("role_id = %s")
            params.append(role_id)
        
        if status is not None:
            updates.append("status = %s")
            params.append(status)
        
        if not updates:
            return False, "No fields to update"
        
        updates.append("updated_at = CURRENT_TIMESTAMP")
        params.append(user_id)
        
        query = f"UPDATE users SET {', '.join(updates)} WHERE id = %s"
        affected = execute_update(query, tuple(params))
        
        if affected > 0:
            logger.info(f"Admin updated user: {user_id}")
            return True, ""
        return False, "User not found"
        
    except Exception as e:
        logger.error(f"Error updating user (admin): {str(e)}")
        return False, f"Error updating user: {str(e)}"


def delete_user_admin(user_id):
    """
    Delete user (admin function)
    
    Returns:
        tuple: (success, error_message)
    """
    try:
        affected = execute_update("DELETE FROM users WHERE id = %s", (user_id,))
        
        if affected > 0:
            logger.info(f"Admin deleted user: {user_id}")
            return True, ""
        return False, "User not found"
        
    except Exception as e:
        logger.error(f"Error deleting user (admin): {str(e)}")
        return False, f"Error deleting user: {str(e)}"


def get_user_by_id_with_details(user_id):
    """
    Get a single user by ID with joined details (role, organization, credits)
    
    Args:
        user_id: User UUID
        
    Returns:
        dict: User data with details if found, None otherwise
    """
    try:
        query = """
            SELECT 
                u.id,
                u.email,
                u.first_name,
                u.last_name,
                u.phone,
                u.status,
                u.role_id,
                r.name as role_name,
                r.slug as role_slug,
                u.organization_id,
                o.name as organization_name,
                u.created_at,
                u.updated_at,
                COALESCE(cw.total_credits, 0) as total_credits,
                COALESCE(cw.used_credits, 0) as used_credits
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            LEFT JOIN organizations o ON u.organization_id = o.id
            LEFT JOIN credit_wallet cw ON u.id = cw.client_id
            WHERE u.id = %s
        """
        
        result = execute_query(query, (user_id,))
        return result[0] if result else None
        
    except Exception as e:
        logger.error(f"Error getting user by ID with details: {str(e)}")
        return None


def get_users_grouped_by_organization(search=None, role_filter=None, status_filter=None, current_user_id=None):
    """
    Get all users grouped by organization
    
    Args:
        search: Search term for email, first_name, or last_name
        role_filter: Filter by role ID
        status_filter: Filter by status (active/inactive)
        current_user_id: Current user ID (for organization filtering)
    
    Returns:
        list: List of organizations with their users
        [
            {
                'organization_id': uuid,
                'organization_name': str,
                'user_count': int,
                'users': [user_dict, ...]
            },
            ...
        ]
    """
    try:
        conditions = []
        params = []
        
        if search:
            conditions.append("(u.email ILIKE %s OR u.first_name ILIKE %s OR u.last_name ILIKE %s OR o.name ILIKE %s)")
            search_term = f"%{search}%"
            params.extend([search_term, search_term, search_term, search_term])
        
        if role_filter:
            conditions.append("u.role_id = %s")
            params.append(role_filter)
            
        if status_filter:
            conditions.append("u.status = %s")
            params.append(status_filter)
        
        if current_user_id:
            from utils.user_service import get_user_by_id
            from utils.rbac import is_super_admin
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("u.organization_id = %s")
                    params.append(current_user['organization_id'])
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        query = f"""
            SELECT 
                u.id,
                u.email,
                u.first_name,
                u.last_name,
                u.phone,
                u.status,
                u.role_id,
                r.name as role_name,
                r.slug as role_slug,
                u.organization_id,
                o.name as organization_name,
                u.created_at,
                u.updated_at,
                COALESCE(cw.total_credits, 0) as total_credits,
                COALESCE(cw.used_credits, 0) as used_credits
            FROM users u
            LEFT JOIN roles r ON u.role_id = r.id
            LEFT JOIN organizations o ON u.organization_id = o.id
            LEFT JOIN credit_wallet cw ON u.id = cw.client_id
            {where_clause}
            ORDER BY o.name ASC, u.created_at DESC
        """
        
        users = execute_query(query, tuple(params) if params else None)
        
        if not users:
            return []
        
        grouped = {}
        for user in users:
            org_id = user.get('organization_id')
            org_name = user.get('organization_name') or 'No Organization'
            
            if org_id not in grouped:
                grouped[org_id] = {
                    'organization_id': org_id,
                    'organization_name': org_name,
                    'user_count': 0,
                    'total_credits': 0,
                    'used_credits': 0,
                    'remaining_credits': 0,
                    'users': []
                }
            
            grouped[org_id]['users'].append(user)
            grouped[org_id]['user_count'] += 1
            grouped[org_id]['total_credits'] += user.get('total_credits', 0)
            grouped[org_id]['used_credits'] += user.get('used_credits', 0)
            grouped[org_id]['remaining_credits'] += (user.get('total_credits', 0) - user.get('used_credits', 0))
        
        result = list(grouped.values())
        result.sort(key=lambda x: x['organization_name'] or '')
        
        return result
        
    except Exception as e:
        logger.error(f"Error getting users grouped by organization: {str(e)}")
        return []



# ===== Document Management =====

def get_all_documents(limit=100, offset=0, search=None, user_filter=None, organization_filter=None, status_filter=None, current_user_id=None):

    """
    Get paginated list of all documents with optional filters
    
    Returns:
        tuple: (documents_list, total_count)
    """
    try:
        conditions = []
        params = []
        
        if search:
            conditions.append("(d.document_name ILIKE %s OR d.uoc_code ILIKE %s OR d.unit_title ILIKE %s OR u.email ILIKE %s OR u.first_name ILIKE %s OR u.last_name ILIKE %s OR o.name ILIKE %s)")
            search_term = f"%{search}%"
            params.extend([search_term, search_term, search_term, search_term, search_term, search_term, search_term])
        
        if user_filter:
            conditions.append("d.uploaded_by = %s")
            params.append(user_filter)
            
        if organization_filter:
            conditions.append("u.organization_id = %s")
            params.append(organization_filter)
        
        if status_filter:
            conditions.append("d.status = %s")
            params.append(status_filter)
        
        if current_user_id:
            from utils.rbac import is_super_admin
            from utils.user_service import get_user_by_id
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("u.organization_id = %s")
                    params.append(current_user['organization_id'])
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        # Get total count
        count_query = f"""
            SELECT COUNT(*) as total 
            FROM documents d 
            LEFT JOIN users u ON d.uploaded_by = u.id
            LEFT JOIN organizations o ON u.organization_id = o.id
            {where_clause}
        """
        count_result = execute_query(count_query, tuple(params))
        total_count = count_result[0]['total'] if count_result else 0
        
        # Get documents with user info
        params.extend([limit, offset])
        query = f"""
            SELECT 
                d.id,
                d.document_name,
                d.uoc_code,
                d.unit_title,
                d.document_type,
                d.document_size_mb,
                d.status,
                d.uploaded_by,
                u.email as uploaded_by_email,
                u.first_name || ' ' || u.last_name as uploaded_by_name,
                o.name as organization_name,
                d.uploaded_at,
                d.branding_profile_id
            FROM documents d
            LEFT JOIN users u ON d.uploaded_by = u.id
            LEFT JOIN organizations o ON u.organization_id = o.id
            {where_clause}
            ORDER BY d.uploaded_at DESC
            LIMIT %s OFFSET %s
        """
        
        documents = execute_query(query, tuple(params))
        return documents if documents else [], total_count
        
    except Exception as e:
        logger.error(f"Error getting documents: {str(e)}")
        return [], 0


def delete_document_admin(document_id):
    """
    Delete document and related data (admin function)
    
    Returns:
        tuple: (success, error_message)
    """
    try:
        # Delete document (cascade will handle related records)
        affected = execute_update("DELETE FROM documents WHERE id = %s", (document_id,))
        
        if affected > 0:
            logger.info(f"Admin deleted document: {document_id}")
            return True, ""
        return False, "Document not found"
        
    except Exception as e:
        logger.error(f"Error deleting document (admin): {str(e)}")
        return False, f"Error deleting document: {str(e)}"


# ===== Credit Management =====

def get_all_credit_wallets(limit=100, offset=0, current_user_id=None):
    """
    Get all credit wallets with user info
    
    Returns:
        tuple: (wallets_list, total_count)
    """
    try:
        conditions = []
        params = []
        
        if current_user_id:
            from utils.rbac import is_super_admin
            from utils.user_service import get_user_by_id
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("u.organization_id = %s")
                    params.append(current_user['organization_id'])
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        count_query = f"""
            SELECT COUNT(*) as total 
            FROM credit_wallet cw
            LEFT JOIN users u ON cw.client_id = u.id
            {where_clause}
        """
        count_result = execute_query(count_query, tuple(params) if params else None)
        total_count = count_result[0]['total'] if count_result else 0
        
        params.extend([limit, offset])
        query = f"""
            SELECT 
                cw.id,
                cw.client_id,
                u.email as user_email,
                u.first_name || ' ' || u.last_name as user_name,
                cw.total_credits,
                cw.used_credits,
                cw.available_credits,
                cw.expires_at,
                cw.created_at,
                cw.updated_at
            FROM credit_wallet cw
            LEFT JOIN users u ON cw.client_id = u.id
            {where_clause}
            ORDER BY cw.created_at DESC
            LIMIT %s OFFSET %s
        """
        
        wallets = execute_query(query, tuple(params))
        return wallets if wallets else [], total_count
        
    except Exception as e:
        logger.error(f"Error getting credit wallets: {str(e)}")
        return [], 0


def add_credits_to_user(user_id, credits, reason="Admin credit addition"):
    """
    Add credits to user wallet
    
    Returns:
        tuple: (success, error_message)
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cursor:
                # Check if wallet exists
                cursor.execute("SELECT id, available_credits FROM credit_wallet WHERE client_id = %s", (user_id,))
                wallet = cursor.fetchone()
                
                if wallet:
                    # Update existing wallet
                    new_balance = wallet[1] + credits
                    cursor.execute(
                        """
                        UPDATE credit_wallet 
                        SET available_credits = %s, 
                            total_credits = total_credits + %s,
                            updated_at = CURRENT_TIMESTAMP
                        WHERE client_id = %s
                        """,
                        (new_balance, credits, user_id)
                    )
                else:
                    # Create new wallet
                    cursor.execute(
                        """
                        INSERT INTO credit_wallet (client_id, total_credits, used_credits, available_credits)
                        VALUES (%s, %s, 0, %s)
                        """,
                        (user_id, credits, credits)
                    )
                    cursor.execute("SELECT available_credits FROM credit_wallet WHERE client_id = %s", (user_id,))
                    new_balance = cursor.fetchone()[0]
                
                # Add ledger entry
                cursor.execute(
                    """
                    INSERT INTO credit_ledger (client_id, entry_type, amount, reason, balance_after)
                    VALUES (%s, 'credit', %s, %s, %s)
                    """,
                    (user_id, credits, reason, new_balance)
                )
                
                conn.commit()
        
        logger.info(f"Admin added {credits} credits to user {user_id}")
        return True, ""
        
    except Exception as e:
        logger.error(f"Error adding credits: {str(e)}")
        return False, f"Error adding credits: {str(e)}"


def get_credit_ledger(user_id=None, limit=100, offset=0, current_user_id=None):
    """
    Get credit ledger entries
    
    Args:
        user_id: Filter by user ID (None for all)
        
    Returns:
        tuple: (ledger_entries, total_count)
    """
    try:
        conditions = []
        params = []
        
        if user_id:
            conditions.append("cl.client_id = %s")
            params.append(user_id)
            
        if current_user_id:
            from utils.rbac import is_super_admin
            from utils.user_service import get_user_by_id
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("u.organization_id = %s")
                    params.append(current_user['organization_id'])
                    
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        count_query = f"""
            SELECT COUNT(*) as total 
            FROM credit_ledger cl 
            LEFT JOIN users u ON cl.client_id = u.id
            {where_clause}
        """
        count_result = execute_query(count_query, tuple(params) if params else None)
        total_count = count_result[0]['total'] if count_result else 0
        
        params.extend([limit, offset])
        query = f"""
            SELECT 
                cl.id,
                cl.client_id,
                u.email as user_email,
                u.first_name || ' ' || u.last_name as user_name,
                cl.entry_type,
                cl.amount,
                cl.reason,
                cl.balance_after,
                cl.created_at
            FROM credit_ledger cl
            LEFT JOIN users u ON cl.client_id = u.id
            {where_clause}
            ORDER BY cl.created_at DESC
            LIMIT %s OFFSET %s
        """
        
        ledger = execute_query(query, tuple(params))
        return ledger if ledger else [], total_count
        
    except Exception as e:
        logger.error(f"Error getting credit ledger: {str(e)}")
        return [], 0


# ===== Agent Monitoring =====

def get_agent_executions(limit=100, offset=0, agent_filter=None, status_filter=None, current_user_id=None):
    """
    Get agent execution logs
    
    Returns:
        tuple: (executions_list, total_count)
    """
    try:
        conditions = []
        params = []
        
        if agent_filter:
            conditions.append("ae.agent_key = %s")
            params.append(agent_filter)
        
        if status_filter:
            conditions.append("ae.status = %s")
            params.append(status_filter)
            
        if current_user_id:
            from utils.rbac import is_super_admin
            from utils.user_service import get_user_by_id
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("u.organization_id = %s")
                    params.append(current_user['organization_id'])
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        count_query = f"""
            SELECT COUNT(*) as total 
            FROM agent_executions ae 
            LEFT JOIN processing_runs pr ON ae.processing_run_id = pr.id
            LEFT JOIN documents d ON pr.document_id = d.id
            LEFT JOIN users u ON d.uploaded_by = u.id
            {where_clause}
        """
        count_result = execute_query(count_query, tuple(params))
        total_count = count_result[0]['total'] if count_result else 0
        
        params.extend([limit, offset])
        query = f"""
            SELECT 
                ae.id,
                ae.processing_run_id,
                ae.agent_key,
                ae.execution_order,
                ae.status,
                ae.error_message,
                ae.retry_count,
                ae.model_used,
                ae.started_at,
                ae.completed_at,
                ae.created_at,
                pr.document_id,
                d.document_name,
                d.uoc_code
            FROM agent_executions ae
            LEFT JOIN processing_runs pr ON ae.processing_run_id = pr.id
            LEFT JOIN documents d ON pr.document_id = d.id
            {where_clause}
            ORDER BY ae.created_at DESC
            LIMIT %s OFFSET %s
        """
        
        executions = execute_query(query, tuple(params))
        return executions if executions else [], total_count
        
    except Exception as e:
        logger.error(f"Error getting agent executions: {str(e)}")
        return [], 0


def get_agent_statistics():
    """
    Get agent performance statistics
    
    Returns:
        dict: Statistics by agent
    """
    try:
        query = """
            SELECT 
                agent_key,
                COUNT(*) as total_executions,
                SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) as successful,
                SUM(CASE WHEN status = 'failed' THEN 1 ELSE 0 END) as failed,
                AVG(EXTRACT(EPOCH FROM (completed_at - started_at))) as avg_duration_seconds
            FROM agent_executions
            WHERE started_at IS NOT NULL AND completed_at IS NOT NULL
            GROUP BY agent_key
            ORDER BY agent_key
        """
        
        stats = execute_query(query)
        return stats if stats else []
        
    except Exception as e:
        logger.error(f"Error getting agent statistics: {str(e)}")
        return []


# ===== Analytics =====

def get_dashboard_stats(current_user_id=None):
    """
    Get dashboard overview statistics
    
    Returns:
        dict: Dashboard statistics
    """
    try:
        stats = {}
        conditions = []
        params = []
        
        if current_user_id:
            from utils.rbac import is_super_admin
            from utils.user_service import get_user_by_id
            
            if not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    conditions.append("organization_id = %s")
                    params.append(current_user['organization_id'])
        
        where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        user_where_clause = "WHERE " + " AND ".join(conditions) if conditions else ""
        
        if not current_user_id or is_super_admin(current_user_id):
            org_count = execute_query("SELECT COUNT(*) as count FROM organizations")
            stats['total_organizations'] = org_count[0]['count'] if org_count else 0
        else:
            stats['total_organizations'] = 1
            
        # Total users
        user_count = execute_query(f"SELECT COUNT(*) as count FROM users {user_where_clause}", tuple(params) if params else None)
        stats['total_users'] = user_count[0]['count'] if user_count else 0
        
        # Active users
        active_conditions = conditions + ["status = 'active'"]
        active_where = "WHERE " + " AND ".join(active_conditions)
        active_count = execute_query(f"SELECT COUNT(*) as count FROM users {active_where}", tuple(params) if params else None)
        stats['active_users'] = active_count[0]['count'] if active_count else 0
        
        # Total documents
        doc_conditions = []
        doc_params = []
        if current_user_id and not is_super_admin(current_user_id):
            current_user = get_user_by_id(current_user_id)
            if current_user and current_user.get('organization_id'):
                doc_conditions.append("u.organization_id = %s")
                doc_params.append(current_user['organization_id'])
        
        doc_where = "WHERE " + " AND ".join(doc_conditions) if doc_conditions else ""
        doc_query = f"""
            SELECT COUNT(*) as count 
            FROM documents d
            LEFT JOIN users u ON d.uploaded_by = u.id
            {doc_where}
        """
        doc_count = execute_query(doc_query, tuple(doc_params) if doc_params else None)
        stats['total_documents'] = doc_count[0]['count'] if doc_count else 0
        
        # Total credits distributed
        credit_query = f"""
            SELECT COALESCE(SUM(total_credits), 0) as total 
            FROM credit_wallet cw
            LEFT JOIN users u ON cw.client_id = u.id
            {doc_where}
        """
        credit_sum = execute_query(credit_query, tuple(doc_params) if doc_params else None)
        stats['total_credits'] = credit_sum[0]['total'] if credit_sum else 0
        
        # Total agent executions
        exec_query = f"""
            SELECT COUNT(*) as count 
            FROM agent_executions ae
            LEFT JOIN processing_runs pr ON ae.processing_run_id = pr.id
            LEFT JOIN documents d ON pr.document_id = d.id
            LEFT JOIN users u ON d.uploaded_by = u.id
            {doc_where}
        """
        exec_count = execute_query(exec_query, tuple(doc_params) if doc_params else None)
        stats['total_executions'] = exec_count[0]['count'] if exec_count else 0
        
        # Successful executions
        success_where = doc_where + (" AND " if doc_where else "WHERE ") + "ae.status = 'completed'"
        success_query = f"""
            SELECT COUNT(*) as count 
            FROM agent_executions ae
            LEFT JOIN processing_runs pr ON ae.processing_run_id = pr.id
            LEFT JOIN documents d ON pr.document_id = d.id
            LEFT JOIN users u ON d.uploaded_by = u.id
            {success_where}
        """
        success_count = execute_query(success_query, tuple(doc_params) if doc_params else None)
        stats['successful_executions'] = success_count[0]['count'] if success_count else 0
        
        return stats
        
    except Exception as e:
        logger.error(f"Error getting dashboard stats: {str(e)}")
        return {}


def get_recent_activity(limit=10, current_user_id=None):
    """
    Get recent system activity from multiple sources
    Fetches independently to ensure robustness if some tables are empty/missing
    
    Returns:
        list: Recent activity entries with type, description, user, and timestamp
    """
    try:
        activities = []
        
        # 1. Document Uploads
        try:
            doc_conditions = ["d.uploaded_at IS NOT NULL"]
            doc_params = []
            
            if current_user_id:
                from utils.rbac import is_super_admin
                from utils.user_service import get_user_by_id
                
                if not is_super_admin(current_user_id):
                    current_user = get_user_by_id(current_user_id)
                    if current_user and current_user.get('organization_id'):
                        doc_conditions.append("u.organization_id = %s")
                        doc_params.append(current_user['organization_id'])
            
            doc_where = "WHERE " + " AND ".join(doc_conditions)
            doc_params.append(limit)
            
            docs = execute_query(f"""
                SELECT 
                    'document_upload' as activity_type,
                    '📄 Uploaded document: ' || d.document_name as description,
                    u.email as user_email,
                    u.first_name || ' ' || u.last_name as user_name,
                    d.uploaded_at as timestamp,
                    'info' as severity
                FROM documents d
                LEFT JOIN users u ON d.uploaded_by = u.id
                {doc_where}
                ORDER BY d.uploaded_at DESC
                LIMIT %s
            """, tuple(doc_params))
            if docs:
                activities.extend(docs)
        except Exception as e:
            logger.warning(f"Error fetching document activities: {str(e)}")

        # 2. User Registrations
        try:
            user_conditions = ["u.created_at IS NOT NULL"]
            user_params = []
            
            if current_user_id and not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    user_conditions.append("u.organization_id = %s")
                    user_params.append(current_user['organization_id'])
                    
            user_where = "WHERE " + " AND ".join(user_conditions)
            user_params.append(limit)
            
            users = execute_query(f"""
                SELECT 
                    'user_registration' as activity_type,
                    '👤 New user registered: ' || u.email as description,
                    u.email as user_email,
                    u.first_name || ' ' || u.last_name as user_name,
                    u.created_at as timestamp,
                    'success' as severity
                FROM users u
                {user_where}
                ORDER BY u.created_at DESC
                LIMIT %s
            """, tuple(user_params))
            if users:
                activities.extend(users)
        except Exception as e:
            logger.warning(f"Error fetching user activities: {str(e)}")

        # 3. Credit Activities (Try/Catch in case table doesn't exist)
        try:
            credit_conditions = ["cl.created_at IS NOT NULL"]
            credit_params = []
            
            if current_user_id and not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    credit_conditions.append("u.organization_id = %s")
                    credit_params.append(current_user['organization_id'])
                    
            credit_where = "WHERE " + " AND ".join(credit_conditions)
            credit_params.append(limit)
            
            credits = execute_query(f"""
                SELECT 
                    CASE 
                        WHEN UPPER(cl.entry_type) = 'CREDIT' THEN 'credit_addition'
                        ELSE 'credit_deduction'
                    END as activity_type,
                    CASE 
                        WHEN UPPER(cl.entry_type) = 'CREDIT' THEN '💰 Credits added: +' || cl.amount || ' credits'
                        ELSE '💳 Credits used: -' || cl.amount || ' credits'
                    END as description,
                    u.email as user_email,
                    u.first_name || ' ' || u.last_name as user_name,
                    cl.created_at as timestamp,
                    CASE 
                        WHEN UPPER(cl.entry_type) = 'CREDIT' THEN 'success'
                        ELSE 'primary'
                    END as severity
                FROM credit_ledger cl
                LEFT JOIN users u ON cl.client_id = u.id
                {credit_where}
                ORDER BY cl.created_at DESC
                LIMIT %s
            """, tuple(credit_params))
            if credits:
                activities.extend(credits)

        except Exception as e:
            logger.warning(f"Error fetching credit activities: {str(e)}")

        # 4. Agent Executions (Try/Catch in case table doesn't exist)
        try:
            agent_conditions = ["ae.completed_at IS NOT NULL"]
            agent_params = []
            
            if current_user_id and not is_super_admin(current_user_id):
                current_user = get_user_by_id(current_user_id)
                if current_user and current_user.get('organization_id'):
                    agent_conditions.append("u.organization_id = %s")
                    agent_params.append(current_user['organization_id'])
                    
            agent_where = "WHERE " + " AND ".join(agent_conditions)
            agent_params.append(limit)
            
            agents = execute_query(f"""
                SELECT 
                    CASE 
                        WHEN ae.status = 'completed' THEN 'agent_execution'
                        ELSE 'agent_failure'
                    END as activity_type,
                    CASE 
                        WHEN ae.status = 'completed' THEN '✅ Agent completed: ' || ae.agent_key
                        ELSE '❌ Agent failed: ' || ae.agent_key
                    END as description,
                    u.email as user_email,
                    u.first_name || ' ' || u.last_name as user_name,
                    ae.completed_at as timestamp,
                    CASE 
                        WHEN ae.status = 'completed' THEN 'success'
                        ELSE 'error'
                    END as severity
                FROM agent_executions ae
                LEFT JOIN processing_runs pr ON ae.processing_run_id = pr.id
                LEFT JOIN documents d ON pr.document_id = d.id
                LEFT JOIN users u ON d.uploaded_by = u.id
                {agent_where}
                ORDER BY ae.completed_at DESC
                LIMIT %s
            """, tuple(agent_params))
            if agents:
                activities.extend(agents)
        except Exception as e:
            logger.warning(f"Error fetching agent activities: {str(e)}")
            
        
        # Sort combined results by timestamp descending
        try:
            # Ensure all timestamps are valid for sorting and handle timezone-aware/naive mismatch
            valid_activities = []
            for a in activities:
                ts = a.get('timestamp')
                if ts:
                    # Normalize timezone: convert aware to naive for consistent comparison
                    # This prevents "can't compare offset-naive and offset-aware datetimes" errors
                    if hasattr(ts, 'tzinfo') and ts.tzinfo is not None:
                        a['timestamp'] = ts.replace(tzinfo=None)
                    valid_activities.append(a)
            
            activities = valid_activities
            activities.sort(key=lambda x: x['timestamp'], reverse=True)
            
        except Exception as sort_err:
             logger.error(f"Error sorting activities: {str(sort_err)}")
             # Fallback: list remains unsorted or partially sorted, but doesn't crash
        
        # Return only requested limit
        return activities[:limit]
        
    except Exception as e:
        logger.error(f"Error getting recent activity: {str(e)}")
        # Return at least document uploads if everything else fails
        return []

# ===== Organization Management =====

def get_all_organizations():
    """
    Get all organizations for filter dropdowns
    
    Returns:
        list: List of organization dicts
    """
    try:
        return execute_query("SELECT id, name FROM organizations ORDER BY name ASC")
    except Exception as e:
        logger.error(f"Error getting organizations: {str(e)}")
        return []
