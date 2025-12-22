"""
User Service Module
Handles user-related database operations
"""
import re
import logging
from werkzeug.security import generate_password_hash, check_password_hash
from typing import Optional, Dict, Any
from utils.database import execute_query, execute_update, get_db_connection

logger = logging.getLogger(__name__)


def validate_email(email: str) -> bool:
    """
    Validate email format
    
    Args:
        email: Email address to validate
    
    Returns:
        bool: True if email is valid, False otherwise
    """
    if not email or not isinstance(email, str):
        return False
    
    email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(email_pattern, email.strip()))


def validate_password(password: str) -> tuple:
    """
    Validate password strength
    
    Args:
        password: Password to validate
    
    Returns:
        tuple: (is_valid, error_message)
    """
    if not password:
        return False, "Password is required"
    
    if len(password) < 8:
        return False, "Password must be at least 8 characters long"
    
    if len(password) > 128:
        return False, "Password must be less than 128 characters"
    
    # Check for at least one uppercase letter
    if not re.search(r'[A-Z]', password):
        return False, "Password must contain at least one uppercase letter"
    
    # Check for at least one lowercase letter
    if not re.search(r'[a-z]', password):
        return False, "Password must contain at least one lowercase letter"
    
    # Check for at least one digit
    if not re.search(r'\d', password):
        return False, "Password must contain at least one number"
    
    return True, ""


def get_user_by_email(email: str) -> Optional[Dict[str, Any]]:
    """
    Get user by email from database
    
    Args:
        email: User email address
    
    Returns:
        dict: User data if found, None otherwise
    """
    try:
        email = email.strip().lower()
        result = execute_query(
            "SELECT id, email, password, first_name, last_name, status, role, created_at, updated_at FROM users WHERE email = %s",
            (email,)
        )
        return result[0] if result else None
    except Exception as e:
        logger.error(f"Error getting user by email: {str(e)}")
        return None


def get_user_by_id(user_id: int) -> Optional[Dict[str, Any]]:
    """
    Get user by ID from database
    
    Args:
        user_id: User ID
    
    Returns:
        dict: User data if found, None otherwise
    """
    try:
        result = execute_query(
            "SELECT id, email, password, first_name, last_name, status, role, created_at, updated_at FROM users WHERE id = %s",
            (user_id,)
        )
        return result[0] if result else None
    except Exception as e:
        logger.error(f"Error getting user by ID: {str(e)}")
        return None


def create_user(email: str, password: str, first_name: str = None, last_name: str = None, status: str = 'active', role: str = 'user') -> tuple:
    """
    Create a new user in the database
    
    Args:
        email: User email address
        password: Plain text password (will be hashed)
        first_name: User first name (optional)
        last_name: User last name (optional)
        status: User status (default: 'active')
        role: User role (default: 'user')
    
    Returns:
        tuple: (success, user_data, error_message)
    """
    try:
        email = email.strip().lower()
        first_name = first_name.strip() if first_name else None
        last_name = last_name.strip() if last_name else None
        status = status.strip() if status else 'active'
        role = role.strip() if role else 'user'
        
        # Check if user already exists
        existing_user = get_user_by_email(email)
        if existing_user:
            return False, None, "User with this email already exists"
        
        # Hash password
        password_hash = generate_password_hash(password)
        
        # Insert user into database
        with get_db_connection() as conn:
            cursor = conn.cursor()
            try:
                cursor.execute(
                    """INSERT INTO users (email, password, first_name, last_name, status, role) 
                       VALUES (%s, %s, %s, %s, %s, %s) RETURNING id, email, first_name, last_name, status, role, created_at""",
                    (email, password_hash, first_name, last_name, status, role)
                )
                user_data = cursor.fetchone()
                conn.commit()
                
                # Convert to dictionary
                user_dict = {
                    'id': user_data[0],
                    'email': user_data[1],
                    'first_name': user_data[2],
                    'last_name': user_data[3],
                    'status': user_data[4],
                    'role': user_data[5],
                    'created_at': user_data[6]
                }
                
                logger.info(f"User created successfully: {email}")
                return True, user_dict, ""
                
            except Exception as e:
                conn.rollback()
                error_msg = str(e)
                logger.error(f"Error creating user: {error_msg}")
                
                # Check for unique constraint violation
                if "unique constraint" in error_msg.lower() or "duplicate key" in error_msg.lower():
                    return False, None, "User with this email already exists"
                
                return False, None, f"Error creating user: {error_msg}"
            finally:
                cursor.close()
                
    except Exception as e:
        logger.error(f"Error in create_user: {str(e)}")
        return False, None, f"Error creating user: {str(e)}"


def verify_password(email: str, password: str) -> tuple:
    """
    Verify user password
    
    Args:
        email: User email address
        password: Plain text password to verify
    
    Returns:
        tuple: (is_valid, user_data) - user_data is None if invalid
    """
    try:
        user = get_user_by_email(email)
        if not user:
            return False, None
        
        if check_password_hash(user['password'], password):
            # Remove password from returned data
            user_data = {k: v for k, v in user.items() if k != 'password'}
            return True, user_data
        
        return False, None
        
    except Exception as e:
        logger.error(f"Error verifying password: {str(e)}")
        return False, None


def update_user(user_id: int, first_name: str = None, last_name: str = None, email: str = None) -> tuple:
    """
    Update user information
    
    Args:
        user_id: User ID
        first_name: New first name (optional)
        last_name: New last name (optional)
        email: New email (optional)
    
    Returns:
        tuple: (success, error_message)
    """
    try:
        updates = []
        params = []
        
        if first_name is not None:
            updates.append("first_name = %s")
            params.append(first_name.strip())
        
        if last_name is not None:
            updates.append("last_name = %s")
            params.append(last_name.strip())
        
        if email is not None:
            email = email.strip().lower()
            # Check if new email already exists
            existing = get_user_by_email(email)
            if existing and existing['id'] != user_id:
                return False, "Email already in use"
            updates.append("email = %s")
            params.append(email)
        
        if not updates:
            return False, "No fields to update"
        
        updates.append("updated_at = CURRENT_TIMESTAMP")
        params.append(user_id)
        
        query = f"UPDATE users SET {', '.join(updates)} WHERE id = %s"
        affected = execute_update(query, tuple(params))
        
        if affected > 0:
            return True, ""
        return False, "User not found"
        
    except Exception as e:
        logger.error(f"Error updating user: {str(e)}")
        return False, f"Error updating user: {str(e)}"


def change_password(email: str, old_password: str, new_password: str) -> tuple:
    """
    Change user password
    
    Args:
        email: User email address
        old_password: Current password
        new_password: New password
    
    Returns:
        tuple: (success, error_message)
    """
    try:
        # Verify old password
        is_valid, user = verify_password(email, old_password)
        if not is_valid:
            return False, "Invalid current password"
        
        # Validate new password
        is_valid, error_msg = validate_password(new_password)
        if not is_valid:
            return False, error_msg
        
        # Hash new password
        password_hash = generate_password_hash(new_password)
        
        # Update password
        affected = execute_update(
            "UPDATE users SET password = %s, updated_at = CURRENT_TIMESTAMP WHERE email = %s",
            (password_hash, email.strip().lower())
        )
        
        if affected > 0:
            logger.info(f"Password changed for user: {email}")
            return True, ""
        return False, "User not found"
        
    except Exception as e:
        logger.error(f"Error changing password: {str(e)}")
        return False, f"Error changing password: {str(e)}"

