"""Branding profile service
Handles creation, update and retrieval of branding profiles using `branding_profiles` table.
"""
import json
import logging
import os
import uuid
from typing import Optional, Dict, Any

from utils.database import execute_query, execute_update, get_db_connection
from utils.db_schemas import BrandingProfilesModel

logger = logging.getLogger(__name__)


def create_branding_profile(name: str, logo_path: Optional[str], theme: Dict[str, str], is_default: bool = False) -> Optional[Dict[str, Any]]:
    """Create a new branding profile and return created row dict."""
    try:
        theme_json = json.dumps(theme or {})
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO branding_profiles (name, logo_path, theme, is_default)
                    VALUES (%s, %s, %s::jsonb, %s)
                    RETURNING id, name, logo_path, theme, is_default, created_at, updated_at
                    """,
                    (name, logo_path, theme_json, is_default)
                )
                row = cur.fetchone()
                # cur.description will be available
                columns = [desc[0] for desc in cur.description]
                row_dict = dict(zip(columns, row)) if row else None
                conn.commit()

        if row_dict:
            try:
                model = BrandingProfilesModel(**row_dict)
                return model.dict()
            except Exception as e:
                logger.warning(f"BrandingProfilesModel validation failed: {e}")
                return row_dict
        return None
    except Exception as e:
        logger.error(f"Error creating branding profile: {e}")
        return None


def update_branding_profile(profile_id: str, name: Optional[str] = None, logo_path: Optional[str] = None, theme: Optional[Dict[str, str]] = None, is_default: Optional[bool] = None) -> Optional[Dict[str, Any]]:
    """Update an existing branding profile and return updated row dict."""
    try:
        fields = []
        params = []
        if name is not None:
            fields.append('name = %s')
            params.append(name)
        if logo_path is not None:
            fields.append('logo_path = %s')
            params.append(logo_path)
        if theme is not None:
            fields.append("theme = %s::jsonb")
            params.append(json.dumps(theme))
        if is_default is not None:
            fields.append('is_default = %s')
            params.append(is_default)

        if not fields:
            return None

        params.append(profile_id)
        query = f"UPDATE branding_profiles SET {', '.join(fields)}, updated_at = NOW() WHERE id = %s RETURNING id, name, logo_path, theme, is_default, created_at, updated_at"

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(query, tuple(params))
                row = cur.fetchone()
                columns = [desc[0] for desc in cur.description]
                row_dict = dict(zip(columns, row)) if row else None
                conn.commit()

        if row_dict:
            try:
                model = BrandingProfilesModel(**row_dict)
                return model.dict()
            except Exception as e:
                logger.warning(f"BrandingProfilesModel validation failed on update: {e}")
                return row_dict
        return None

    except Exception as e:
        logger.error(f"Error updating branding profile: {e}")
        return None


def get_branding_profile(profile_id: str) -> Optional[Dict[str, Any]]:
    try:
        result = execute_query("SELECT id, name, logo_path, theme, is_default, created_at, updated_at FROM branding_profiles WHERE id = %s", (profile_id,))
        return result[0] if result else None
    except Exception as e:
        logger.error(f"Error getting branding profile: {e}")
        return None


def list_branding_profiles() -> list:
    try:
        return execute_query("SELECT id, name, logo_path, theme, is_default, created_at, updated_at FROM branding_profiles ORDER BY created_at DESC", None)
    except Exception as e:
        logger.error(f"Error listing branding profiles: {e}")
        return []
