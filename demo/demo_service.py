"""
Demo Service Layer
Business logic for demo session management - CRUD operations and upgrade flow.
"""

import logging
import os
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
import json

from database.engine import SessionLocal
from database.models import DemoSession, DemoToFullMap
from crm_integration.zoho_service import ZohoCRMService
from utils.user_service import normalize_email

zoho_service = ZohoCRMService()

logger = logging.getLogger(__name__)

# Demo session expiry time (24 hours)
DEMO_SESSION_EXPIRY_MINUTES = 1440
DEMO_COUNTER_LIMIT = int(os.environ.get('DEMO_COUNTER', 2))

DEMO_TAKEN_STATUSES = [
    'demo_processing',
    'demo_done',
    'upgraded',
    'full_processing',
    'completed',
    'converted',
]


def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


def get_demo_counter_limit() -> int:
    """Return the configured maximum number of demos allowed per email.
    Supports both upper‑case and mixed‑case env keys for backward compatibility.
    """
    # Try the canonical key first
    limit_str = os.getenv('DEMO_COUNTER')
    # Fallback to a case‑insensitive search (e.g., "Demo_counter")
    if limit_str is None:
        for key, value in os.environ.items():
            if key.lower() == 'demo_counter':
                limit_str = value
                break
    # If still not found, use the package default
    if not limit_str:
        limit_str = str(DEMO_COUNTER_LIMIT)
    try:
        limit = int(limit_str)
    except (TypeError, ValueError):
        limit = DEMO_COUNTER_LIMIT
    # Ensure at least 2 demos are allowed
    return max(2, limit)


def is_demo_unlimited_for_email(email: str) -> bool:
    """Check if the latest demo session for this email has unlimited access."""
    if not email:
        return False
    session = SessionLocal()
    try:
        from sqlalchemy import func
        normalized_email = normalize_email(email)
        latest = session.query(DemoSession).filter(
            func.lower(DemoSession.email) == normalized_email,
            DemoSession.is_demo.is_(True)
        ).order_by(DemoSession.created_at.desc()).first()
        return bool(latest and latest.demo_unlimited)
    except Exception as e:
        logger.error(f"Failed to check demo unlimited status for {email}: {e}")
        return False
    finally:
        session.close()


def demo_session_has_been_taken(demo_session: Optional[Dict[str, Any]]) -> bool:
    """True when a demo session has already consumed an upload/processing slot."""
    if not demo_session:
        return False
    trainer_guide_path = demo_session.get('trainer_guide_path')
    if trainer_guide_path:
        return True
    return demo_session.get('status') in DEMO_TAKEN_STATUSES


def get_demo_usage_count_by_email(email: str) -> int:
    """
    Count demos already consumed by an email.
    Lead-only rows are ignored; uploaded/processed demo rows count.
    """
    if not email:
        return 0

    session = SessionLocal()
    try:
        from sqlalchemy import and_, func, or_

        normalized_email = normalize_email(email)
        return session.query(DemoSession).filter(
            func.lower(DemoSession.email) == normalized_email,
            DemoSession.is_demo.is_(True),
            or_(
                and_(
                    DemoSession.trainer_guide_path.isnot(None),
                    DemoSession.trainer_guide_path != '',
                ),
                DemoSession.status.in_(DEMO_TAKEN_STATUSES),
            )
        ).count()
    except Exception as e:
        logger.error(f"Failed to count demo usage for {email}: {e}")
        return 0
    finally:
        session.close()


