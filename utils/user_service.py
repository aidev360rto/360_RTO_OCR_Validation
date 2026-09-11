"""
User Service Module
Handles user-related database operations using SQLAlchemy ORM
"""
import re
import logging
import uuid
from werkzeug.security import generate_password_hash, check_password_hash
from typing import Optional, Dict, Any, Tuple
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from datetime import datetime, timedelta, timezone

import secrets
import string
from database.engine import SessionLocal
from database.models import User, Role
from flask import current_app, request
import jwt
from database.models import Organization



import os

logger = logging.getLogger(__name__)


def get_base_url() -> str:
    """
    Return the public base URL used when building absolute links (e.g. in emails).
    Prefers APP_BASE_URL from .env — must be an HTTPS production domain with no trailing slash.
    Falls back to request.host_url (stripped) when running within Flask request context.
    """
    configured = os.environ.get('APP_BASE_URL', '').strip().rstrip('/')
    if configured:
        return configured

    try:
        from flask import request
        if request:
            forwarded_proto = (request.headers.get('X-Forwarded-Proto') or '').split(',', 1)[0].strip()
            forwarded_host = (request.headers.get('X-Forwarded-Host') or '').split(',', 1)[0].strip()
            if forwarded_proto and forwarded_host:
                return f"{forwarded_proto}://{forwarded_host}".rstrip('/')
            if hasattr(request, 'host_url') and request.host_url:
                return request.host_url.rstrip('/')
    except Exception:
        pass

    return "https://app.validation360.au"


def normalize_email(email: Optional[str]) -> str:
    """
    Normalize email address:
    1. Strips leading/trailing whitespace
    2. Converts to lowercase
    3. Replaces spaces with '+' (since URL query parameters decode '+' as space ' ')
    """
    if not email or not isinstance(email, str):
        return ""
    email = email.strip().lower()
    if ' ' in email:
        email = email.replace(' ', '+')
    return email


def validate_email(email: str) -> bool:
    """
    Validate email format
    
    Args:
        email: Email address to validate
    
    Returns:
        bool: True if email is valid, False otherwise
    """
    email = normalize_email(email)
    if not email:
        return False
    
    email_pattern = r'^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$'
    return bool(re.match(email_pattern, email))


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
    session = SessionLocal()
    try:
        email = normalize_email(email)
        if not email:
            return None
        user = session.query(User).filter(func.lower(User.email) == email).first()
        if user:
            # Manually construct dict to include password for verification flow (legacy support)
            # The original get_user_by_email returned the password hash, which is needed by verify_password
            user_dict = user.to_dict()
            user_dict['password'] = user.password 
            return user_dict
        return None
    except Exception as e:
        logger.error(f"Error getting user by email: {str(e)}")
        return None
    finally:
        session.close()

def get_role_by_name(role_name: str) -> Optional[Dict[str, Any]]:
    """
    Get role by name from database

    Args:
        role_name: Role name (e.g. admin, assessor, student, user)

    Returns:
        dict: Role data if found, None otherwise
    """
    session = SessionLocal()
    try:
        role_name = role_name.strip()
        role = session.query(Role).filter(func.lower(Role.name) == role_name.lower()).first()
        
        if role:
            return {
                "id": str(role.id),
                "name": role.name,
                "slug": role.slug,
                "description": role.description,
                "created_at": role.created_at
            }
        return None

    except Exception as e:
        logger.error(f"Error getting role by name: {str(e)}")
        return None
    finally:
        session.close()


def get_role_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    """
    Get role by slug from database

    Args:
        slug: Role slug (e.g. admin, super_admin, user)

    Returns:
        dict: Role data if found, None otherwise
    """
    session = SessionLocal()
    try:
        slug = slug.strip()
        role = session.query(Role).filter(func.lower(Role.slug) == slug.lower()).first()
        
        if role:
            return {
                "id": str(role.id),
                "name": role.name,
                "slug": role.slug,
                "description": role.description,
                "created_at": role.created_at
            }
        return None

    except Exception as e:
        logger.error(f"Error getting role by slug: {str(e)}")
        return None
    finally:
        session.close()

   
