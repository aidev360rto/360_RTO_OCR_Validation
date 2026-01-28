"""Persistence helpers for storing processing results into DB tables.

Functions:
- create_document
- create_processing_run
- create_agent_execution
- persist_agent_output  # route agent outputs into appropriate validation tables
"""
import json
import logging
from typing import Optional, Dict, Any, List
import uuid
from utils.database import get_db_connection
from utils.db_schemas import (
    DocumentsModel,
    ProcessingRunsModel,
    AgentExecutionsModel,
)

logger = logging.getLogger(__name__)


def create_document(document_name: str, document_type: Optional[str], storage_path: str, file_hash: Optional[str] = None, uploaded_by: Optional[str] = None, branding_profile_id: Optional[str] = None,uoc_code: Optional[str] = None ) -> Optional[Dict[str, Any]]:
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO documents (
                        document_name,
                        document_type,
                        storage_path,
                        file_hash,
                        uploaded_by,
                        branding_profile_id,
                        uoc_code
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    RETURNING id, document_name, document_type, storage_path, file_hash, uploaded_by, branding_profile_id, uoc_code,uploaded_at
                    """,
                    (
                        document_name,
                        document_type,
                        storage_path,
                        file_hash,
                        str(uploaded_by) if uploaded_by else None,
                        str(branding_profile_id) if branding_profile_id else None,
                        uoc_code,
                    ),
                )
                row = cur.fetchone()
                conn.commit()
                if not row:
                    return None
                columns = [d[0] for d in cur.description]
                row_dict = dict(zip(columns, row))
                try:
                    model = DocumentsModel(**row_dict)
                    return model.dict()
                except Exception as e:
                    logger.warning("DocumentsModel validation failed: %s", e)
                    return row_dict
    except Exception as e:
        logger.error("Error creating document: %s", e)
        return None


def create_processing_run(document_id: str, pipeline_version: Optional[str] = None, executed_by: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not document_id:
        raise ValueError("document_id is required to create a processing run")
    # coerce uuid to str when necessary
    if isinstance(document_id, uuid.UUID):
        document_id = str(document_id)
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO processing_runs (document_id, pipeline_version, status, executed_by)
                    VALUES (%s, %s, %s, %s)
                    RETURNING id, document_id, pipeline_version, status, executed_by, executed_at, completed_at
                    """,
                    (
                        document_id,
                        pipeline_version,
                        'queued',
                        executed_by,
                    ),
                )
                row = cur.fetchone()
                conn.commit()
                if not row:
                    return None
                columns = [d[0] for d in cur.description]
                row_dict = dict(zip(columns, row))
                try:
                    model = ProcessingRunsModel(**row_dict)
                    return model.dict()
                except Exception as e:
                    logger.warning("ProcessingRunsModel validation failed: %s", e)
                    return row_dict
    except Exception as e:
        logger.error("Error creating processing run: %s", e)
        return None


