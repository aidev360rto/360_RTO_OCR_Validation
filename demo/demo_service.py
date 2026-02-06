"""
Demo Service Layer
Business logic for demo session management - CRUD operations and upgrade flow.
"""

import logging
import uuid
from datetime import datetime, timedelta
from typing import Optional, Dict, Any

from utils.database import get_db_connection

logger = logging.getLogger(__name__)

# Demo session expiry time (30 minutes)
DEMO_SESSION_EXPIRY_MINUTES = 30


def create_demo_session(
    trainer_guide_path: str,
    uoc_path: Optional[str] = None,
    uoc_code: Optional[str] = None,
    industry_context: Optional[str] = None,
    email: Optional[str] = None
) -> Optional[Dict[str, Any]]:
    """
    Create a new demo session in the database.
    
    Args:
        trainer_guide_path: Path to uploaded trainer guide file
        uoc_path: Optional path to UoC file
        uoc_code: Optional UoC code if no file provided
        industry_context: Optional industry context string
        email: Optional email for later upgrade
        
    Returns:
        Dict with session data including 'id', or None on failure
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                session_id = str(uuid.uuid4())
                expires_at = datetime.utcnow() + timedelta(minutes=DEMO_SESSION_EXPIRY_MINUTES)
                
                cur.execute("""
                    INSERT INTO demo_sessions (
                        id, email, trainer_guide_path, uoc_path, uoc_code, 
                        industry_context, status, expires_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, 'created', %s)
                    RETURNING id, status, created_at, expires_at
                """, (session_id, email, trainer_guide_path, uoc_path, uoc_code, 
                      industry_context, expires_at))
                
                row = cur.fetchone()
                conn.commit()
                
                if row:
                    return {
                        'id': str(row[0]),
                        'status': row[1],
                        'created_at': row[2].isoformat() if row[2] else None,
                        'expires_at': row[3].isoformat() if row[3] else None,
                        'trainer_guide_path': trainer_guide_path,
                        'uoc_path': uoc_path,
                        'uoc_code': uoc_code
                    }
                return None
                
    except Exception as e:
        logger.error(f"Failed to create demo session: {e}")
        return None


def get_demo_session(session_id: str) -> Optional[Dict[str, Any]]:
    """
    Retrieve a demo session by ID.
    
    Args:
        session_id: UUID of the demo session
        
    Returns:
        Dict with session data or None if not found
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, email, trainer_guide_path, uoc_path, uoc_code,
                           industry_context, eapc_result_json, fs_result_json,
                           pe_result_json, ke_result_json, ac_result_json,
                           cv_result_json, mapping_result_json, status, 
                           created_at, expires_at
                    FROM demo_sessions
                    WHERE id = %s
                """, (session_id,))
                
                row = cur.fetchone()
                if row:
                    return {
                        'id': str(row[0]),
                        'email': row[1],
                        'trainer_guide_path': row[2],
                        'uoc_path': row[3],
                        'uoc_code': row[4],
                        'industry_context': row[5],
                        'eapc_result_json': row[6],
                        'fs_result_json': row[7],
                        'pe_result_json': row[8],
                        'ke_result_json': row[9],
                        'ac_result_json': row[10],
                        'cv_result_json': row[11],
                        'mapping_result_json': row[12],
                        'status': row[13],
                        'created_at': row[14].isoformat() if row[14] else None,
                        'expires_at': row[15].isoformat() if row[15] else None
                    }
                return None
                
    except Exception as e:
        logger.error(f"Failed to get demo session {session_id}: {e}")
        return None


def update_demo_session_status(session_id: str, status: str) -> bool:
    """
    Update the status of a demo session.
    
    Args:
        session_id: UUID of the demo session
        status: New status ('demo_processing', 'demo_done', 'upgraded', etc.)
        
    Returns:
        True if updated successfully, False otherwise
    """
    valid_statuses = ['created', 'demo_processing', 'demo_done', 'upgraded', 
                      'full_processing', 'completed', 'failed', 'expired']
    
    if status not in valid_statuses:
        logger.error(f"Invalid status: {status}")
        return False
        
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE demo_sessions
                    SET status = %s
                    WHERE id = %s
                    RETURNING id
                """, (status, session_id))
                
                row = cur.fetchone()
                conn.commit()
                return row is not None
                
    except Exception as e:
        logger.error(f"Failed to update demo session status: {e}")
        return False


