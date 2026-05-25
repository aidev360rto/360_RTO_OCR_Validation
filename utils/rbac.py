"""
Role-Based Access Control (RBAC) Module
Provides decorators and utilities for role-based authorization
"""
import logging
from functools import wraps
from flask import request, redirect, url_for, flash, jsonify
from utils.token_service import validate_access_token
from utils.user_service import get_user_by_id, get_role_by_id

logger = logging.getLogger(__name__)


def get_user_role(user_id):
    """
    Get user role name by user ID
    
    Args:
        user_id: User UUID
    
    Returns:
        str: Role name (lowercase) or None if not found
    """
    try:
        user = get_user_by_id(user_id)
        if not user:
            return None
        
        role = get_role_by_id(user.get('role_id'))
        return role.get('slug') if role else None
    except Exception as e:
        logger.error(f"Error getting user role: {str(e)}")
        return None


def is_super_admin(user_id):
    """
    Check if user has super admin role
    
    Args:
        user_id: User UUID
    
    Returns:
        bool: True if user is super_admin
    """
    role = get_user_role(user_id)
    return role == 'super_admin' if role else False


def is_admin(user_id):
    """
    Check if user has admin or super admin role
    
    Args:
        user_id: User UUID
    
    Returns:
        bool: True if user is admin, administrator, or super_admin
    """
    role = get_user_role(user_id)
    return role in ['admin', 'administrator', 'super_admin'] if role else False


def admin_required(f):
    """
    Decorator to require admin role for route access
    Automatically handles both page and API requests
    
    Usage:
        @app.route('/admin/users')
        @admin_required
        def admin_users():
            return render_template('admin_users.html')
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Get and validate access token
        auth_header = request.headers.get('Authorization', '')
        bearer_token = auth_header.split(' ', 1)[1].strip() if auth_header.lower().startswith('bearer ') else None
        access_token = bearer_token or request.cookies.get('access_token')
        
        if not access_token:
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Authentication required'}), 401
            flash('You must be logged in to access this page.', 'error')
            return redirect(url_for('login'))
        
        is_valid, payload, error = validate_access_token(access_token)
        
        if not is_valid:
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Invalid or expired token'}), 401
            flash('Session expired. Please login again.', 'error')
            return redirect(url_for('login'))
        
        # Get user ID from token
        user_id = payload.get('id')
        if not user_id:
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Invalid token payload'}), 401
            flash('Invalid authentication. Please login again.', 'error')
            return redirect(url_for('login'))
        
        # Check if user is admin
        if not is_admin(user_id):
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Admin access required'}), 403
            flash('Access denied. Admin privileges required.', 'error')
            return redirect(url_for('dashboard'))
        
        # User is authenticated and has admin role
        return f(*args, **kwargs)
    
    return decorated_function


def roles_required(*required_roles):
    """
    Decorator to require specific roles for route access
    Supports multiple roles (user needs at least one)
    
    Args:
        *required_roles: Variable number of role names (case-insensitive)
    
    Usage:
        @app.route('/assessor/dashboard')
        @roles_required('admin', 'assessor')
        def assessor_dashboard():
            return render_template('assessor_dashboard.html')
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            # Get and validate access token
            auth_header = request.headers.get('Authorization', '')
            bearer_token = auth_header.split(' ', 1)[1].strip() if auth_header.lower().startswith('bearer ') else None
            access_token = bearer_token or request.cookies.get('access_token')
            
            if not access_token:
                if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                    return jsonify({'error': 'Authentication required'}), 401
                flash('You must be logged in to access this page.', 'error')
                return redirect(url_for('login'))
            
            is_valid, payload, error = validate_access_token(access_token)
            
            if not is_valid:
                if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                    return jsonify({'error': 'Invalid or expired token'}), 401
                flash('Session expired. Please login again.', 'error')
                return redirect(url_for('login'))
            
            # Get user ID from token
            user_id = payload.get('id')
            if not user_id:
                if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                    return jsonify({'error': 'Invalid token payload'}), 401
                flash('Invalid authentication. Please login again.', 'error')
                return redirect(url_for('login'))
            
            # Get user role
            user_role = get_user_role(user_id)
            if not user_role:
                if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                    return jsonify({'error': 'User role not found'}), 403
                flash('Access denied. User role not found.', 'error')
                return redirect(url_for('dashboard'))
            
            # Check if user has one of the required roles
            normalized_required = [role.lower() for role in required_roles]
            if user_role not in normalized_required:
                if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                    return jsonify({'error': f'Access denied. Required roles: {", ".join(required_roles)}'}), 403
                flash('Access denied. Insufficient privileges.', 'error')
                return redirect(url_for('dashboard'))
            
            # User is authenticated and has required role
            return f(*args, **kwargs)
        
        return decorated_function
    return decorator


def super_admin_required(f):
    """
    Decorator to require super admin role for route access
    Super admins have platform-wide access across all organizations
    
    Usage:
        @app.route('/admin/super/settings')
        @super_admin_required
        def super_admin_settings():
            return render_template('super_admin_settings.html')
    """
    @wraps(f)
    def decorated_function(*args, **kwargs):
        # Get and validate access token
        auth_header = request.headers.get('Authorization', '')
        bearer_token = auth_header.split(' ', 1)[1].strip() if auth_header.lower().startswith('bearer ') else None
        access_token = bearer_token or request.cookies.get('access_token')
        
        if not access_token:
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Authentication required'}), 401
            flash('You must be logged in to access this page.', 'error')
            return redirect(url_for('login'))
        
        is_valid, payload, error = validate_access_token(access_token)
        
        if not is_valid:
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Invalid or expired token'}), 401
            flash('Session expired. Please login again.', 'error')
            return redirect(url_for('login'))
        
        # Get user ID from token
        user_id = payload.get('id')
        if not user_id:
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Invalid token payload'}), 401
            flash('Invalid authentication. Please login again.', 'error')
            return redirect(url_for('login'))
        
        # Check if user is super admin
        if not is_super_admin(user_id):
            if request.is_json or 'application/json' in request.headers.get('Accept', ''):
                return jsonify({'error': 'Super admin access required'}), 403
            flash('Access denied. Super admin privileges required.', 'error')
            return redirect(url_for('admin.admin_dashboard') if is_admin(user_id) else url_for('dashboard'))
        
        # User is authenticated and has super admin role
        return f(*args, **kwargs)
    
    return decorated_function


def get_current_user_role():
    """
    Get the role of the currently authenticated user
    
    Returns:
        str: Role name (lowercase) or None if not authenticated
    """
    try:
        auth_header = request.headers.get('Authorization', '')
        bearer_token = auth_header.split(' ', 1)[1].strip() if auth_header.lower().startswith('bearer ') else None
        access_token = bearer_token or request.cookies.get('access_token')
        if not access_token:
            return None
        
        is_valid, payload, error = validate_access_token(access_token)
        if not is_valid:
            return None
        
        user_id = payload.get('id')
        if not user_id:
            return None
        
        return get_user_role(user_id)
    except Exception as e:
        logger.error(f"Error getting current user role: {str(e)}")
        return None


def get_role_based_redirect(role_name):
    """
    Get the appropriate redirect URL based on user role
    
    Args:
        role_name: User's role name
    
    Returns:
        str: URL to redirect to (admin dashboard for admins, regular dashboard for others)
    """
    if role_name and role_name.lower() in ['admin', 'administrator', 'super_admin']:
        return url_for('admin.admin_dashboard')
    return url_for('dashboard')