def create_demo_session(
    trainer_guide_path: str,
    uoc_path: Optional[str] = None,
    uoc_code: Optional[str] = None,
    industry_context: Optional[str] = None,
    email: Optional[str] = None,
    accept_terms: bool = False,
    origin_source: str = 'direct',
    utm_source: Optional[str] = None,
    utm_medium: Optional[str] = None,
    utm_campaign: Optional[str] = None,
    utm_content: Optional[str] = None,
    utm_term: Optional[str] = None,
    demo_counter: int = 0
) -> Optional[Dict[str, Any]]:
    """
    Create a new demo session in the database.
    """
    session = SessionLocal()
    try:
        session_id = uuid.uuid4()
        expires_at = datetime.now(timezone.utc) + timedelta(minutes=DEMO_SESSION_EXPIRY_MINUTES)
        
        # Check if latest session has demo_unlimited set to propagate it
        inherited_unlimited = False
        if email:
            try:
                from sqlalchemy import func
                normalized_email = normalize_email(email)
                latest = session.query(DemoSession).filter(
                    func.lower(DemoSession.email) == normalized_email
                ).order_by(DemoSession.created_at.desc()).first()
                if latest:
                    inherited_unlimited = bool(latest.demo_unlimited)
            except Exception as inherit_err:
                logger.error(f"Failed to inherit demo_unlimited flag: {inherit_err}")

        new_session = DemoSession(
            id=session_id,
            email=email,
            trainer_guide_path=trainer_guide_path,
            uoc_path=uoc_path,
            uoc_code=uoc_code,
            industry_context=industry_context,
            status='created',
            expires_at=expires_at,
            is_demo=True,
            accept_terms=accept_terms,
            origin_source=origin_source,
            utm_source=utm_source,
            utm_medium=utm_medium,
            utm_campaign=utm_campaign,
            utm_content=utm_content,
            utm_term=utm_term,
            demo_counter=demo_counter,
            demo_unlimited=inherited_unlimited
        )
        
        session.add(new_session)
        session.commit()
        session.refresh(new_session)
        
        d = _to_dict(new_session)
        d['id'] = str(d['id'])
        if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
        if d.get('expires_at'): d['expires_at'] = d['expires_at'].isoformat()
        
        # Trigger Zoho sync for the new demo lead
        try:
            zoho_service.sync_demo_session_in_background(d['id'])
        except Exception as ze:
            logger.error(f"Failed to trigger Zoho demo sync: {ze}")
            
        return d
                
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to create demo session: {e}")
        return None
    finally:
        session.close()