def save_demo_results(session_id: str, results: Dict[str, Any]) -> bool:
    """
    Save all agent results to the demo session.
    
    Args:
        session_id: UUID of the demo session
        results: Dict containing agent outputs (eapc, fs, pe, ke, ac, cv, mapping)
        
    Returns:
        True if saved successfully, False otherwise
    """
    try:
        import json
        
        # Prepare components
        eapc = results.get('eapc_agent_output')
        fs = results.get('fs_agent_output')
        pe = results.get('pe_agent_output')
        ke = results.get('ke_agent_output')
        ac = results.get('ac_agent_output')
        cv = results.get('cv_agent_output')
        mapping = results.get('mapping_agent_output')
        
        def to_jsonb(val):
            if val is None: return None
            return json.dumps(val) if isinstance(val, (dict, list)) else val

        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE demo_sessions
                    SET eapc_result_json = %s::jsonb,
                        fs_result_json = %s::jsonb,
                        pe_result_json = %s::jsonb,
                        ke_result_json = %s::jsonb,
                        ac_result_json = %s::jsonb,
                        cv_result_json = %s::jsonb,
                        mapping_result_json = %s::jsonb,
                        status = 'demo_done'
                    WHERE id = %s
                    RETURNING id
                """, (to_jsonb(eapc), to_jsonb(fs), to_jsonb(pe), to_jsonb(ke), 
                      to_jsonb(ac), to_jsonb(cv), to_jsonb(mapping), session_id))
                
                row = cur.fetchone()
                conn.commit()
                return row is not None
                
    except Exception as e:
        logger.error(f"Failed to save demo results: {e}")
        return False


def is_session_valid(session_id: str) -> tuple[bool, str]:
    """
    Check if a demo session is valid (exists, not expired, correct status).
    
    Args:
        session_id: UUID of the demo session
        
    Returns:
        Tuple of (is_valid, error_message)
    """
    session = get_demo_session(session_id)
    
    if not session:
        return False, "Demo session not found"
    
    # Check expiry
    if session.get('expires_at'):
        expires_at = datetime.fromisoformat(session['expires_at'].replace('Z', '+00:00'))
        if datetime.utcnow().replace(tzinfo=expires_at.tzinfo) > expires_at:
            update_demo_session_status(session_id, 'expired')
            return False, "Demo session has expired. Please start a new demo."
    
    # Check status
    status = session.get('status')
    if status in ['expired', 'failed']:
        return False, f"Demo session is {status}. Please start a new demo."
    
    if status in ['upgraded', 'full_processing', 'completed']:
        return False, "Demo session has already been upgraded."
    
    return True, ""


def delete_expired_sessions() -> int:
    """
    Delete all expired demo sessions (cleanup job).
    
    Returns:
        Number of sessions deleted
    """
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    DELETE FROM demo_sessions
                    WHERE expires_at < NOW()
                    AND status NOT IN ('upgraded', 'completed')
                    RETURNING id
                """)
                
                deleted_count = cur.rowcount
                conn.commit()
                
                logger.info(f"Deleted {deleted_count} expired demo sessions")
                return deleted_count
                
    except Exception as e:
        logger.error(f"Failed to delete expired sessions: {e}")
        return 0


