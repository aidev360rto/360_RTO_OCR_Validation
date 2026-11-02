"""Persistence helpers for storing processing results into DB tables.

Functions:
- create_document
- create_processing_run
- create_agent_execution
- persist_agent_output  # route agent outputs into appropriate validation tables
"""
import json
import logging
import os
from typing import Optional, Dict, Any, List
import uuid
from datetime import datetime

from sqlalchemy import Integer, cast, desc, func

from database.engine import SessionLocal
from database.models import (
    Document, ProcessingRun, AgentExecution, AuditLog,
    ValidationMapping, FoundationSkillsMapping, PerformanceEvidenceValidation,
    KnowledgeEvidenceValidation, AssessmentConditionsValidation,
    ComplianceValidation, MappingAgent, RectificationPlanAgent, DocumentVersion,
    CreditWallet, CreditLedger, AutoRectificationOutput
)

logger = logging.getLogger(__name__)


def _to_dict(obj):
    """Helper to convert SQLAlchemy object to dictionary"""
    if not obj:
        return None
    return {c.name: getattr(obj, c.name) for c in obj.__table__.columns}


def create_document(document_name: str, document_type: Optional[str], storage_path: str, file_hash: Optional[str] = None, uploaded_by: Optional[str] = None, branding_profile_id: Optional[str] = None, uoc_code: Optional[str] = None, publisher_name: Optional[str] = None) -> Optional[Dict[str, Any]]:
    session = SessionLocal()
    try:
        if isinstance(uploaded_by, str):
            uploaded_by = uuid.UUID(uploaded_by)
        if isinstance(branding_profile_id, str):
            branding_profile_id = uuid.UUID(branding_profile_id)
        if uoc_code:
            uoc_code = uoc_code.strip()
        if publisher_name:
            publisher_name = publisher_name.strip() or None

        doc = Document(
            document_name=document_name,
            document_type=document_type,
            storage_path=storage_path,
            file_hash=file_hash,
            uploaded_by=uploaded_by,
            branding_profile_id=branding_profile_id,
            uoc_code=uoc_code,
            publisher_name=publisher_name,
        )
        session.add(doc)
        session.flush() # Get doc.id

        if uploaded_by and uoc_code:
            max_version = session.query(func.max(DocumentVersion.report_version))\
                .join(Document, DocumentVersion.document_id == Document.id)\
                .filter(
                    Document.uploaded_by == uploaded_by,
                    func.upper(Document.uoc_code) == func.upper(uoc_code),
                    Document.id != doc.id
                ).scalar()
            
            report_version = (max_version + 1) if max_version is not None else 1
            
            # Create DocumentVersion entry
            doc_version = DocumentVersion(
                document_id=doc.id,
                report_version=report_version,
                is_latest=True
            )
            session.add(doc_version)
            
            # Update any previous versions of this user+uoc to is_latest=False
            previous_version_ids = session.query(DocumentVersion.id)\
                .join(Document, DocumentVersion.document_id == Document.id)\
                .filter(
                    Document.uploaded_by == uploaded_by,
                    func.upper(Document.uoc_code) == func.upper(uoc_code),
                    DocumentVersion.document_id != doc.id
                ).all()
            
            if previous_version_ids:
                ids = [r[0] for r in previous_version_ids]
                session.query(DocumentVersion)\
                    .filter(DocumentVersion.id.in_(ids))\
                    .update({DocumentVersion.is_latest: False}, synchronize_session=False)

        session.commit()
        session.refresh(doc)
        
        d = _to_dict(doc)
        # Convert UUIDs/dates
        d['id'] = str(d['id'])
        if d.get('uploaded_by'): d['uploaded_by'] = str(d['uploaded_by'])
        if d.get('branding_profile_id'): d['branding_profile_id'] = str(d['branding_profile_id'])
        if d.get('uploaded_at'): d['uploaded_at'] = d['uploaded_at'].isoformat()
        
        return d
    except Exception as e:
        session.rollback()
        logger.error("Error creating document: %s", e)
        return None
    finally:
        session.close()