def create_agent_execution(processing_run_id: str, agent_key: str, raw_response: Dict[str, Any], execution_order: int = 0, status: str = 'completed') -> Optional[Dict[str, Any]]:
    try:
        # coerce uuid types
        if isinstance(processing_run_id, uuid.UUID):
            processing_run_id = str(processing_run_id)

        raw_json = json.dumps(raw_response)
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO agent_executions (processing_run_id, agent_key, execution_order, status, raw_response)
                    VALUES (%s, %s, %s, %s, %s::jsonb)
                    ON CONFLICT (processing_run_id, agent_key) 
                    DO UPDATE SET 
                        execution_order = EXCLUDED.execution_order,
                        status = EXCLUDED.status,
                        raw_response = EXCLUDED.raw_response,
                        completed_at = CURRENT_TIMESTAMP
                    RETURNING id, processing_run_id, agent_key, execution_order, status, raw_response, created_at
                    """,
                    (processing_run_id, agent_key, execution_order, status, raw_json),
                )
                row = cur.fetchone()
                conn.commit()
                if not row:
                    return None
                columns = [d[0] for d in cur.description]
                row_dict = dict(zip(columns, row))
                try:
                    model = AgentExecutionsModel(**row_dict)
                    return model.dict()
                except Exception as e:
                    logger.warning("AgentExecutionsModel validation failed: %s", e)
                    return row_dict
    except Exception as e:
        logger.error("Error creating agent execution: %s", e)
        return None
    
def log_activity(user_id: Optional[str], event_type: str, document_id: Optional[str] = None, 
                 processing_run_id: Optional[str] = None, agent_execution_id: Optional[str] = None,
                 metadata: Optional[Dict[str, Any]] = None) -> None:
    """Log user activity to audit_logs table"""
    try:
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO audit_logs (user_id, event_type, document_id, processing_run_id, agent_execution_id, metadata)
                    VALUES (%s, %s, %s, %s, %s, %s::jsonb)
                    """,
                    (
                        str(user_id) if user_id else None,
                        event_type,
                        str(document_id) if document_id else None,
                        str(processing_run_id) if processing_run_id else None,
                        str(agent_execution_id) if agent_execution_id else None,
                        json.dumps(metadata or {})
                    )
                )
                conn.commit()
                logger.info(f"Activity logged: {event_type} for user {user_id}")
    except Exception as e:
        logger.error(f"Error logging activity: {e}")    