def upgrade_demo_to_full(
    session_id: str,
    user_id: str
) -> Optional[Dict[str, Any]]:
    """
    Upgrade a demo session to full production pipeline.
    Creates document and processing_run records, then maps them.
    
    Args:
        session_id: UUID of the demo session
        user_id: UUID of the authenticated user
        
    Returns:
        Dict with document_id and processing_run_id, or None on failure
    """
    from utils.persistence import create_document, create_processing_run
    
    try:
        # Validate session
        is_valid, error = is_session_valid(session_id)
        if not is_valid:
            logger.error(f"Cannot upgrade: {error}")
            return None
            
        session = get_demo_session(session_id)
        if not session:
            return None
            
        if session.get('status') != 'demo_done':
            logger.error("Demo must be completed before upgrading")
            return None
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Check if already upgraded
                cur.execute("""
                    SELECT document_id FROM demo_to_full_map
                    WHERE demo_session_id = %s
                """, (session_id,))
                
                existing = cur.fetchone()
                if existing:
                    logger.info(f"Session already upgraded to document {existing[0]}")
                    return {'document_id': str(existing[0]), 'already_upgraded': True}
        
        # Create production document
        doc_name = session.get('trainer_guide_path', '').split('/')[-1] or 'demo_document'
        doc = create_document(
            document_name=doc_name,
            document_type='trainer_guide',
            storage_path=session.get('trainer_guide_path'),
            file_hash=None,
            uploaded_by=user_id,
            branding_profile_id=None,
            uoc_code=session.get('uoc_code')
        )
        
        if not doc:
            logger.error("Failed to create document from demo")
            return None
            
        doc_id = str(doc.get('id'))
        
        # Create processing run
        pr = create_processing_run(doc_id, pipeline_version=None, executed_by=user_id)
        if not pr:
            logger.error("Failed to create processing run from demo")
            return None
            
        pr_id = str(pr.get('id'))
        
        # Map demo to full
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO demo_to_full_map (demo_session_id, document_id, processing_run_id)
                    VALUES (%s, %s, %s)
                """, (session_id, doc_id, pr_id))
                
                # Update demo session status
                cur.execute("""
                    UPDATE demo_sessions SET status = 'upgraded' WHERE id = %s
                """, (session_id,))
                
                conn.commit()
        
        logger.info(f"Demo {session_id} upgraded to document {doc_id}")
        
        return {
            'document_id': doc_id,
            'processing_run_id': pr_id,
            'trainer_guide_path': session.get('trainer_guide_path'),
            'uoc_path': session.get('uoc_path'),
            'uoc_code': session.get('uoc_code'),
            'industry_context': session.get('industry_context')
        }
        
    except Exception as e:
        logger.error(f"Failed to upgrade demo to full: {e}")
        return None


def get_demo_results_for_display(session_id: str) -> Optional[Dict[str, Any]]:
    """
    Get all agent results formatted for display.
    
    Args:
        session_id: UUID of the demo session
        
    Returns:
        Dict with all agent results and section indicators
    """
    session = get_demo_session(session_id)
    
    if not session:
        return None
        
    return {
        'demo_session_id': session_id,
        'status': session.get('status'),
        'eapc_result': session.get('eapc_result_json'),
        'results': {
            'foundation_skills_mapping': {
                'title': 'Foundation Skills Mapping', 
                'locked': False, 
                'data': session.get('fs_result_json')
            },
            'performance_evidence_validation': {
                'title': 'Performance Evidence Validation', 
                'locked': False, 
                'data': session.get('pe_result_json')
            },
            'knowledge_evidence_validation': {
                'title': 'Knowledge Evidence Validation', 
                'locked': False, 
                'data': session.get('ke_result_json')
            },
            'assessment_conditions_validation': {
                'title': 'Assessment Conditions Validation', 
                'locked': False, 
                'data': session.get('ac_result_json')
            },
            # 'compliance_validation': {
            #     'title': 'Compliance Validation', 
            #     'locked': False, 
            #     'data': session.get('cv_result_json')
            # },
            # 'mapping_table': {
            #     'title': 'Mapping Table', 
            #     'locked': False, 
            #     'data': session.get('mapping_result_json')
            # }
        },
        'can_upgrade': session.get('status') == 'demo_done'
    }