def get_role_by_id(role_id: Any) -> Optional[Dict[str, Any]]:
    """
    Get role by ID from database

    Args:
        role_id: Role ID (foreign key)

    Returns:
        dict: Role data if found, None otherwise
    """
    session = SessionLocal()
    try:
        if isinstance(role_id, str):
            try:
                role_id = uuid.UUID(role_id)
            except ValueError:
                return None
                
        role = session.query(Role).filter(Role.id == role_id).first()

        if role:
            return {
                "id": str(role.id),
                "name": role.name,
                "slug": role.slug,
                "description": role.description,
                "created_at": role.created_at
            }
        return None

    except Exception as e:
        logger.error(f"Error getting role by id: {str(e)}")
        return None
    finally:
        session.close()

def get_all_roles() -> list:
    """
    Get all roles from database

    Returns:
        list: List of role dictionaries
    """
    session = SessionLocal()
    try:
        roles = session.query(Role).order_by(Role.name.asc()).all()
        return [
            {
                "id": str(role.id),
                "name": role.name,
                "slug": role.slug,
                "description": role.description,
                "created_at": role.created_at
            }
            for role in roles
        ]
    except Exception as e:
        logger.error(f"Error getting all roles: {str(e)}")
        return []
    finally:
        session.close()

def get_organization_by_name(name: str) -> Optional[Dict[str, Any]]:
    """
    Get organization by name from database
    
    Args:
        name: Organization name
    
    Returns:
        dict: Organization data if found, None otherwise
    """
    session = SessionLocal()
    try:
        org = session.query(Organization).filter(func.lower(Organization.name) == name.lower()).first()
        if org:
            return {
                "id": str(org.id),
                "name": org.name
            }
        return None
    except Exception as e:
        logger.error(f"Error getting organization by name: {str(e)}")
        return None
    finally:
        session.close()

def get_all_organizations() -> list:
    """
    Get all organizations from database
    
    Returns:
        list: List of organization dictionaries
    """
    session = SessionLocal()
    try:
        orgs = session.query(Organization).order_by(Organization.name.asc()).all()
        return [
            {
                "id": str(org.id),
                "name": org.name
            }
            for org in orgs
        ]
    except Exception as e:
        logger.error(f"Error getting all organizations: {str(e)}")
        return []
    finally:
        session.close()


def ensure_default_organization() -> Optional[Dict[str, Any]]:
    """
    Ensure the default 'Non-Organization' exists in the database.
    Creates it if it doesn't exist.
    
    Returns:
        dict: The default organization data
    """
    session = SessionLocal()
    try:
        # Check if Non-Organization already exists
        org = session.query(Organization).filter(
            func.lower(Organization.name) == "non-organization"
        ).first()
        
        if org:
            return {
                "id": str(org.id),
                "name": org.name
            }
        
        # Create the default organization
        new_org = Organization(name="Non-Organization")
        session.add(new_org)
        session.commit()
        session.refresh(new_org)
        
        logger.info("Created default 'Non-Organization' organization")
        return {
            "id": str(new_org.id),
            "name": new_org.name
        }
    except Exception as e:
        session.rollback()
        logger.error(f"Error ensuring default organization: {str(e)}")
        return None
    finally:
        session.close()