def create_processing_run(document_id: str, pipeline_version: Optional[str] = None, executed_by: Optional[str] = None) -> Optional[Dict[str, Any]]:
    if not document_id:
        raise ValueError("document_id is required to create a processing run")
    
    session = SessionLocal()
    try:
        if isinstance(document_id, str):
            document_id = uuid.UUID(document_id)
        if isinstance(executed_by, str):
            executed_by = uuid.UUID(executed_by)
            
        run = ProcessingRun(
            document_id=document_id,
            pipeline_version=pipeline_version,
            status='queued',
            executed_by=executed_by
        )
        session.add(run)
        session.commit()
        session.refresh(run)
        
        d = _to_dict(run)
        d['id'] = str(d['id'])
        d['document_id'] = str(d['document_id'])
        if d.get('executed_by'): d['executed_by'] = str(d['executed_by'])
        if d.get('executed_at'): d['executed_at'] = d['executed_at'].isoformat()
        if d.get('completed_at'): d['completed_at'] = d['completed_at'].isoformat()
        
        return d
    except Exception as e:
        session.rollback()
        logger.error("Error creating processing run: %s", e)
        return None
    finally:
        session.close()


def create_agent_execution(processing_run_id: str, agent_key: str, execution_order: int = 0, status: str = 'completed') -> Optional[Dict[str, Any]]:
    session = SessionLocal()
    try:
        if isinstance(processing_run_id, str):
            processing_run_id = uuid.UUID(processing_run_id)

        existing = session.query(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == agent_key
        ).first()

        if existing:
            existing.execution_order = execution_order
            existing.status = status
            existing.completed_at = datetime.utcnow()
            ae = existing
        else:
            ae = AgentExecution(
                processing_run_id=processing_run_id,
                agent_key=agent_key,
                execution_order=execution_order,
                status=status,
                completed_at=datetime.utcnow()
            )
            session.add(ae)
        
        session.commit()
        session.refresh(ae)
        
        d = _to_dict(ae)
        d['id'] = str(d['id'])
        d['processing_run_id'] = str(d['processing_run_id'])
        if d.get('created_at'): d['created_at'] = d['created_at'].isoformat()
        if d.get('started_at'): d['started_at'] = d['started_at'].isoformat()
        if d.get('completed_at'): d['completed_at'] = d['completed_at'].isoformat()
        
        return d
    except Exception as e:
        session.rollback()
        logger.error("Error creating agent execution: %s", e)
        return None
    finally:
        session.close()
    
def log_activity(user_id: Optional[str], event_type: str, document_id: Optional[str] = None, 
                 processing_run_id: Optional[str] = None, agent_execution_id: Optional[str] = None,
                 metadata: Optional[Dict[str, Any]] = None) -> None:
    """Log user activity to audit_logs table"""
    session = SessionLocal()
    try:
        if isinstance(user_id, str): user_id = uuid.UUID(user_id)
        if isinstance(document_id, str): document_id = uuid.UUID(document_id)
        if isinstance(processing_run_id, str): processing_run_id = uuid.UUID(processing_run_id)
        if isinstance(agent_execution_id, str): agent_execution_id = uuid.UUID(agent_execution_id)

        log = AuditLog(
            user_id=user_id,
            event_type=event_type,
            document_id=document_id,
            processing_run_id=processing_run_id,
            agent_execution_id=agent_execution_id,
            metadata=metadata or {}
        )
        session.add(log)
        session.commit()
        logger.info(f"Activity logged: {event_type} for user {user_id}")
    except Exception as e:
        session.rollback()
        logger.error(f"Error logging activity: {e}") 
    finally:
        session.close()


