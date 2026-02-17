"""
User Service Module
Handles user-related database operations
"""
import re, jwt
import logging
import uuid
from werkzeug.security import generate_password_hash, check_password_hash
from typing import Optional, Dict, Any,Tuple
import psycopg2
from psycopg2 import errors, errorcodes
from utils.database import execute_query, execute_update, get_db_connection
from utils.db_schemas import UsersModel
from datetime import datetime, timedelta, UTC
from flask import current_app, request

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
    
    # if len(password) < 8:
    #     return False, "Password must be at least 8 characters long"
    
    # if len(password) > 128:
    #     return False, "Password must be less than 128 characters"
    
    # Check for at least one uppercase letter
    # if not re.search(r'[A-Z]', password):
    #     return False, "Password must contain at least one uppercase letter"
    
    # Check for at least one lowercase letter
    # if not re.search(r'[a-z]', password):
    #     return False, "Password must contain at least one lowercase letter"
    
    # Check for at least one digit
    # if not re.search(r'\d', password):
    #     return False, "Password must contain at least one number"
    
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
            "SELECT id, email, password, first_name, last_name, phone, status, role_id, organization_id, created_at, updated_at FROM users WHERE email = %s",
            (email,)
        )
        if result:
            try:
                user_model = UsersModel(**result[0])
                return user_model.dict()
            except Exception as e:
                logger.warning(f"UsersModel validation failed for get_user_by_email: {str(e)}")
                return result[0]
        return None
    except Exception as e:
        logger.error(f"Error getting user by email: {str(e)}")
        return None

def get_role_by_name(role_name: str) -> Optional[Dict[str, Any]]:
    """
    Get role by name from database

    Args:
        role_name: Role name (e.g. admin, assessor, student, user)

    Returns:
        dict: Role data if found, None otherwise
    """
    try:
        role_name = role_name.strip()

        result = execute_query(
            """
            SELECT 
                id,
                name,
                slug,
                description, 
                created_at
            FROM roles
            WHERE LOWER(name) = LOWER(%s)
            """,
            (role_name,)
        )

        return result[0] if result else None

    except Exception as e:
        logger.error(f"Error getting role by name: {str(e)}")
        return None


def get_role_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    """
    Get role by slug from database

    Args:
        slug: Role slug (e.g. admin, super_admin, user)

    Returns:
        dict: Role data if found, None otherwise
    """
    try:
        slug = slug.strip()

        result = execute_query(
            """
            SELECT 
                id,
                name,
                slug,
                description, 
                created_at
            FROM roles
            WHERE LOWER(slug) = LOWER(%s)
            """,
            (slug,)
        )

        return result[0] if result else None

    except Exception as e:
        logger.error(f"Error getting role by slug: {str(e)}")
        return None
   
def get_role_by_id(role_id: int) -> Optional[Dict[str, Any]]:
    """
    Get role by ID from database

    Args:
        role_id: Role ID (foreign key)

    Returns:
        dict: Role data if found, None otherwise
    """
    try:
        if isinstance(role_id, uuid.UUID):
            role_id = str(role_id)
        result = execute_query(
            """
            SELECT
                id,
                name,
                slug,
                description,
                created_at
            FROM roles
            WHERE id = %s
            """,
            (role_id,)
        )

        return result[0] if result else None

    except Exception as e:
        logger.error(f"Error getting role by id: {str(e)}")
        return None

def get_all_roles() -> list:
    """
    Get all roles from database

    Returns:
        list: List of role dictionaries
    """
    try:
        result = execute_query(
            "SELECT id, name, slug, description, created_at FROM roles ORDER BY name ASC"
        )
        return result if result else []
    except Exception as e:
        logger.error(f"Error getting all roles: {str(e)}")
        return []

def get_organization_by_name(name: str) -> Optional[Dict[str, Any]]:
    """
    Get organization by name from database
    
    Args:
        name: Organization name
    
    Returns:
        dict: Organization data if found, None otherwise
    """
    try:
        result = execute_query(
            "SELECT id, name FROM organizations WHERE name = %s",
            (name,)
        )
        return result[0] if result else None
    except Exception as e:
        logger.error(f"Error getting organization by name: {str(e)}")
        return None
    

def get_current_user_id():
    from utils.token_service import validate_access_token
    
    access_token = request.cookies.get("access_token")
    if not access_token:
        return None

    try:
        is_valid, payload, error = validate_access_token(access_token)
        if is_valid:
            return payload.get("id")
        return None
    except Exception as e:
        print("Token Error:", e)
        return None
    
    
