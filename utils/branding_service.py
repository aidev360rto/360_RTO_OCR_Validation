"""Branding profile service
Handles creation, update and retrieval of branding profiles using `branding_profiles` table.
"""
import logging
import uuid
from typing import Optional, Dict, Any
from sqlalchemy import desc

from database.engine import SessionLocal
from database.models import BrandingProfile

logger = logging.getLogger(__name__)

def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}

def create_branding_profile(name: str, logo_path: Optional[str], theme: Dict[str, str], is_default: bool = False) -> Optional[Dict[str, Any]]:
    """Create a new branding profile and return created row dict."""
    session = SessionLocal()
    try:
        new_profile = BrandingProfile(
            name=name,
            logo_path=logo_path,
            theme=theme or {},
            is_default=is_default
        )
        session.add(new_profile)
        session.commit()
        session.refresh(new_profile)
        
        result = _to_dict(new_profile)
        # Ensure UUIDs are strings
        result['id'] = str(result['id'])
        return result
        
    except Exception as e:
        session.rollback()
        logger.error(f"Error creating branding profile: {e}")
        return None
    finally:
        session.close()


def update_branding_profile(profile_id: str, name: Optional[str] = None, logo_path: Optional[str] = None, theme: Optional[Dict[str, str]] = None, is_default: Optional[bool] = None) -> Optional[Dict[str, Any]]:
    """Update an existing branding profile and return updated row dict."""
    session = SessionLocal()
    try:
        if isinstance(profile_id, str):
            profile_id = uuid.UUID(profile_id)
            
        profile = session.query(BrandingProfile).filter(BrandingProfile.id == profile_id).first()
        
        if not profile:
            return None
            
        updates_made = False
        if name is not None:
            profile.name = name
            updates_made = True
        if logo_path is not None:
            profile.logo_path = logo_path
            updates_made = True
        if theme is not None:
            profile.theme = theme
            updates_made = True
        if is_default is not None:
            profile.is_default = is_default
            updates_made = True
            
        if updates_made:
            session.commit()
            session.refresh(profile)
            
        result = _to_dict(profile)
        result['id'] = str(result['id'])
        return result

    except Exception as e:
        session.rollback()
        logger.error(f"Error updating branding profile: {e}")
        return None
    finally:
        session.close()


def get_branding_profile(profile_id: str) -> Optional[Dict[str, Any]]:
    session = SessionLocal()
    try:
        if isinstance(profile_id, str):
            profile_id = uuid.UUID(profile_id)
            
        profile = session.query(BrandingProfile).filter(BrandingProfile.id == profile_id).first()
        if profile:
            result = _to_dict(profile)
            result['id'] = str(result['id'])
            return result
        return None
    except Exception as e:
        logger.error(f"Error getting branding profile: {e}")
        return None
    finally:
        session.close()


def list_branding_profiles() -> list:
    session = SessionLocal()
    try:
        profiles = session.query(BrandingProfile).order_by(desc(BrandingProfile.created_at)).all()
        result_list = []
        for p in profiles:
            d = _to_dict(p)
            d['id'] = str(d['id'])
            result_list.append(d)
        return result_list
    except Exception as e:
        logger.error(f"Error listing branding profiles: {e}")
        return []
    finally:
        session.close()

