"""
Token Service Module
Handles token-based authentication with access tokens and refresh tokens
Includes database integration, automatic expiration, and inactivity-based session timeout
"""
import os
import jwt
import secrets
import logging
import uuid
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timedelta, timezone

try:
    from datetime import UTC
except ImportError:
    UTC = timezone.utc

from flask import request
from sqlalchemy import or_, and_, desc

from database.engine import SessionLocal
from database.models import UserToken

from dotenv import load_dotenv

load_dotenv()
JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY')

logger = logging.getLogger(__name__)

# Token expiration settings (in minutes)
ACCESS_TOKEN_EXPIRY = int(os.getenv('ACCESS_TOKEN_EXPIRY_MINUTES', '43800'))
REFRESH_TOKEN_EXPIRY = int(os.getenv('REFRESH_TOKEN_EXPIRY_DAYS', '7'))  # 7 days default
INACTIVITY_TIMEOUT = int(os.getenv('INACTIVITY_TIMEOUT_MINUTES', '43800'))  # 43800 minutes default


def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


def generate_access_token(user_data: Dict[str, Any]) -> str:
    """
    Generate a JWT access token
    
    Args:
        user_data: Dictionary containing user information (id, email, role, etc.)
    
    Returns:
        str: Encoded JWT access token
    """
    payload = {
        "id": user_data.get("id"),
        "sub": user_data.get("email"),
        "first_name": user_data.get("first_name"),
        "last_name": user_data.get("last_name"),
        "role": user_data.get("role"),
        "type": "access",
        "iat": datetime.now(UTC),
        "exp": datetime.now(UTC) + timedelta(minutes=ACCESS_TOKEN_EXPIRY)
    }
    
    return jwt.encode(payload, JWT_SECRET_KEY, algorithm="HS256")


def generate_refresh_token() -> str:
    """
    Generate a secure random refresh token
    
    Returns:
        str: Random refresh token string
    """
    return secrets.token_urlsafe(64)


def create_tokens(user_id: str, user_data: Dict[str, Any], ip_address: Optional[str] = None, user_agent: Optional[str] = None) -> Tuple[str, str, Dict[str, Any]]:
    """
    Create access token, refresh token, and store them in the database
    
    Args:
        user_id: User UUID
        user_data: Dictionary containing user information
        ip_address: Client IP address (optional)
        user_agent: Client user agent (optional)
    
    Returns:
        tuple: (access_token, refresh_token, token_data_dict)
    """
    session = SessionLocal()
    try:
        access_token = generate_access_token(user_data)
        refresh_token = generate_refresh_token()
        
        now = datetime.now(UTC)
        expires_at = now + timedelta(minutes=ACCESS_TOKEN_EXPIRY)
        refresh_expires_at = now + timedelta(days=REFRESH_TOKEN_EXPIRY)
        
        # Get client info if not provided
        if not ip_address:
            ip_address = request.remote_addr if request else None
        if not user_agent:
            user_agent = request.headers.get('User-Agent') if request else None
        
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        new_token = UserToken(
            user_id=user_id,
            access_token=access_token,
            refresh_token=refresh_token,
            token_type='Bearer',
            expires_at=expires_at,
            refresh_expires_at=refresh_expires_at,
            last_activity_at=now,
            is_revoked=False,
            ip_address=ip_address,
            user_agent=user_agent
        )
        
        session.add(new_token)
        session.commit()
        
        try:
            cleanup_expired_tokens()
        except Exception as cleanup_err:
            logger.error(f"Error during background token cleanup: {str(cleanup_err)}")
            
        session.refresh(new_token)
        
        token_data = _to_dict(new_token)
        # Convert UUIDs and datetimes to strings/isoformat for return
        token_data['id'] = str(token_data['id'])
        token_data['user_id'] = str(token_data['user_id'])
        if token_data.get('created_at'):
            token_data['created_at'] = token_data['created_at'].isoformat()
        if token_data.get('expires_at'):
            token_data['expires_at'] = token_data['expires_at'].isoformat()
        if token_data.get('refresh_expires_at'):
            token_data['refresh_expires_at'] = token_data['refresh_expires_at'].isoformat()

        logger.info(f"Tokens created for user {user_id}")
        return access_token, refresh_token, token_data
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error creating tokens: {str(e)}")
        raise
    finally:
        session.close()