def persist_agent_output(agent_name: str, obj: Dict[str, Any], processing_run_id: str, execution_order: int = 0) -> None:
    """Persist agent JSON output into appropriate validation tables.

    agent_name must be one of: eapc_agent, fs_agent, pe_agent, ke_agent, ac_agent, cv_agent, mapping_agent
    """
    try:
        ae = create_agent_execution(processing_run_id, agent_name, obj, execution_order, status='completed')
        agent_execution_id = None
        if ae and ae.get('id'):
            agent_execution_id = ae.get('id')
            if isinstance(agent_execution_id, uuid.UUID):
                agent_execution_id = str(agent_execution_id)
        
        if not agent_execution_id:
            logger.error("Failed to create agent execution for %s (processing_run=%s). Cannot persist data.", agent_name, processing_run_id)
            raise ValueError(f"agent_execution_id is None for agent {agent_name}. Cannot persist validation data.")
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                if agent_name == 'eapc_agent':
                    cur.execute("DELETE FROM validation_mapping WHERE agent_execution_id = %s", (agent_execution_id,))
                elif agent_name == 'fs_agent':
                    cur.execute("DELETE FROM foundation_skills_mapping WHERE agent_execution_id = %s", (agent_execution_id,))
                elif agent_name == 'pe_agent':
                    cur.execute("DELETE FROM performance_evidence_validation WHERE agent_execution_id = %s", (agent_execution_id,))
                elif agent_name == 'ke_agent':
                    cur.execute("DELETE FROM knowledge_evidence_validation WHERE agent_execution_id = %s", (agent_execution_id,))
                elif agent_name == 'ac_agent':
                    cur.execute("DELETE FROM assessment_conditions_validation WHERE agent_execution_id = %s", (agent_execution_id,))
                elif agent_name == 'cv_agent':
                    cur.execute("DELETE FROM compliance_validation WHERE agent_execution_id = %s", (agent_execution_id,))
                elif agent_name == 'mapping_agent':
                    cur.execute("DELETE FROM mapping_agent WHERE agent_execution_id = %s", (agent_execution_id,))
                conn.commit()
                
        # eapc -> validation_mapping
        if 'validation_mapping' in obj and isinstance(obj['validation_mapping'], list):
            for item in obj['validation_mapping']:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO validation_mapping (agent_execution_id, element, performance_criteria, is_user_modified, modified_by, modified_at, created_at)
                             VALUES (%s, %s, %s::jsonb, %s, %s, %s, CURRENT_TIMESTAMP)
                            """,
                            (
                                agent_execution_id,
                                item.get('element'),
                                json.dumps(item.get('performance_criteria') or []),
                                item.get('is_user_modified', False),
                                item.get('modified_by'),
                                item.get('modified_at')
                            )
                        )
                        conn.commit()
                        
        # fs -> foundation_skills_mapping
        if 'foundation_skills_mapping' in obj and isinstance(obj['foundation_skills_mapping'], list):
            for item in obj['foundation_skills_mapping']:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO foundation_skills_mapping (agent_execution_id, skill_id, skill_name, description, mapping_status, gaps, assessment_activities, validation_notes, is_user_modified, modified_by)
                            VALUES (%s, %s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s)
                            """,
                            (
                                agent_execution_id,
                                item.get('skill_id'),
                                item.get('skill_name'),
                                item.get('description'),
                                item.get('mapping_status'),
                                json.dumps(item.get('gaps') or []),
                                json.dumps(item.get('assessment_activities') or []),
                                json.dumps(item.get('validation_notes') or []),
                                item.get('is_user_modified', False),
                                item.get('modified_by')
                            )
                        )
                        conn.commit()
        # pe -> performance_evidence_validation
        if 'performance_evidence_validation' in obj and isinstance(obj['performance_evidence_validation'], list):
            for item in obj['performance_evidence_validation']:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO performance_evidence_validation (agent_execution_id, evidence, sub_evidence, source_references, assessment_instructions, marking_guide, assessment_instrument, sub_evidence_validations, is_user_modified, modified_by, modified_at, created_at)
                            VALUES (%s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s, %s)
                            """,
                            (
                                agent_execution_id,
                                item.get('evidence'),
                                json.dumps(item.get('sub_evidence') or []),
                                json.dumps(item.get('source_references') or []),
                                json.dumps(item.get('assessment_instructions') or {}),
                                json.dumps(item.get('marking_guide') or {}),
                                json.dumps(item.get('assessment_instrument') or {}),
                                json.dumps(item.get('sub_evidence_validations') or []),
                                item.get('is_user_modified', False),
                                item.get('modified_by'),
                                item.get('modified_at'),
                                item.get('created_at')
                            )
                        )
                        conn.commit()
        # ke -> knowledge_evidence_validation
        if 'knowledge_evidence_validation' in obj and isinstance(obj['knowledge_evidence_validation'], list):
            for item in obj['knowledge_evidence_validation']:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO knowledge_evidence_validation (agent_execution_id, number, heading, level, assessment_instructions, marking_guide, assessment_instrument, children, is_user_modified, modified_by, modified_at, created_at)
                            VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s, %s)
                            """,
                            (
                                agent_execution_id,
                                item.get('number'),
                                item.get('heading'),
                                item.get('level'),
                                json.dumps(item.get('assessment_instructions') or {}),
                                json.dumps(item.get('marking_guide') or {}),
                                json.dumps(item.get('assessment_instrument') or {}),
                                json.dumps(item.get('children') or []),
                                item.get('is_user_modified', False),
                                item.get('modified_by'),
                                item.get('modified_at'),
                                item.get('created_at')
                            )
                        )
                        conn.commit()
        # ac -> assessment_conditions_validation
        if 'assessment_conditions_validation' in obj and isinstance(obj['assessment_conditions_validation'], list):
            for item in obj['assessment_conditions_validation']:
                with get_db_connection() as conn:
                    with conn.cursor() as cur:
                        cur.execute(
                            """
                            INSERT INTO assessment_conditions_validation (agent_execution_id, number, heading, level, assessment_instructions, marking_guide, assessment_instrument, children, is_user_modified, modified_by, modified_at, created_at)
                             VALUES (%s, %s, %s, %s, %s::jsonb, %s::jsonb, %s::jsonb, %s::jsonb, %s, %s, %s, %s)
                            """,
                            (
                                agent_execution_id,
                                item.get('number'),
                                item.get('heading'),
                                item.get('level'), 
                                json.dumps(item.get('assessment_instructions') or {}),
                                json.dumps(item.get('marking_guide') or {}),
                                json.dumps(item.get('assessment_instrument') or {}),
                                json.dumps(item.get('children') or []),
                                item.get('is_user_modified', False),
                                item.get('modified_by'),
                                item.get('modified_at'),
                                item.get('created_at')
                            )
                        )
                        conn.commit()

        # cv -> compliance_validation
        if agent_name == 'cv_agent':
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO compliance_validation (agent_execution_id, elements_and_performance_criteria, foundation_skills, performance_evidence, knowledge_evidence, assessment_conditions, traffic_light_totals)
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            agent_execution_id,
                            json.dumps(obj.get('elements_and_performance_criteria', {})),
                            json.dumps(obj.get('foundation_skills', {})),
                            json.dumps(obj.get('performance_evidence', {})),
                            json.dumps(obj.get('knowledge_evidence', {})),
                            json.dumps(obj.get('assessment_conditions', {})),
                            json.dumps(obj.get('traffic_light_totals', {}))
                        )
                    )
                    conn.commit()

        # mapping -> mapping_agent
        if agent_name == 'mapping_agent' and 'mapping_table' in obj:
            with get_db_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(
                        """
                        INSERT INTO mapping_agent (agent_execution_id, mapping_table)
                        VALUES (%s, %s)
                        """,
                        (
                            agent_execution_id,
                            json.dumps(obj['mapping_table'])
                        )
                    )
                    conn.commit()

        logger.info("Persisted agent output for %s (processing_run=%s, agent_execution_id=%s)", agent_name, processing_run_id, agent_execution_id)

    except Exception as e:
        logger.error("Error persisting agent output for %s: %s", agent_name, e)
        raise