def create_or_update_demo_lead(
    email: str,
    accept_terms: bool = True,
    origin_source: str = 'direct',
    utm_source: Optional[str] = None,
    utm_medium: Optional[str] = None,
    utm_campaign: Optional[str] = None,
    utm_content: Optional[str] = None,
    utm_term: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """
    Store a lead-only demo session when a visitor accepts terms before
    uploading files or taking the demo.
    """
    session = SessionLocal()
    try:
        from sqlalchemy import func

        email = normalize_email(email)
        demo_session = session.query(DemoSession).filter(
            func.lower(DemoSession.email) == email
        ).order_by(DemoSession.created_at.desc()).first()

        inherited_unlimited = False
        if demo_session:
            inherited_unlimited = bool(demo_session.demo_unlimited)

        if demo_session and not demo_session.is_registered:
            demo_session.accept_terms = bool(accept_terms)
            demo_session.origin_source = origin_source or demo_session.origin_source or 'direct'
            demo_session.utm_source = utm_source or demo_session.utm_source
            demo_session.utm_medium = utm_medium or demo_session.utm_medium
            demo_session.utm_campaign = utm_campaign or demo_session.utm_campaign
            demo_session.utm_content = utm_content or demo_session.utm_content
            demo_session.utm_term = utm_term or demo_session.utm_term
        else:
            demo_session = DemoSession(
                id=uuid.uuid4(),
                email=email,
                trainer_guide_path='',
                status='created',
                expires_at=datetime.now(timezone.utc) + timedelta(minutes=DEMO_SESSION_EXPIRY_MINUTES),
                is_demo=True,
                accept_terms=bool(accept_terms),
                origin_source=origin_source or 'direct',
                utm_source=utm_source,
                utm_medium=utm_medium,
                utm_campaign=utm_campaign,
                utm_content=utm_content,
                utm_term=utm_term,
                demo_unlimited=inherited_unlimited
            )
            session.add(demo_session)

        session.commit()
        session.refresh(demo_session)

        d = _to_dict(demo_session)
        d['id'] = str(d['id'])
        if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
        if d.get('expires_at'): d['expires_at'] = d['expires_at'].isoformat()

        try:
            zoho_service.sync_demo_session_in_background(d['id'])
        except Exception as ze:
            logger.error(f"Failed to trigger Zoho demo lead sync: {ze}")

        return d
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to create/update demo lead for {email}: {e}")
        return None
    finally:
        session.close()


def attach_upload_to_demo_session(
    session_id: str,
    trainer_guide_path: str,
    uoc_path: Optional[str] = None,
    uoc_code: Optional[str] = None,
    industry_context: Optional[str] = None,
    accept_terms: bool = False,
    origin_source: str = 'direct',
    utm_source: Optional[str] = None,
    utm_medium: Optional[str] = None,
    utm_campaign: Optional[str] = None,
    utm_content: Optional[str] = None,
    utm_term: Optional[str] = None,
    demo_counter: int = 0
) -> Optional[Dict[str, Any]]:
    """
    Attach uploaded demo files to a lead-only demo session.
    """
    session = SessionLocal()
    try:
        demo_session_id = uuid.UUID(session_id) if isinstance(session_id, str) else session_id
        demo_session = session.query(DemoSession).filter(DemoSession.id == demo_session_id).first()
        if not demo_session:
            return None

        demo_session.trainer_guide_path = trainer_guide_path
        demo_session.uoc_path = uoc_path
        demo_session.uoc_code = uoc_code
        demo_session.industry_context = industry_context
        demo_session.accept_terms = bool(accept_terms) or bool(demo_session.accept_terms)
        demo_session.origin_source = origin_source or demo_session.origin_source or 'direct'
        demo_session.utm_source = utm_source or demo_session.utm_source
        demo_session.utm_medium = utm_medium or demo_session.utm_medium
        demo_session.utm_campaign = utm_campaign or demo_session.utm_campaign
        demo_session.utm_content = utm_content or demo_session.utm_content
        demo_session.utm_term = utm_term or demo_session.utm_term
        demo_session.demo_counter = demo_counter
        demo_session.status = 'created'
        demo_session.expires_at = datetime.now(timezone.utc) + timedelta(minutes=DEMO_SESSION_EXPIRY_MINUTES)

        session.commit()
        session.refresh(demo_session)

        d = _to_dict(demo_session)
        d['id'] = str(d['id'])
        if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
        if d.get('expires_at'): d['expires_at'] = d['expires_at'].isoformat()

        try:
            zoho_service.sync_demo_session_in_background(d['id'])
        except Exception as ze:
            logger.error(f"Failed to trigger Zoho demo upload sync: {ze}")

        return d
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to attach upload to demo session {session_id}: {e}")
        return None
    finally:
        session.close()


def pin_demo_files_to_session(
    session_id: str,
    tg_paths: list,
    uoc_path: Optional[str],
    upload_folder: str = 'uploads',
) -> tuple:
    """
    Copy demo uploads into uploads/demo/{session_id}/ so upgrade can find them later.
    Returns (pinned_tg_paths, pinned_uoc_path).
    """
    import shutil

    session_dir = os.path.abspath(os.path.join(upload_folder, 'demo', str(session_id)))
    os.makedirs(session_dir, exist_ok=True)

    pinned_tg = []
    for src in tg_paths or []:
        if not src:
            continue
        basename = os.path.basename(str(src).replace('/', os.sep).replace('\\', os.sep))
        if not basename:
            continue
        dest = os.path.join(session_dir, basename)
        src_abs = os.path.abspath(src) if os.path.exists(src) else None
        if src_abs and os.path.normpath(src_abs) != os.path.normpath(dest):
            shutil.copy2(src_abs, dest)
        if os.path.exists(dest):
            pinned_tg.append(os.path.abspath(dest))
        elif src_abs:
            pinned_tg.append(src_abs)

    pinned_uoc = None
    if uoc_path:
        basename = os.path.basename(str(uoc_path).replace('/', os.sep).replace('\\', os.sep))
        dest = os.path.join(session_dir, basename)
        src_abs = os.path.abspath(uoc_path) if os.path.exists(uoc_path) else None
        if src_abs and os.path.normpath(src_abs) != os.path.normpath(dest):
            shutil.copy2(src_abs, dest)
        if os.path.exists(dest):
            pinned_uoc = os.path.abspath(dest)
        elif src_abs:
            pinned_uoc = src_abs

    return pinned_tg, pinned_uoc


def update_demo_session_file_paths(
    session_id: str,
    trainer_guide_path: str,
    uoc_path: Optional[str] = None,
) -> bool:
    """Persist pinned file paths on the demo session row."""
    session = SessionLocal()
    try:
        demo_session = session.query(DemoSession).filter(
            DemoSession.id == uuid.UUID(str(session_id))
        ).first()
        if not demo_session:
            return False
        demo_session.trainer_guide_path = trainer_guide_path
        demo_session.uoc_path = uoc_path
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to update demo file paths for {session_id}: {e}")
        return False
    finally:
        session.close()


def persist_pinned_demo_files(
    session_id: str,
    tg_paths: list,
    uoc_path: Optional[str],
    upload_folder: str = 'uploads',
) -> Optional[tuple]:
    """Pin demo files to a session folder and update the database paths."""
    pinned_tg, pinned_uoc = pin_demo_files_to_session(
        session_id, tg_paths, uoc_path, upload_folder=upload_folder
    )
    if not pinned_tg:
        return None
    tg_path_str = ';'.join(pinned_tg)
    if not update_demo_session_file_paths(session_id, tg_path_str, pinned_uoc):
        return None
    return tg_path_str, pinned_uoc


def get_latest_demo_session_with_upload_by_email(email: str) -> Optional[Dict[str, Any]]:
    """Most recent demo session for an email that has uploaded trainer guide files."""
    if not email:
        return None
    session = SessionLocal()
    try:
        from sqlalchemy import func, and_

        demo_session = session.query(DemoSession).filter(
            func.lower(DemoSession.email) == normalize_email(email),
            and_(
                DemoSession.trainer_guide_path.isnot(None),
                DemoSession.trainer_guide_path != '',
            ),
            DemoSession.status.in_(['created', 'demo_processing', 'demo_done', 'converted']),
        ).order_by(DemoSession.created_at.desc()).first()

        if demo_session:
            d = _to_dict(demo_session)
            d['id'] = str(d['id'])
            if d.get('created_at'):
                d['created_at'] = d['created_at'].isoformat()
            if d.get('expires_at'):
                d['expires_at'] = d['expires_at'].isoformat()
            return d
        return None
    except Exception as e:
        logger.error(f"Failed to get upload demo session for {email}: {e}")
        return None
    finally:
        session.close()


def resolve_demo_session_for_upgrade(
    email: str,
    preferred_session_id: Optional[str] = None,
) -> tuple:
    """
    Find a demo session and resolved trainer-guide paths for upgrade.
    Returns (session_dict, tg_paths_list).
    """
    from utils.Tools import normalize_trainer_guide_paths

    candidates = []
    seen_ids = set()

    if preferred_session_id:
        preferred = get_demo_session(preferred_session_id)
        if preferred:
            candidates.append(preferred)
            seen_ids.add(preferred.get('id'))

    if email:
        latest = get_latest_demo_session_with_upload_by_email(email)
        if latest and latest.get('id') not in seen_ids:
            candidates.append(latest)

    for session_data in candidates:
        session_id = session_data.get('id')
        tg_paths = normalize_trainer_guide_paths(
            session_data.get('trainer_guide_path'),
            demo_session_id=session_id,
            uoc_path_hint=session_data.get('uoc_path'),
        )
        if tg_paths:
            return session_data, tg_paths

    return None, []


def get_latest_demo_session_by_email(email: str) -> Optional[Dict[str, Any]]:
    """
    Retrieve the most recent demo session for a given email.
    """
    session = SessionLocal()
    try:
        from sqlalchemy import func
        demo_session = session.query(DemoSession).filter(
            func.lower(DemoSession.email) == normalize_email(email)
        ).order_by(DemoSession.created_at.desc()).first()
        
        if demo_session:
            d = _to_dict(demo_session)
            d['id'] = str(d['id'])
            if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
            if d.get('expires_at'): d['expires_at'] = d['expires_at'].isoformat()
            return d
            
        return None
    except Exception as e:
        logger.error(f"Failed to get demo session for email {email}: {e}")
        return None
    finally:
        session.close()


def get_demo_session(session_id: str) -> Optional[Dict[str, Any]]:
    """
    Retrieve a demo session by ID.
    """
    session = SessionLocal()
    try:
        if isinstance(session_id, str):
            session_id = uuid.UUID(session_id)
            
        demo_session = session.query(DemoSession).filter(DemoSession.id == session_id).first()
        
        if demo_session:
            d = _to_dict(demo_session)
            d['id'] = str(d['id'])
            if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
            if d.get('expires_at'): d['expires_at'] = d['expires_at'].isoformat()
            return d
            
        return None
    except Exception as e:
        logger.error(f"Failed to get demo session {session_id}: {e}")
        return None
    finally:
        session.close()


def update_demo_session_status(session_id: str, status: str) -> bool:
    """
    Update the status of a demo session.
    """
    valid_statuses = ['created', 'demo_processing', 'demo_done', 'upgraded', 
                      'full_processing', 'completed', 'failed', 'expired', 'converted']
    
    if status not in valid_statuses:
        logger.error(f"Invalid status: {status}")
        return False
        
    session = SessionLocal()
    try:
        if isinstance(session_id, str):
            session_id = uuid.UUID(session_id)
            
        demo_session = session.query(DemoSession).filter(DemoSession.id == session_id).first()
        if demo_session:
            previous_status = demo_session.status
            demo_session.status = status
            session.commit()

            # Trigger background Zoho CRM sync on status change (e.g. demo_done)
            if demo_session.email:
                try:
                    zoho_service.sync_demo_session_in_background(str(session_id))
                except Exception as ze:
                    logger.error(f"Failed to trigger Zoho demo status update sync for session {session_id}: {ze}")

            if status == 'failed' and previous_status != 'failed':
                try:
                    from modules.admin.audit_service import log_audit

                    log_audit(
                        None,
                        'VALIDATION_FAILED',
                        f"Demo session marked failed: {session_id}",
                        metadata={
                            'demo_session_id': str(session_id),
                            'email': demo_session.email,
                            'uoc_code': demo_session.uoc_code,
                            'previous_status': previous_status,
                            'status': status
                        }
                    )
                except Exception as audit_error:
                    logger.error(f"Failed to create audit log for failed demo session {session_id}: {audit_error}")

            return True
        return False
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to update demo session status: {e}")
        return False
    finally:
        session.close()


def update_demo_session_email_status(session_id: str, success: bool, error_message: Optional[str] = None) -> bool:
    """
    Update email delivery status on a demo session record.
    """
    session = SessionLocal()
    try:
        demo_session_id = uuid.UUID(session_id) if isinstance(session_id, str) else session_id
        demo_session = session.query(DemoSession).filter(DemoSession.id == demo_session_id).first()
        if not demo_session:
            return False

        demo_session.is_email_sent = bool(success)
        demo_session.email_status = 'SENT' if success else 'FAILED'
        demo_session.email_sent_at = datetime.now(timezone.utc)
        demo_session.email_error = None if success else (str(error_message) if error_message else 'Email delivery failed')

        session.commit()
        return True
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to update demo session email status for {session_id}: {e}")
        return False
    finally:
        session.close()


def save_demo_results(session_id: str, results: Dict[str, Any]) -> bool:
    """
    Save all agent results to the demo session.
    """
    session = SessionLocal()
    try:
        if isinstance(session_id, str):
            session_id = uuid.UUID(session_id)
            
        demo_session = session.query(DemoSession).filter(DemoSession.id == session_id).first()
        if not demo_session:
            return False

        # Ensure values are dicts/lists (not JSON strings) before storing in JSONB columns
        demo_session.eapc_result_json = _parse_json_field(results.get('eapc_agent_output'))
        demo_session.fs_result_json = _parse_json_field(results.get('fs_agent_output'))
        demo_session.pe_result_json = _parse_json_field(results.get('pe_agent_output'))
        demo_session.ke_result_json = _parse_json_field(results.get('ke_agent_output'))
        demo_session.ac_result_json = _parse_json_field(results.get('ac_agent_output'))
        demo_session.cv_result_json = _parse_json_field(results.get('cv_agent_output'))
        demo_session.mapping_result_json = _parse_json_field(results.get('mapping_agent_output'))
        demo_session.uoc_extraction = _parse_json_field(results.get('extracted_uoc_json_output'))
        demo_session.status = 'demo_processing'  # Stay processing; controller sets 'demo_done' after delay + email
        
        session.commit()
        
        # Trigger Zoho sync to update demo results/status
        try:
            zoho_service.sync_demo_session_in_background(str(session_id))
        except Exception as ze:
            logger.error(f"Failed to trigger Zoho demo results sync: {ze}")
            
        return True
                
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to save demo results: {e}")
        return False
    finally:
        session.close()


def is_session_valid(session_id: str) -> tuple[bool, str]:
    """
    Check if a demo session is valid (exists, not expired, correct status).
    """
    session_data = get_demo_session(session_id)
    
    if not session_data:
        return False, "Demo session not found"
    
    # Check expiry
    if session_data.get('expires_at'):
        # Check timezone awareness
        expires_at_str = session_data['expires_at']
        if expires_at_str.endswith('Z'):
            expires_at_str = expires_at_str.replace('Z', '+00:00')
        expires_at = datetime.fromisoformat(expires_at_str)
        
        if datetime.now(timezone.utc) > expires_at:
            update_demo_session_status(session_id, 'expired')
            return False, "Demo session has expired. Please start a new demo."
    
    # Check status
    status = session_data.get('status')
    if status in ['expired', 'failed']:
        return False, f"Demo session is {status}. Please start a new demo."
    
    if status in ['upgraded', 'full_processing', 'completed']:
        return False, "Demo session has already been upgraded."
    
    return True, ""


def delete_expired_sessions() -> int:
    """
    Delete all expired demo sessions (cleanup job).
    """
    session = SessionLocal()
    try:
        now = datetime.now(timezone.utc)
        # Delete sessions where expires_at < now AND status NOT IN ('upgraded', 'completed')
        deleted_count = session.query(DemoSession).filter(
            DemoSession.expires_at < now,
            ~DemoSession.status.in_(['demo_done', 'upgraded', 'completed', 'converted'])
        ).delete(synchronize_session=False)
        
        session.commit()
        logger.info(f"Deleted {deleted_count} expired demo sessions")
        return deleted_count
                
    except Exception as e:
        session.rollback()
        logger.error(f"Failed to delete expired sessions: {e}")
        return 0
    finally:
        session.close()


def upgrade_demo_to_full(
    session_id: str,
    user_id: str
) -> Optional[Dict[str, Any]]:
    """
    Upgrade a demo session to full production pipeline.
    Creates document and processing_run records, then maps them.
    """
    from utils.persistence import create_document, create_processing_run
    
    # Logic:
    # 1. Validate session
    # 2. Check overlap
    # 3. Create doc
    # 4. Create run
    # 5. Map
    
    try:
        session_data = get_demo_session(session_id)
        if not session_data:
            logger.error(f"Cannot upgrade: Demo session {session_id} not found")
            return None

        session_uuid = uuid.UUID(str(session_id)) if isinstance(session_id, str) else session_id

        # Check if already upgraded first
        session = SessionLocal()
        try:
            existing = session.query(DemoToFullMap).filter(DemoToFullMap.demo_session_id == session_uuid).first()
            if existing:
                logger.info(f"Session {session_id} already upgraded to document {existing.document_id}")
                return {
                    'document_id': str(existing.document_id),
                    'processing_run_id': str(existing.processing_run_id),
                    'already_upgraded': True,
                    'trainer_guide_path': session_data.get('trainer_guide_path'),
                    'uoc_path': session_data.get('uoc_path'),
                    'uoc_code': session_data.get('uoc_code'),
                    'industry_context': session_data.get('industry_context'),
                }
        finally:
            session.close()

        # Validate session
        is_valid, error = is_session_valid(session_id)
        if not is_valid and session_data.get('status') != 'upgraded':
            logger.error(f"Cannot upgrade: {error}")
            return None

        if session_data.get('status') not in ['demo_done', 'converted', 'upgraded']:
            logger.error(f"Demo must be completed before upgrading (current status: {session_data.get('status')})")
            return None

        # Create production document
        # trainer_guide_path may be a semicolon-separated list of paths (multi-file upload)
        tg_path_raw = session_data.get('trainer_guide_path', '')
        first_tg_path = tg_path_raw.split(';')[0].strip() if tg_path_raw else ''
        doc_name = os.path.basename(first_tg_path) or 'demo_document'
        doc = create_document(
            document_name=doc_name,
            document_type='trainer_guide',
            storage_path=session_data.get('trainer_guide_path'),
            file_hash=None,
            uploaded_by=user_id,
            branding_profile_id=None,
            uoc_code=session_data.get('uoc_code')
        )
        
        if not doc:
            logger.error("Failed to create document from demo")
            return None
            
        doc_id = doc.get('id')
        
        # Create processing run
        pr = create_processing_run(doc_id, pipeline_version=None, executed_by=user_id)
        if not pr:
            logger.error("Failed to create processing run from demo")
            return None
            
        pr_id = pr.get('id')
        
        # Map demo to full and update status
        session = SessionLocal()
        try:
            new_map = DemoToFullMap(
                demo_session_id=session_uuid,
                document_id=uuid.UUID(doc_id),
                processing_run_id=uuid.UUID(pr_id)
            )
            session.add(new_map)
            
            # Update demo session status
            demo_session_obj = session.query(DemoSession).filter(DemoSession.id == session_uuid).first()
            if demo_session_obj:
                demo_session_obj.status = 'upgraded'
            
            session.commit()
            
        except Exception as e:
            session.rollback()
            raise e
        finally:
            session.close()
        
        logger.info(f"Demo {session_id} upgraded to document {doc_id}")
        
        return {
            'document_id': doc_id,
            'processing_run_id': pr_id,
            'trainer_guide_path': session_data.get('trainer_guide_path'),
            'uoc_path': session_data.get('uoc_path'),
            'uoc_code': session_data.get('uoc_code'),
            'industry_context': session_data.get('industry_context')
        }

    except Exception as e:
        logger.error(f"Failed to upgrade demo to full: {e}")
        return None


def _parse_json_field(value):
    """
    Parse a field that may be a JSON string, a markdown-wrapped JSON string, 
    or already a dict/list. Handles double-encoding recursively.
    """
    if value is None:
        return None
    
    if not isinstance(value, str):
        return value

    import re
    cleaned = value.strip()
    match = re.search(r'^```(?:json)?\s*(.*?)\s*```$', cleaned, re.DOTALL | re.IGNORECASE)
    if match:
        cleaned = match.group(1).strip()
    
    try:
        parsed = json.loads(cleaned)
        
        if isinstance(parsed, str):
            trimmed = parsed.strip()
            if (trimmed.startswith('{') and trimmed.endswith('}')) or \
               (trimmed.startswith('[') and trimmed.endswith(']')):
                return _parse_json_field(parsed)
        
        return parsed
    except (json.JSONDecodeError, ValueError):
        try:
            starts = [cleaned.find('{'), cleaned.find('[')]
            ends = [cleaned.rfind('}'), cleaned.rfind(']')]
            valid_starts = [s for s in starts if s != -1]
            valid_ends = [e for e in ends if e != -1]
            
            if valid_starts and valid_ends:
                start = min(valid_starts)
                end = max(valid_ends)
                if start < end:
                    return _parse_json_field(cleaned[start:end+1])
        except:
            pass
        return cleaned


def get_demo_results_for_display(session_id: str) -> Optional[Dict[str, Any]]:
    """
    Get all agent results formatted for display.
    """
    session_data = get_demo_session(session_id)
    
    if not session_data:
        return None
        
    return {
        'demo_session_id': session_id,
        'status': session_data.get('status'),
        'eapc_result': _parse_json_field(session_data.get('eapc_result_json')),
        'results': {
            'foundation_skills_mapping': {
                'title': 'Foundation Skills Mapping', 
                'locked': False, 
                'data': _parse_json_field(session_data.get('fs_result_json'))
            },
            'performance_evidence_validation': {
                'title': 'Performance Evidence Validation', 
                'locked': False, 
                'data': _parse_json_field(session_data.get('pe_result_json'))
            },
            'knowledge_evidence_validation': {
                'title': 'Knowledge Evidence Validation', 
                'locked': False, 
                'data': _parse_json_field(session_data.get('ke_result_json'))
            },
            'assessment_conditions_validation': {
                'title': 'Assessment Conditions Validation', 
                'locked': False, 
                'data': _parse_json_field(session_data.get('ac_result_json'))
            },
            # 'compliance_validation': {
            #     'title': 'Compliance Validation', 
            #     'locked': False, 
            #     'data': session_data.get('cv_result_json')
            # },
            # 'mapping_table': {
            #     'title': 'Mapping Table', 
            #     'locked': False, 
            #     'data': session_data.get('mapping_result_json')
            # }
        },
        'can_upgrade': session_data.get('status') in ['demo_done', 'converted']
    }


def get_demo_to_full_mapping(demo_session_id: str) -> Optional[Dict[str, Any]]:
    """
    Get the mapping from demo session to production records.
    """
    session = SessionLocal()
    try:
        if isinstance(demo_session_id, str):
            demo_session_id = uuid.UUID(demo_session_id)
            
        mapping = session.query(DemoToFullMap).filter(DemoToFullMap.demo_session_id == demo_session_id).first()
        
        if mapping:
            return {
                'demo_session_id': str(mapping.demo_session_id),
                'document_id': str(mapping.document_id),
                'processing_run_id': str(mapping.processing_run_id),
                'created_at': mapping.created_at.isoformat() if mapping.created_at else None
            }
        return None
    except Exception as e:
        logger.error(f"Failed to get demo mapping: {e}")
        return None
    finally:
        session.close()