def get_user_by_id(user_id) -> Optional[Dict[str, Any]]:
    """
    Get user by ID from database
    
    Args:
        user_id: User ID
    
    Returns:
        dict: User data if found, None otherwise
    """
    try:
        result = execute_query(
            "SELECT id, email, password, first_name, last_name, status, role_id, organization_id, created_at, updated_at FROM users WHERE id = %s",
            (user_id,)
        )
        if result:
            try:
                user_model = UsersModel(**result[0])
                return user_model.dict()
            except Exception as e:
                logger.warning(f"UsersModel validation failed for get_user_by_id: {str(e)}")
                return result[0]
        return None
    except Exception as e:
        logger.error(f"Error getting user by ID: {str(e)}")
        return None


def create_user(
    email: str,
    password: str,
    role_id: str,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    phone: Optional[str] = None, 
    status: str = 'active',
    organization_id: Optional[str] = None
) -> tuple:
    """
    Create a new user in the database
    
    Args:
        email: User email address
        password: Plain text password (will be hashed)
        role_id: Role UUID (from roles table)
        first_name: User first name (optional)
        last_name: User last name (optional)
        phone : phone number if phone else None
        status: User status (default: 'active')
        
    
    Returns:
        tuple: (success, user_data, error_message)
    """
    try:
        email = email.strip().lower()
        first_name = first_name.strip() if first_name else None
        last_name = last_name.strip() if last_name else None
        phone = phone.strip() if phone else None
        status = status.strip() if status else 'active'

        # Check if user already exists
        if get_user_by_email(email):
            return False, None, "User with this email already exists"

        # Hash password
        password_hash = generate_password_hash(password)
        
        # Insert user into database
        with get_db_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO users (
                        email,
                        password,
                        first_name,
                        last_name,
                        phone,
                        status,
                        role_id,
                        organization_id
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING
                        id,
                        email,
                        first_name,
                        last_name,
                        phone,
                        status,
                        role_id,
                        created_at
                    """,
                    (
                        email,
                        password_hash,
                        first_name,
                        last_name,
                        phone,
                        status,
                        role_id,
                        organization_id
                    )
                )

                row = cursor.fetchone()
                conn.commit()

        columns = [desc[0] for desc in cursor.description]
        row_dict = dict(zip(columns, row)) if row else None

        if row_dict:
            try:
                user_model = UsersModel(**row_dict)
                user_data = user_model.dict()
            except Exception as e:
                logger.warning(f"UsersModel validation failed for create_user: {str(e)}")
                user_data = row_dict
        else:
            user_data = None

        logger.info(f"User created successfully: {email}")
        return True, user_data, ""

    except Exception as e:
        try:
            if isinstance(e, errors.UniqueViolation) or getattr(e, 'pgcode', None) == errorcodes.UNIQUE_VIOLATION:
                logger.info(f"Attempted to create user but email already exists: {email}")
                return False, None, "User with this email already exists"
        except Exception:
            pass

        logger.error(f"Error creating user: {str(e)}")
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


def generate_password_reset_token(user_id, email):
    payload = {
        "sub": user_id,
        "email": email,
        "purpose": "password_reset",
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(minutes=43800)
    }
    token = jwt.encode(
        payload,
        current_app.config["JWT_SECRET_KEY"],
        algorithm="HS256"
    )
    return token


def update_user_password(user_id, hashed_password):
    if isinstance(user_id, uuid.UUID):
        user_id = str(user_id)
    with get_db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                UPDATE users
                SET password = %s, updated_at = NOW()
                WHERE id = %s
                """,
                (hashed_password, user_id)
            )
            if cur.rowcount == 0:
                raise Exception("User not found")
            cur.execute(
                "SELECT id, email, password, first_name, last_name, status, role_id, created_at, updated_at FROM users WHERE id = %s",
                (user_id,)
            )
            row = cur.fetchone()
            if row:
                columns = [desc[0] for desc in cur.description]
                row_dict = dict(zip(columns, row))
                try:
                    user_model = UsersModel(**row_dict)
                    logger.info(f"Password updated for user id {user_id}")
                except Exception as e:
                    logger.warning(f"UsersModel validation failed after password update: {str(e)}")

            conn.commit()