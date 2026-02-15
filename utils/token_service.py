"""
Token Service Module
Handles token-based authentication with access tokens and refresh tokens
Includes database integration, automatic expiration, and inactivity-based session timeout
"""
import os
import jwt
import secrets
import logging
import datetime
from typing import Optional, Dict, Any, Tuple
from datetime import datetime, timedelta, UTC
from flask import request
from utils.database import execute_query, execute_update, get_db_connection
import uuid
from dotenv import load_dotenv

load_dotenv()
JWT_SECRET_KEY = os.getenv('JWT_SECRET_KEY')

logger = logging.getLogger(__name__)

# Token expiration settings (in minutes)
ACCESS_TOKEN_EXPIRY = int(os.getenv('ACCESS_TOKEN_EXPIRY_MINUTES', '43800'))
REFRESH_TOKEN_EXPIRY = int(os.getenv('REFRESH_TOKEN_EXPIRY_DAYS', '7'))  # 7 days default
INACTIVITY_TIMEOUT = int(os.getenv('INACTIVITY_TIMEOUT_MINUTES', '43800'))  # 43800 minutes default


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
        
        if isinstance(user_id, uuid.UUID):
            user_id = str(user_id)
        # Insert token into database
        with get_db_connection() as conn:
            with conn.cursor() as cursor:
                cursor.execute(
                    """
                    INSERT INTO user_tokens (
                        user_id,
                        access_token,
                        refresh_token,
                        token_type,
                        expires_at,
                        refresh_expires_at,
                        last_activity_at,
                        ip_address,
                        user_agent
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, created_at
                    """,
                    (
                        user_id,
                        access_token,
                        refresh_token,
                        'Bearer',
                        expires_at,
                        refresh_expires_at,
                        now,
                        ip_address,
                        user_agent
                    )
                )
                
                row = cursor.fetchone()
                conn.commit()
        
        token_data = {
            'id': str(row[0]),
            'user_id': user_id,
            'expires_at': expires_at.isoformat(),
            'refresh_expires_at': refresh_expires_at.isoformat(),
            'created_at': row[1].isoformat() if row[1] else None
        }
        
        logger.info(f"Tokens created for user {user_id}")
        return access_token, refresh_token, token_data
        
    except Exception as e:
        logger.error(f"Error creating tokens: {str(e)}")
        raise


def validate_access_token(token: str) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """
    Validate access token from database and JWT
    
    Args:
        token: JWT access token string
    
    Returns:
        tuple: (is_valid, payload_dict, error_message)
    """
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
        result = execute_query(
            """
            SELECT 
                id,
                user_id,
                is_revoked,
                expires_at,
                last_activity_at
            FROM user_tokens
            WHERE access_token = %s
            AND is_revoked = FALSE
            AND expires_at > CURRENT_TIMESTAMP
            """,
            (token,)
        )
        
        if not result:
            return False, None, "Token not found or has been revoked"
        
        token_record = result[0]
        
        # Check inactivity timeout
        last_activity = token_record['last_activity_at']
        if INACTIVITY_TIMEOUT > 0 and last_activity:
            # Normalize DB timestamp to timezone-aware UTC if naive to avoid offset-naive vs offset-aware comparisons
            if getattr(last_activity, "tzinfo", None) is None:
                last_activity = last_activity.replace(tzinfo=UTC)
            inactivity_threshold = datetime.now(UTC) - timedelta(minutes=INACTIVITY_TIMEOUT)
            if last_activity < inactivity_threshold:
                # Token expired due to inactivity
                revoke_token_by_access_token(token)
                return False, None, "Session expired due to inactivity"
        
        # Update last activity timestamp
        update_token_activity(token)
        
        return True, payload, None
        
    except Exception as e:
        logger.error(f"Error validating access token: {str(e)}")
        return False, None, f"Token validation error: {str(e)}"


def validate_refresh_token(refresh_token: str) -> Tuple[bool, Optional[Dict[str, Any]], Optional[str]]:
    """
    Validate refresh token from database
    
    Args:
        refresh_token: Refresh token string
    
    Returns:
        tuple: (is_valid, token_data_dict, error_message)
    """
    try:
        result = execute_query(
            """
            SELECT 
                id,
                user_id,
                is_revoked,
                refresh_expires_at
            FROM user_tokens
            WHERE refresh_token = %s
            AND is_revoked = FALSE
            AND refresh_expires_at > CURRENT_TIMESTAMP
            """,
            (refresh_token,)
        )
        
        if not result:
            return False, None, "Refresh token not found, revoked, or expired"
        
        token_record = result[0]
        
        return True, token_record, None
        
    except Exception as e:
        logger.error(f"Error validating refresh token: {str(e)}")
        return False, None, f"Refresh token validation error: {str(e)}"