def persist_agent_output(agent_name: str, obj: Dict[str, Any], processing_run_id: str, execution_order: int = 0) -> None:
    """Persist agent JSON output into appropriate validation tables."""
    try:
        ae_dict = create_agent_execution(processing_run_id, agent_name, execution_order, status='completed')
        if not ae_dict or not ae_dict.get('id'):
            logger.error("Failed to create agent execution for %s (processing_run=%s). Cannot persist data.", agent_name, processing_run_id)
            raise ValueError(f"agent_execution_id is None for agent {agent_name}. Cannot persist validation data.")
        
        agent_execution_id = uuid.UUID(ae_dict['id'])
        
        session = SessionLocal()
        try:
            if agent_name == 'eapc_agent':
                session.query(ValidationMapping).filter(ValidationMapping.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'fs_agent':
                session.query(FoundationSkillsMapping).filter(FoundationSkillsMapping.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'pe_agent':
                session.query(PerformanceEvidenceValidation).filter(PerformanceEvidenceValidation.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'ke_agent':
                session.query(KnowledgeEvidenceValidation).filter(KnowledgeEvidenceValidation.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'ac_agent':
                session.query(AssessmentConditionsValidation).filter(AssessmentConditionsValidation.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'cv_agent':
                session.query(ComplianceValidation).filter(ComplianceValidation.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'mapping_agent':
                session.query(MappingAgent).filter(MappingAgent.agent_execution_id == agent_execution_id).delete()
            elif agent_name == 'rectification_plan_agent':
                session.query(RectificationPlanAgent).filter(RectificationPlanAgent.agent_execution_id == agent_execution_id).delete()
            
            # Flush delete
            session.flush()

            # eapc -> validation_mapping
            if 'validation_mapping' in obj and isinstance(obj['validation_mapping'], list):
                for item in obj['validation_mapping']:
                    rec = ValidationMapping(
                        agent_execution_id=agent_execution_id,
                        element=item.get('element'),
                        performance_criteria=item.get('performance_criteria') or [],
                        is_user_modified=item.get('is_user_modified', False),
                        modified_by=uuid.UUID(item.get('modified_by')) if item.get('modified_by') else None,
                        modified_at=item.get('modified_at')
                    )
                    session.add(rec)
                            
            # fs -> foundation_skills_mapping
            fs_data = None
            if 'foundation_skills_mapping' in obj:
                fs_data = obj['foundation_skills_mapping']
            elif 'properties' in obj and 'foundation_skills_mapping' in obj['properties']:
                fs_data = obj['properties']['foundation_skills_mapping']

            if fs_data and isinstance(fs_data, list):
                for item in fs_data:
                    rec = FoundationSkillsMapping(
                        agent_execution_id=agent_execution_id,
                        skill_id=item.get('skill_id'),
                        skill_name=item.get('skill_name'),
                        description=item.get('description'),
                        mapping_status=item.get('mapping_status'),
                        gaps=item.get('gaps') or [],
                        assessment_activities=item.get('assessment_activities') or [],
                        validation_notes=item.get('validation_notes') or [],
                        is_user_modified=item.get('is_user_modified', False),
                        modified_by=uuid.UUID(item.get('modified_by')) if item.get('modified_by') else None
                    )
                    session.add(rec)

            # pe -> performance_evidence_validation
            if 'performance_evidence_validation' in obj and isinstance(obj['performance_evidence_validation'], list):
                for item in obj['performance_evidence_validation']:
                    rec = PerformanceEvidenceValidation(
                        agent_execution_id=agent_execution_id,
                        evidence=item.get('evidence'),
                        sub_evidence=item.get('sub_evidence') or [],
                        source_references=item.get('source_references') or [],
                        assessment_instructions=item.get('assessment_instructions') or {},
                        marking_guide=item.get('marking_guide') or {},
                        assessment_instrument=item.get('assessment_instrument') or {},
                        sub_evidence_validations=item.get('sub_evidence_validations') or [],
                        is_user_modified=item.get('is_user_modified', False),
                        modified_by=uuid.UUID(item.get('modified_by')) if item.get('modified_by') else None,
                        modified_at=item.get('modified_at'),
                        created_at=item.get('created_at')
                    )
                    session.add(rec)

            # ke -> knowledge_evidence_validation
            if 'knowledge_evidence_validation' in obj and isinstance(obj['knowledge_evidence_validation'], list):
                for item in obj['knowledge_evidence_validation']:
                    rec = KnowledgeEvidenceValidation(
                        agent_execution_id=agent_execution_id,
                        number=item.get('number'),
                        heading=item.get('heading'),
                        level=item.get('level'),
                        assessment_instructions=item.get('assessment_instructions') or {},
                        marking_guide=item.get('marking_guide') or {},
                        assessment_instrument=item.get('assessment_instrument') or {},
                        children=item.get('children') or [],
                        is_user_modified=item.get('is_user_modified', False),
                        modified_by=uuid.UUID(item.get('modified_by')) if item.get('modified_by') else None,
                        modified_at=item.get('modified_at'),
                        created_at=item.get('created_at')
                    )
                    session.add(rec)

            # ac -> assessment_conditions_validation
            if 'assessment_conditions_validation' in obj and isinstance(obj['assessment_conditions_validation'], list):
                for item in obj['assessment_conditions_validation']:
                    rec = AssessmentConditionsValidation(
                        agent_execution_id=agent_execution_id,
                        number=item.get('number'),
                        heading=item.get('heading'),
                        level=item.get('level'),
                        assessment_instructions=item.get('assessment_instructions') or {},
                        marking_guide=item.get('marking_guide') or {},
                        assessment_instrument=item.get('assessment_instrument') or {},
                        children=item.get('children') or [],
                        is_user_modified=item.get('is_user_modified', False),
                        modified_by=uuid.UUID(item.get('modified_by')) if item.get('modified_by') else None,
                        modified_at=item.get('modified_at'),
                        created_at=item.get('created_at')
                    )
                    session.add(rec)

            # cv -> compliance_validation
            if agent_name == 'cv_agent':
                 rec = ComplianceValidation(
                     agent_execution_id=agent_execution_id,
                     elements_and_performance_criteria=obj.get('elements_and_performance_criteria', {}),
                     foundation_skills=obj.get('foundation_skills', {}),
                     performance_evidence=obj.get('performance_evidence', {}),
                     knowledge_evidence=obj.get('knowledge_evidence', {}),
                     assessment_conditions=obj.get('assessment_conditions', {}),
                     traffic_light_totals=obj.get('traffic_light_totals', {})
                 )
                 session.add(rec)

            # mapping -> mapping_agent
            if agent_name == 'mapping_agent' and 'mapping_table' in obj:
                rec = MappingAgent(
                    agent_execution_id=agent_execution_id,
                    mapping_table=obj['mapping_table']
                )
                session.add(rec)

            # rectification_plan_agent -> rectification_plan_agent table
            if agent_name == 'rectification_plan_agent':
                plan_payload = obj if isinstance(obj, dict) else {}
                rec = RectificationPlanAgent(
                    agent_execution_id=agent_execution_id,
                    plan_data=plan_payload
                )
                session.add(rec)

            session.commit()
            logger.info("Persisted agent output for %s (processing_run=%s, agent_execution_id=%s)", agent_name, processing_run_id, agent_execution_id)
            
        except Exception as e:
            session.rollback()
            logger.error("Error persisting agent output for %s: %s", agent_name, e)
            raise e
        finally:
            session.close()

    except Exception as e:
        logger.error("Error in persist_agent_output wrapper: %s", e)
        raise


def validated_document_names(doc) -> str:
    """All uploaded assessment documents for a run (storage_path joins them with ';')."""
    paths = [p.strip() for p in (getattr(doc, 'storage_path', None) or '').split(';') if p.strip()]
    names = [os.path.basename(p.replace('\\', '/')) for p in paths]
    return '; '.join(dict.fromkeys(n for n in names if n)) or (getattr(doc, 'document_name', None) or '')


def _order_like_unit(items: List[Dict[str, Any]], unit_items: Any) -> List[Dict[str, Any]]:
    """Sort agent rows into the order of the matching unit-of-competency entries."""
    unit_texts = []
    for entry in unit_items or []:
        text = entry.get('evidence') if isinstance(entry, dict) else entry
        unit_texts.append(str(text or '').strip().lower())
    if not unit_texts or len(items) < 2:
        return items

    from difflib import SequenceMatcher

    def unit_position(item: Dict[str, Any]) -> int:
        text = str(item.get('evidence') or '').strip().lower()
        ratios = [SequenceMatcher(None, text, u).ratio() for u in unit_texts]
        best = max(range(len(ratios)), key=ratios.__getitem__)
        return best if ratios[best] >= 0.5 else len(unit_texts)

    return sorted(items, key=unit_position)


def get_combined_agent_outputs(processing_run_id: str) -> Dict[str, Any]:
    """Retrieve combined outputs from all previous agents for cv_agent and mapping_agent."""
    session = SessionLocal()
    try:
        combined_data = {}
        if isinstance(processing_run_id, str):
            processing_run_id = uuid.UUID(processing_run_id)

        # Get UoC extraction and document_name from Document
        pr = session.query(ProcessingRun).filter(ProcessingRun.id == processing_run_id).first()
        if pr and pr.document_id:
            doc = session.query(Document).filter(Document.id == pr.document_id).first()
            if doc:
                combined_data['document_name'] = doc.document_name
                combined_data['documents_validated'] = validated_document_names(doc)
                if doc.uoc_extraction:
                    combined_data['uoc_extraction'] = doc.uoc_extraction

        # Get validation_mapping from eapc_agent
        vm_results = session.query(ValidationMapping).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'eapc_agent'
        ).order_by(cast(func.coalesce(func.substring(ValidationMapping.element, r'^\d+'), '0'), Integer), ValidationMapping.element, ValidationMapping.id).all()
        
        combined_data['validation_mapping'] = [
            {
                'id': str(r.id),
                'element': r.element,
                'performance_criteria': r.performance_criteria or []
            } for r in vm_results
        ]
        
        # Get foundation_skills_mapping from fs_agent
        fs_results = session.query(FoundationSkillsMapping).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'fs_agent'
        ).order_by(FoundationSkillsMapping.created_at, func.length(FoundationSkillsMapping.skill_id), FoundationSkillsMapping.skill_id, FoundationSkillsMapping.id).all()
        
        combined_data['foundation_skills_mapping'] = [
            {
                'id': str(r.id),
                'skill_id': r.skill_id,
                'skill_name': r.skill_name,
                'description': r.description,
                'mapping_status': r.mapping_status,
                'gaps': r.gaps or [],
                'assessment_activities': r.assessment_activities or [],
                'validation_notes': r.validation_notes or []
            } for r in fs_results
        ]
        
        # Get performance_evidence_validation from pe_agent
        pe_results = session.query(PerformanceEvidenceValidation).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'pe_agent'
        ).order_by(PerformanceEvidenceValidation.created_at, PerformanceEvidenceValidation.id).all()
        
        combined_data['performance_evidence_validation'] = [
            {
                'id': str(r.id),
                'evidence': r.evidence,
                'sub_evidence': r.sub_evidence or [],
                'source_references': r.source_references or [],
                'assessment_instructions': r.assessment_instructions or {},
                'marking_guide': r.marking_guide or {},
                'assessment_instrument': r.assessment_instrument or {},
                'sub_evidence_validations': r.sub_evidence_validations or []
            } for r in pe_results
        ]
        # Rows from one run share created_at, so the query order is effectively by
        # random id; restore the unit of competency order.
        combined_data['performance_evidence_validation'] = _order_like_unit(
            combined_data['performance_evidence_validation'],
            (combined_data.get('uoc_extraction') or {}).get('performance_evidence'),
        )
        
        # Get knowledge_evidence_validation from ke_agent
        ke_results = session.query(KnowledgeEvidenceValidation).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'ke_agent'
        ).order_by(KnowledgeEvidenceValidation.created_at, func.length(KnowledgeEvidenceValidation.number), KnowledgeEvidenceValidation.number, KnowledgeEvidenceValidation.id).all()
        
        combined_data['knowledge_evidence_validation'] = [
            {
                'id': str(r.id),
                'number': r.number,
                'heading': r.heading,
                'level': r.level,
                'assessment_instructions': r.assessment_instructions or {},
                'marking_guide': r.marking_guide or {},
                'assessment_instrument': r.assessment_instrument or {},
                'children': r.children or []
            } for r in ke_results
        ]
        
        # Get assessment_conditions_validation from ac_agent
        ac_results = session.query(AssessmentConditionsValidation).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'ac_agent'
        ).order_by(AssessmentConditionsValidation.created_at, func.length(AssessmentConditionsValidation.number), AssessmentConditionsValidation.number, AssessmentConditionsValidation.id).all()
        
        combined_data['assessment_conditions_validation'] = [
            {
                'id': str(r.id),
                'number': r.number,
                'heading': r.heading,
                'level': r.level,
                'assessment_instructions': r.assessment_instructions or {},
                'marking_guide': r.marking_guide or {},
                'assessment_instrument': r.assessment_instrument or {},
                'children': r.children or []
            } for r in ac_results
        ]

        # Get compliance_validation from cv_agent
        cv_result = session.query(ComplianceValidation).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'cv_agent'
        ).first()
        
        if cv_result:
            combined_data['compliance_validator_detailed'] = {
                'elements_and_performance_criteria': cv_result.elements_and_performance_criteria,
                'foundation_skills': cv_result.foundation_skills,
                'performance_evidence': cv_result.performance_evidence,
                'knowledge_evidence': cv_result.knowledge_evidence,
                'assessment_conditions': cv_result.assessment_conditions,
                'traffic_light_totals': cv_result.traffic_light_totals
            }

        # Get mapping_table from mapping_agent
        ma_result = session.query(MappingAgent).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'mapping_agent'
        ).first()
        
        combined_data["mapping_table_detailed"] = []
        if ma_result:
            combined_data['mapping_table_detailed'] = ma_result.mapping_table
                
        # Reconcile commentary consistency, gaps, and clean text artifacts
        from utils.commentary_validator import validate_and_reconcile_commentary
        combined_data = validate_and_reconcile_commentary(combined_data)

        # Summary ratings and totals are derived from the detail rows, so the
        # two can never disagree (also corrects reports generated earlier).
        try:
            from utils.report_verdicts import reconcile_summary
            reconcile_summary(combined_data.get('compliance_validator_detailed'), combined_data)
        except Exception as e:
            logger.warning("Could not reconcile summary with item verdicts: %s", e)

        logger.info("Retrieved combined agent outputs for processing_run_id: %s", processing_run_id)
        return combined_data
        
    except Exception as e:
        logger.error("Error retrieving combined agent outputs for processing_run_id %s: %s", processing_run_id, e)
        raise
    finally:
        session.close()