def get_combined_agent_outputs(processing_run_id: str) -> Dict[str, Any]:
    """Retrieve combined outputs from all previous agents for cv_agent and mapping_agent.
    
    Returns a dict with keys: validation_mapping, foundation_skills_mapping, 
    performance_evidence_validation, knowledge_evidence_validation, assessment_conditions_validation
    """
    try:
        combined_data = {}
        
        with get_db_connection() as conn:
            with conn.cursor() as cur:
                # Get validation_mapping from eapc_agent
                cur.execute("""
                    SELECT vm.id, vm.element, vm.performance_criteria
                    FROM validation_mapping vm
                    JOIN agent_executions ae ON vm.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'eapc_agent'
                    ORDER BY vm.created_at, LENGTH(vm.element::TEXT), vm.element, vm.id
                """, (processing_run_id,))
                validation_mapping = []
                for row in cur.fetchall():
                    validation_mapping.append({
                        'id': str(row[0]),
                        'element': row[1],
                        'performance_criteria': row[2] if row[2] else []
                    })
                combined_data['validation_mapping'] = validation_mapping
                # Get foundation_skills_mapping from fs_agent
                cur.execute("""
                    SELECT fsm.id, fsm.skill_id, fsm.skill_name, fsm.description, fsm.mapping_status, 
                           fsm.gaps, fsm.assessment_activities, fsm.validation_notes
                    FROM foundation_skills_mapping fsm
                    JOIN agent_executions ae ON fsm.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'fs_agent'
                    ORDER BY fsm.created_at, LENGTH(fsm.skill_id::TEXT), fsm.skill_id, fsm.id
                """, (processing_run_id,))
                foundation_skills_mapping = []
                for row in cur.fetchall():
                    foundation_skills_mapping.append({
                        'id': str(row[0]),
                        'skill_id': row[1],
                        'skill_name': row[2],
                        'description': row[3],
                        'mapping_status': row[4],
                        'gaps': row[5] if row[5] else [],
                        'assessment_activities': row[6] if row[6] else [],
                        'validation_notes': row[7] if row[7] else []
                    })
                combined_data['foundation_skills_mapping'] = foundation_skills_mapping
                
                # Get performance_evidence_validation from pe_agent
                cur.execute("""
                    SELECT pev.id, pev.evidence, pev.sub_evidence, pev.source_references, 
                           pev.assessment_instructions, pev.marking_guide, pev.assessment_instrument,
                           pev.sub_evidence_validations
                    FROM performance_evidence_validation pev
                    JOIN agent_executions ae ON pev.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'pe_agent'
                    ORDER BY pev.created_at, pev.id
                """, (processing_run_id,))
                performance_evidence_validation = []
                for row in cur.fetchall():
                    performance_evidence_validation.append({
                        'id': str(row[0]),
                        'evidence': row[1],
                        'sub_evidence': row[2] if row[2] else [],
                        'source_references': row[3] if row[3] else [],
                        'assessment_instructions': row[4] if row[4] else {},
                        'marking_guide': row[5] if row[5] else {},
                        'assessment_instrument': row[6] if row[6] else {},
                        'sub_evidence_validations': row[7] if row[7] else []
                    })
                combined_data['performance_evidence_validation'] = performance_evidence_validation
                
                cur.execute("""
                    SELECT kev.id, kev.number, kev.heading, kev.level, kev.assessment_instructions, 
                           kev.marking_guide, kev.assessment_instrument, kev.children
                    FROM knowledge_evidence_validation kev
                    JOIN agent_executions ae ON kev.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'ke_agent'
                    ORDER BY kev.created_at, LENGTH(kev.number::TEXT), kev.number, kev.id
                """, (processing_run_id,))
                knowledge_evidence_validation = []
                for row in cur.fetchall():
                    knowledge_evidence_validation.append({
                        'id': str(row[0]),
                        'number': row[1],
                        'heading': row[2],
                        'level': row[3],
                        'assessment_instructions': row[4] if row[4] else {},
                        'marking_guide': row[5] if row[5] else {},
                        'assessment_instrument': row[6] if row[6] else {},
                        'children': row[7] if row[7] else []
                    })
                combined_data['knowledge_evidence_validation'] = knowledge_evidence_validation
                
                cur.execute("""
                    SELECT acv.id, acv.number, acv.heading, acv.level, acv.assessment_instructions, 
                           acv.marking_guide, acv.assessment_instrument, acv.children
                    FROM assessment_conditions_validation acv
                    JOIN agent_executions ae ON acv.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'ac_agent'
                    ORDER BY acv.created_at, acv.number, acv.id
                """, (processing_run_id,))
                assessment_conditions_validation = []
                for row in cur.fetchall():
                    assessment_conditions_validation.append({
                        'id': str(row[0]),
                        'number': row[1],
                        'heading': row[2],
                        'level': row[3],
                        'assessment_instructions': row[4] if row[4] else {},
                        'marking_guide': row[5] if row[5] else {},
                        'assessment_instrument': row[6] if row[6] else {},
                        'children': row[7] if row[7] else []
                    })
                combined_data['assessment_conditions_validation'] = assessment_conditions_validation

                # Get compliance_validation from cv_agent
                cur.execute("""
                    SELECT elements_and_performance_criteria, foundation_skills, performance_evidence, 
                           knowledge_evidence, assessment_conditions, traffic_light_totals
                    FROM compliance_validation
                    JOIN agent_executions ae ON compliance_validation.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'cv_agent'
                    LIMIT 1
                """, (processing_run_id,))
                cv_row = cur.fetchone()
                if cv_row:
                    combined_data['compliance_validation'] = {
                        'elements_and_performance_criteria': cv_row[0],
                        'foundation_skills': cv_row[1],
                        'performance_evidence': cv_row[2],
                        'knowledge_evidence': cv_row[3],
                        'assessment_conditions': cv_row[4],
                        'traffic_light_totals': cv_row[5]
                    }

                # Get mapping_table from mapping_agent
                combined_data["mapping_table_detailed"] = []
                cur.execute("""
                    SELECT mapping_table
                    FROM mapping_agent
                    JOIN agent_executions ae ON mapping_agent.agent_execution_id = ae.id
                    WHERE ae.processing_run_id = %s AND ae.agent_key = 'mapping_agent'
                    LIMIT 1
                """, (processing_run_id,))
                ma_row = cur.fetchone()
                if ma_row:
                    combined_data['mapping_table_detailed'] = ma_row[0]
                
        logger.info("Retrieved combined agent outputs for processing_run_id: %s", processing_run_id)
        return combined_data
        
    except Exception as e:
        logger.error("Error retrieving combined agent outputs for processing_run_id %s: %s", processing_run_id, e)
        raise