def get_or_create_organization(organization_name: str) -> Optional[Dict[str, Any]]:
    """
    Get an organization by name, or create it if it doesn't exist.
    
    Args:
        organization_name: Name of the organization
    
    Returns:
        dict: Organization data (id and name)
    """
    if not organization_name or not organization_name.strip():
        return None
        
    session = SessionLocal()
    try:
        org_name = organization_name.strip()
        
        # Check if organization already exists
        org = session.query(Organization).filter(
            func.lower(Organization.name) == org_name.lower()
        ).first()
        
        if org:
            return {
                "id": str(org.id),
                "name": org.name
            }
        
        # Create new organization
        new_org = Organization(name=org_name)
        session.add(new_org)
        session.commit()
        session.refresh(new_org)
        
        logger.info(f"Created new organization: {org_name}")
        return {
            "id": str(new_org.id),
            "name": new_org.name
        }
    except Exception as e:
        session.rollback()
        logger.error(f"Error getting or creating organization: {str(e)}")
        return None
    finally:
        session.close()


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
    
    
def get_user_by_id(user_id: Any) -> Optional[Dict[str, Any]]:
    """
    Get user by ID from database
    
    Args:
        user_id: User ID
    
    Returns:
        dict: User data if found, None otherwise
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            try:
                user_id = uuid.UUID(user_id)
            except ValueError:
                return None
                
        user = session.query(User).filter(User.id == user_id).first()
        if user:
            user_dict = user.to_dict()
            user_dict['password'] = user.password # Needed for legacy behavior if any
            return user_dict
        return None
    except Exception as e:
        logger.error(f"Error getting user by ID: {str(e)}")
        return None
    finally:
        session.close()


def create_user(
    email: str,
    password: str,
    role_id: str,
    first_name: Optional[str] = None,
    last_name: Optional[str] = None,
    phone: Optional[str] = None, 
    status: str = 'active',
    organization_id: Optional[str] = None,
    is_demo: bool = False,
    is_promo_user: bool = False,
    accept_terms: bool = False,
    origin_source: str = 'direct',
    utm_source: Optional[str] = None,
    utm_medium: Optional[str] = None,
    utm_campaign: Optional[str] = None,
    utm_content: Optional[str] = None,
    utm_term: Optional[str] = None
) -> tuple:
    """
    Create a new user in the database
    """
    session = SessionLocal()
    try:
        email = normalize_email(email)
        first_name = first_name.strip() if first_name else None
        last_name = last_name.strip() if last_name else None
        phone = phone.strip() if phone else None
        status = status.strip() if status else 'active'

        # Check if user already exists
        user = session.query(User).filter(func.lower(User.email) == email).first()
        
        # Hash password
        password_hash = generate_password_hash(password)
        
        if user:
            return False, None, "User with this email already exists"

        # Create new user
        new_user = User(
            email=email,
            password=password_hash,
            first_name=first_name,
            last_name=last_name,
            phone=phone,
            status=status,
            role_id=uuid.UUID(role_id) if isinstance(role_id, str) else role_id,
            organization_id=uuid.UUID(organization_id) if isinstance(organization_id, str) else organization_id,
            is_demo=is_demo,
            is_promo_user=is_promo_user,
            accept_terms=accept_terms,
            origin_source=origin_source,
            utm_source=utm_source,
            utm_medium=utm_medium,
            utm_campaign=utm_campaign,
            utm_content=utm_content,
            utm_term=utm_term
        )
        
        session.add(new_user)
        session.commit()
        session.refresh(new_user)
        
        logger.info(f"User created successfully: {email} (is_demo={is_demo})")

        # Trigger background Zoho CRM sync for newly created user
        try:
            from crm_integration.zoho_service import ZohoCRMService
            ZohoCRMService().sync_in_background(str(new_user.id))
        except Exception as ze:
            logger.error(f"Failed to trigger Zoho background sync for new user {email}: {ze}")

        return True, new_user.to_dict(), ""

    except Exception as e:
        session.rollback()
        logger.error(f"Error creating user: {str(e)}")
        return False, None, f"Error creating user: {str(e)}"
    finally:
        session.close()


def generate_random_password(length: int = 12) -> str:
    """
    Generate a secure random password
    
    Args:
        length: Length of the password
        
    Returns:
        str: Random password
    """
    characters = string.ascii_letters + string.digits
    
    return ''.join(secrets.choice(characters) for _ in range(length))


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


def update_user(user_id: Any, first_name: str = None, last_name: str = None, email: str = None) -> tuple:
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
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        user = session.query(User).filter(User.id == user_id).first()
        
        if not user:
             return False, "User not found"

        updates_made = False
        
        if first_name is not None:
            user.first_name = first_name.strip()
            updates_made = True
        
        if last_name is not None:
            user.last_name = last_name.strip()
            updates_made = True
        
        if email is not None:
            email = email.strip().lower()
            # Check if new email already exists
            existing = session.query(User).filter(func.lower(User.email) == email).first()
            if existing and existing.id != user_id:
                return False, "Email already in use"
            user.email = email
            updates_made = True
        
        if not updates_made:
            return False, "No fields to update"
        
        # Manually update timestamp (though onupdate should handle it, explicit is safe)
        user.updated_at = func.now()
        
        session.commit()
        return True, ""
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error updating user: {str(e)}")
        return False, f"Error updating user: {str(e)}"
    finally:
        session.close()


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
    session = SessionLocal()
    try:
        
        is_valid, user_data = verify_password(email, old_password)
        if not is_valid:
            return False, "Invalid current password"
        
        # Validate new password
        is_valid, error_msg = validate_password(new_password)
        if not is_valid:
            return False, error_msg
        
        # Hash new password
        password_hash = generate_password_hash(new_password)
        
        # Update password
        user = session.query(User).filter(func.lower(User.email) == email.strip().lower()).first()
        if user:
            from modules.admin.audit_service import log_audit
            user.password = password_hash
            user.updated_at = func.now()
            session.commit()
            
            log_audit(
                user_id=str(user.id),
                action_type='PASSWORD_CHANGE',
                description=f"Password changed for user: {email}",
                ip_address=request.remote_addr if request else None,
                user_agent=request.headers.get('User-Agent') if request else None
            )
            
            logger.info(f"Password changed for user: {email}")
            return True, ""
        return False, "User not found"
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error changing password: {str(e)}")
        return False, f"Error changing password: {str(e)}"
    finally:
        session.close()


def generate_password_reset_token(user_id, email):
    payload = {
        "sub": str(user_id),
        "email": email,
        "purpose": "password_reset",
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(minutes=15)
    }
    token = jwt.encode(
        payload,
        current_app.config["JWT_SECRET_KEY"],
        algorithm="HS256"
    )
    return token


def update_user_password(user_id, hashed_password):
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        user = session.query(User).filter(User.id == user_id).first()
        if not user:
             raise Exception("User not found")
             
        user.password = hashed_password
        user.updated_at = func.now()
        session.commit()
        
        logger.info(f"Password updated for user id {user_id}")
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error updating user password: {str(e)}")
        if str(e) == "User not found":
            raise
    finally:
        session.close()


def get_user_by_id_with_details(user_id: Any) -> Optional[Dict[str, Any]]:
    """
    Get a single user by ID with joined details (role, organization, credits) using SQLAlchemy ORM
    
    Args:
        user_id: User UUID
        
    Returns:
        dict: User data with details if found, None otherwise
    """
    session = SessionLocal()
    try:
        
        if isinstance(user_id, str):
            try:
                user_id = uuid.UUID(user_id)
            except ValueError:
                return None
                
        # Query with joined relationships
        user = session.query(User).outerjoin(User.role).outerjoin(User.organization).outerjoin(User.credit_wallet).filter(User.id == user_id).first()
        
        if user:
            user_dict = user.to_dict()
            
            # Add role details from relationship
            if user.role:
                user_dict['role_name'] = user.role.name
                user_dict['role_slug'] = user.role.slug
            else:
                user_dict['role_name'] = None
                user_dict['role_slug'] = None
                
            # Add organization details from relationship
            if user.organization:
                user_dict['organization_name'] = user.organization.name
            else:
                user_dict['organization_name'] = None
                
            # Add credit details from relationship
            if user.credit_wallet:
                user_dict['total_credits'] = user.credit_wallet.total_credits or 0
                user_dict['used_credits'] = user.credit_wallet.used_credits or 0
                user_dict['available_credits'] = user.credit_wallet.available_credits or 0
            else:
                user_dict['total_credits'] = 0
                user_dict['used_credits'] = 0
                user_dict['available_credits'] = 0
                
            return user_dict
            
        return None
        
    except Exception as e:
        logger.error(f"Error getting user by ID with details: {str(e)}")
        return None
    finally:
        session.close()