def validate_access_token(token: str) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """
    Validate access token from database and JWT
    
    Args:
        token: JWT access token string
    
    Returns:
        tuple: (is_valid, payload_dict, error_message)
    """
    session = SessionLocal()
    try:
        # First verify JWT signature and expiration
        try:
            payload = jwt.decode(token, JWT_SECRET_KEY, algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            return False, None, "Access token has expired"
        except jwt.InvalidTokenError as e:
            return False, None, f"Invalid access token: {str(e)}"
        
        # Check token type
        if payload.get("type") != "access":
            return False, None, "Invalid token type"
        
        # Check if token exists in database and is not revoked
        token_record = session.query(UserToken).filter(
            UserToken.access_token == token,
            UserToken.is_revoked == False,
            UserToken.expires_at > datetime.now(UTC)
        ).first()

        if not token_record:
            return False, None, "Token not found or has been revoked"
        
        # Check inactivity timeout
        last_activity = token_record.last_activity_at
        if INACTIVITY_TIMEOUT > 0 and last_activity:
            # Normalize DB timestamp to timezone-aware UTC if naive to avoid offset-naive vs offset-aware comparisons
            if getattr(last_activity, "tzinfo", None) is None:
                last_activity = last_activity.replace(tzinfo=UTC)
            
            inactivity_threshold = datetime.now(UTC) - timedelta(minutes=INACTIVITY_TIMEOUT)
            
            if last_activity < inactivity_threshold:
                # Token expired due to inactivity
                token_record.is_revoked = True
                token_record.updated_at = datetime.now(UTC)
                session.commit()
                return False, None, "Session expired due to inactivity"
        
        # Update last activity timestamp
        token_record.last_activity_at = datetime.now(UTC)
        session.commit()
        
        return True, payload, None
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error validating access token: {str(e)}")
        return False, None, f"Token validation error: {str(e)}"
    finally:
        session.close()


def validate_refresh_token(refresh_token: str) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """
    Validate refresh token from database
    
    Args:
        refresh_token: Refresh token string
    
    Returns:
        tuple: (is_valid, token_data_dict, error_message)
    """
    session = SessionLocal()
    try:
        token_record = session.query(UserToken).filter(
            UserToken.refresh_token == refresh_token,
            UserToken.is_revoked == False,
            UserToken.refresh_expires_at > datetime.now(UTC)
        ).first()
        
        if not token_record:
            return False, None, "Refresh token not found, revoked, or expired"
        
        # Return dict
        d = _to_dict(token_record)
        d['id'] = str(d['id'])
        d['user_id'] = str(d['user_id'])
        return True, d, None
        
    except Exception as e:
        logger.error(f"Error validating refresh token: {str(e)}")
        return False, None, f"Refresh token validation error: {str(e)}"
    finally:
        session.close()


def refresh_access_token(refresh_token: str, user_data: Dict[str, Any]) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
    """
    Generate a new access token using a valid refresh token
    
    Args:
        refresh_token: Valid refresh token string
        user_data: Dictionary containing user information
    
    Returns:
        tuple: (success, new_access_token, error_message, old_access_token)
    """
    session = SessionLocal()
    try:
        # Validate refresh token via DB query
        token_record = session.query(UserToken).filter(
            UserToken.refresh_token == refresh_token,
            UserToken.is_revoked == False
        ).first()
        
        if not token_record:
             return False, None, "Invalid refresh token", None
             
        # Check expiry manually if not filtered above (logic in validate_refresh_token mostly covers this but good to be safe)
        if token_record.refresh_expires_at:
             exp = token_record.refresh_expires_at
             if getattr(exp, "tzinfo", None) is None:
                 exp = exp.replace(tzinfo=UTC)
             if exp < datetime.now(UTC):
                 return False, None, "Refresh token expired", None

        old_access_token = token_record.access_token
        
        # Generate new access token
        new_access_token = generate_access_token(user_data)
        now = datetime.now(UTC)
        new_expires_at = now + timedelta(minutes=ACCESS_TOKEN_EXPIRY)
        
        # Update token in database
        token_record.access_token = new_access_token
        token_record.expires_at = new_expires_at
        token_record.last_activity_at = now
        token_record.updated_at = now
        
        session.commit()
        
        logger.info(f"Access token refreshed for user {token_record.user_id}")
        return True, new_access_token, None, old_access_token
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error refreshing access token: {str(e)}")
        return False, None, f"Token refresh error: {str(e)}", None
    finally:
        session.close()


def revoke_token_by_access_token(access_token: str) -> bool:
    """
    Revoke a token by access token
    
    Args:
        access_token: Access token to revoke
    
    Returns:
        bool: True if token was revoked, False otherwise
    """
    session = SessionLocal()
    try:
        token_record = session.query(UserToken).filter(
            UserToken.access_token == access_token,
            UserToken.is_revoked == False
        ).first()
        
        if token_record:
            token_record.is_revoked = True
            token_record.updated_at = datetime.now(UTC)
            session.commit()
            
            try:
                cleanup_expired_tokens()
            except:
                pass
                
            return True
        return False
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error revoking token: {str(e)}")
        return False
    finally:
        session.close()


def revoke_token_by_refresh_token(refresh_token: str) -> bool:
    """
    Revoke a token by refresh token
    
    Args:
        refresh_token: Refresh token to revoke
    
    Returns:
        bool: True if token was revoked, False otherwise
    """
    session = SessionLocal()
    try:
        token_record = session.query(UserToken).filter(
            UserToken.refresh_token == refresh_token,
            UserToken.is_revoked == False
        ).first()
        
        if token_record:
            token_record.is_revoked = True
            token_record.updated_at = datetime.now(UTC)
            session.commit()
            
            try:
                cleanup_expired_tokens()
            except:
                pass
                
            return True
        return False
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error revoking token: {str(e)}")
        return False
    finally:
        session.close()


def revoke_all_user_tokens(user_id: str) -> int:
    """
    Revoke all tokens for a user (useful for logout all devices)
    
    Args:
        user_id: User UUID
    
    Returns:
        int: Number of tokens revoked
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        # Bulk update
        tokens = session.query(UserToken).filter(
            UserToken.user_id == user_id,
            UserToken.is_revoked == False
        ).all()
        
        count = 0
        for token in tokens:
            token.is_revoked = True
            token.updated_at = datetime.now(UTC)
            count += 1
            
        session.commit()
        
        try:
            cleanup_expired_tokens()
        except:
            pass
            
        logger.info(f"Revoked {count} tokens for user {user_id}")
        return count
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error revoking all user tokens: {str(e)}")
        return 0
    finally:
        session.close()


def update_token_activity(access_token: str) -> bool:
    """
    Update the last activity timestamp for a token
    
    Args:
        access_token: Access token string
    
    Returns:
        bool: True if updated successfully
    """
    session = SessionLocal()
    try:
        token_record = session.query(UserToken).filter(
            UserToken.access_token == access_token,
            UserToken.is_revoked == False
        ).first()
        
        if token_record:
            token_record.last_activity_at = datetime.now(UTC)
            session.commit()
            return True
        return False
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error updating token activity: {str(e)}")
        return False
    finally:
        session.close()


def cleanup_expired_tokens() -> int:
    """
    Clean up expired tokens from database (can be run as a scheduled job)
    
    Returns:
        int: Number of tokens deleted
    """
    session = SessionLocal()
    try:
        now = datetime.now(UTC)
        # Delete tokens where (expired AND refresh_expired) OR (revoked AND old)
        # Using filter:
        # Condition 1: expires_at < now AND refresh_expires_at < now
        c1 = and_(UserToken.expires_at < now, UserToken.refresh_expires_at < now)
        
        # Condition 2: is_revoked = True (Immediate cleanup for revoked tokens)
        c2 = UserToken.is_revoked == True
        
        deleted_count = session.query(UserToken).filter(or_(c1, c2)).delete(synchronize_session=False)
        
        session.commit()
        
        if deleted_count > 0:
            logger.info(f"Cleaned up {deleted_count} stale tokens")
        return deleted_count
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error cleaning up expired tokens: {str(e)}")
        return 0
    finally:
        session.close()


def get_user_tokens(user_id: str) -> list:
    """
    Get all active tokens for a user
    
    Args:
        user_id: User UUID
    
    Returns:
        list: List of token records
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)
            
        tokens = session.query(UserToken).filter(
            UserToken.user_id == user_id,
            UserToken.is_revoked == False,
            UserToken.refresh_expires_at > datetime.now(UTC)
        ).order_by(desc(UserToken.created_at)).all()
        
        result = []
        for t in tokens:
            d = _to_dict(t)
            d['id'] = str(d['id'])
            d['user_id'] = str(d['user_id'])
            if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
            if d.get('expires_at'): d['expires_at'] = d['expires_at'].isoformat()
            if d.get('refresh_expires_at'): d['refresh_expires_at'] = d['refresh_expires_at'].isoformat()
            result.append(d)
                
        return result
        
    except Exception as e:
        logger.error(f"Error getting user tokens: {str(e)}")
        return []
    finally:
        session.close()