def get_rectification_plan(processing_run_id: str) -> Optional[Dict[str, Any]]:
    """Return the persisted Rectification Plan for a processing run, or None if not yet generated.

    Used as an idempotency check in the /rectification-plan route so that
    credits are only consumed once per document.
    """
    session = SessionLocal()
    try:
        if isinstance(processing_run_id, str):
            processing_run_id = uuid.UUID(processing_run_id)

        rp_result = session.query(RectificationPlanAgent).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'rectification_plan_agent'
        ).order_by(RectificationPlanAgent.created_at.desc()).first()

        if rp_result:
            logger.info("Found existing rectification plan for processing_run_id: %s", processing_run_id)
            return rp_result.plan_data
        return None

    except Exception as e:
        logger.error("Error retrieving rectification plan for processing_run_id %s: %s", processing_run_id, e)
        return None
    finally:
        session.close()


def persist_auto_rectification_output(processing_run_id: str, payload: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Store the generated rectified Word document against its processing run.

    Keyed via agent_execution_id in the same way as `rectification_plan_agent`,
    so re-downloading serves the cached document instead of re-running the model.
    Re-generating replaces the previous row.
    """
    try:
        ae_dict = create_agent_execution(processing_run_id, 'auto_rectification_agent', 0, status='completed')
        if not ae_dict or not ae_dict.get('id'):
            logger.error("Failed to create agent execution for auto_rectification_agent (processing_run=%s)", processing_run_id)
            return None

        agent_execution_id = uuid.UUID(ae_dict['id'])
        session = SessionLocal()
        try:
            session.query(AutoRectificationOutput).filter(
                AutoRectificationOutput.agent_execution_id == agent_execution_id
            ).delete()
            session.flush()

            record = AutoRectificationOutput(
                agent_execution_id=agent_execution_id,
                mode=payload.get('mode') or 'patch',
                patches_json=payload.get('patches_json') or {},
                docx_s3_key=payload.get('docx_s3_key'),
                docx_local_path=payload.get('docx_local_path'),
                docx_filename=payload.get('docx_filename'),
                source_docx_ref=payload.get('source_docx_ref'),
                applied_count=payload.get('applied_count') or 0,
                skipped_count=payload.get('skipped_count') or 0,
                generation_report=payload.get('generation_report') or {},
            )
            session.add(record)
            session.commit()
            logger.info(
                "Persisted auto rectification output for processing_run=%s (%s applied, %s skipped)",
                processing_run_id, record.applied_count, record.skipped_count,
            )
            return _to_dict(record)
        except Exception as e:
            session.rollback()
            logger.error("Error persisting auto rectification output: %s", e)
            return None
        finally:
            session.close()
    except Exception as e:
        logger.error("Error in persist_auto_rectification_output wrapper: %s", e)
        return None


def get_auto_rectification_output(processing_run_id: str) -> Optional[Dict[str, Any]]:
    """Return the persisted rectified document record for a processing run, or None."""
    session = SessionLocal()
    try:
        if isinstance(processing_run_id, str):
            processing_run_id = uuid.UUID(processing_run_id)

        record = session.query(AutoRectificationOutput).join(AgentExecution).filter(
            AgentExecution.processing_run_id == processing_run_id,
            AgentExecution.agent_key == 'auto_rectification_agent'
        ).order_by(AutoRectificationOutput.created_at.desc()).first()

        return _to_dict(record) if record else None
    except Exception as e:
        logger.error("Error retrieving auto rectification output for processing_run_id %s: %s", processing_run_id, e)
        return None
    finally:
        session.close()


def set_document_source_ref(document_id: str, source_ref: str) -> bool:
    """Record where the archived copy of the uploaded assessor guide lives."""
    session = SessionLocal()
    try:
        doc = session.query(Document).filter(Document.id == uuid.UUID(str(document_id))).first()
        if not doc:
            return False
        doc.source_docx_ref = source_ref
        session.commit()
        return True
    except Exception as e:
        session.rollback()
        logger.error("Error setting source_docx_ref for document %s: %s", document_id, e)
        return False
    finally:
        session.close()


def deduct_one_credit_simple(user_id: str, reason: str = 'RECTIFICATION_PLAN') -> bool:
    """Deduct exactly 1 credit from a user's wallet for on-demand features.

    This is a lightweight alternative to the check_and_lock_credit /
    finalize_credit_transaction flow, which is designed for long-running
    background pipeline jobs. Use this for synchronous, on-demand features
    (e.g. Rectification Plan generation) that do not need a ValidationJob record.

    Returns True on success, False on failure (insufficient credits or DB error).
    """
    session = SessionLocal()
    try:
        if isinstance(user_id, str):
            user_id = uuid.UUID(user_id)

        wallet = session.query(CreditWallet).filter(
            CreditWallet.client_id == user_id
        ).with_for_update().first()

        if not wallet or wallet.available_credits < 1:
            logger.warning("deduct_one_credit_simple: insufficient credits for user %s", user_id)
            return False

        wallet.used_credits += 1
        wallet.available_credits -= 1
        from datetime import datetime as _dt
        wallet.updated_at = _dt.utcnow()

        session.add(CreditLedger(
            client_id=user_id,
            entry_type='DEBIT',
            credit_type='one_off',
            amount=1,
            reason=reason,
            balance_after=wallet.available_credits,
        ))

        session.commit()
        logger.info("deduct_one_credit_simple: 1 credit deducted for user %s (reason=%s)", user_id, reason)
        return True

    except Exception as e:
        session.rollback()
        logger.error("Error in deduct_one_credit_simple for user %s: %s", user_id, e)
        return False
    finally:
        session.close()