def refresh_access_token(refresh_token: str, user_data: Dict[str, Any]) -> Tuple[bool, Optional[str], Optional[str], Optional[str]]:
    """
    Generate a new access token using a valid refresh token
    
    Args:
        refresh_token: Valid refresh token string
        user_data: Dictionary containing user information
    
    Returns:
        tuple: (success, new_access_token, error_message, old_access_token)
    """
    try:
        # Validate refresh token
        is_valid, token_record, error = validate_refresh_token(refresh_token)
        if not is_valid:
            return False, None, error, None
        
        # Get old access token for revocation
        old_token_result = execute_query(
            "SELECT access_token FROM user_tokens WHERE refresh_token = %s",
            (refresh_token,)
        )
        old_access_token = old_token_result[0]['access_token'] if old_token_result else None
        
        # Generate new access token
        new_access_token = generate_access_token(user_data)
        now = datetime.now(UTC)
        new_expires_at = now + timedelta(minutes=ACCESS_TOKEN_EXPIRY)
        
        # Update token in database
        affected = execute_update(
            """
            UPDATE user_tokens
            SET access_token = %s,
                expires_at = %s,
                last_activity_at = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE refresh_token = %s
            AND is_revoked = FALSE
            """,
            (new_access_token, new_expires_at, now, refresh_token)
        )
        
        if affected == 0:
            return False, None, "Failed to update token", None
        
        logger.info(f"Access token refreshed for user {token_record['user_id']}")
        return True, new_access_token, None, old_access_token
        
    except Exception as e:
        logger.error(f"Error refreshing access token: {str(e)}")
        return False, None, f"Token refresh error: {str(e)}", None


def revoke_token_by_access_token(access_token: str) -> bool:
    """
    Revoke a token by access token
    
    Args:
        access_token: Access token to revoke
    
    Returns:
        bool: True if token was revoked, False otherwise
    """
    try:
        affected = execute_update(
            """
            UPDATE user_tokens
            SET is_revoked = TRUE,
                updated_at = CURRENT_TIMESTAMP
            WHERE access_token = %s
            AND is_revoked = FALSE
            """,
            (access_token,)
        )
        
        return affected > 0
        
    except Exception as e:
        logger.error(f"Error revoking token: {str(e)}")
        return False


def revoke_token_by_refresh_token(refresh_token: str) -> bool:
    """
    Revoke a token by refresh token
    
    Args:
        refresh_token: Refresh token to revoke
    
    Returns:
        bool: True if token was revoked, False otherwise
    """
    try:
        affected = execute_update(
            """
            UPDATE user_tokens
            SET is_revoked = TRUE,
                updated_at = CURRENT_TIMESTAMP
            WHERE refresh_token = %s
            AND is_revoked = FALSE
            """,
            (refresh_token,)
        )
        
        return affected > 0
        
    except Exception as e:
        logger.error(f"Error revoking token: {str(e)}")
        return False


def revoke_all_user_tokens(user_id: str) -> int:
    """
    Revoke all tokens for a user (useful for logout all devices)
    
    Args:
        user_id: User UUID
    
    Returns:
        int: Number of tokens revoked
    """
    try:
        affected = execute_update(
            """
            UPDATE user_tokens
            SET is_revoked = TRUE,
                updated_at = CURRENT_TIMESTAMP
            WHERE user_id = %s
            AND is_revoked = FALSE
            """,
            (user_id,)
        )
        
        logger.info(f"Revoked {affected} tokens for user {user_id}")
        return affected
        
    except Exception as e:
        logger.error(f"Error revoking all user tokens: {str(e)}")
        return 0


def update_token_activity(access_token: str) -> bool:
    """
    Update the last activity timestamp for a token
    
    Args:
        access_token: Access token string
    
    Returns:
        bool: True if updated successfully
    """
    try:
        execute_update(
            """
            UPDATE user_tokens
            SET last_activity_at = CURRENT_TIMESTAMP
            WHERE access_token = %s
            AND is_revoked = FALSE
            """,
            (access_token,)
        )
        return True
        
    except Exception as e:
        logger.error(f"Error updating token activity: {str(e)}")
        return False


def cleanup_expired_tokens() -> int:
    """
    Clean up expired tokens from database (can be run as a scheduled job)
    
    Returns:
        int: Number of tokens deleted
    """
    try:
        affected = execute_update(
            """
            DELETE FROM user_tokens
            WHERE (expires_at < CURRENT_TIMESTAMP AND refresh_expires_at < CURRENT_TIMESTAMP)
            OR (is_revoked = TRUE AND updated_at < CURRENT_TIMESTAMP - INTERVAL '30 days')
            """
        )
        
        logger.info(f"Cleaned up {affected} expired tokens")
        return affected
        
    except Exception as e:
        logger.error(f"Error cleaning up expired tokens: {str(e)}")
        return 0


def get_user_tokens(user_id: str) -> list:
    """
    Get all active tokens for a user
    
    Args:
        user_id: User UUID
    
    Returns:
        list: List of token records
    """
    try:
        return execute_query(
            """
            SELECT 
                id,
                access_token,
                refresh_token,
                expires_at,
                refresh_expires_at,
                last_activity_at,
                ip_address,
                user_agent,
                created_at
            FROM user_tokens
            WHERE user_id = %s
            AND is_revoked = FALSE
            AND refresh_expires_at > CURRENT_TIMESTAMP
            ORDER BY created_at DESC
            """,
            (user_id,)
        )
        
    except Exception as e:
        logger.error(f"Error getting user tokens: {str(e)}")
        return []

