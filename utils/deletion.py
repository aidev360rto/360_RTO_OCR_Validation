import logging
import uuid
import os
from database.engine import SessionLocal
from database.models import (
    Document, ProcessingRun, AgentExecution, AuditLog,
    ValidationMapping, FoundationSkillsMapping, PerformanceEvidenceValidation,
    KnowledgeEvidenceValidation, AssessmentConditionsValidation, 
    ComplianceValidation, MappingAgent, DocumentVersion, ValidationJob, Export, DemoToFullMap,
    CreditLedger
)

def delete_document_cascade(document_id):
    """
    Safely deletes a document and all associated records (processing runs, agent executions, 
    mapping data, versions, etc.) and cleans up physical files. 
    Re-raises exceptions to allow callers to handle failures.
    """
    session = SessionLocal()
    try:
        if isinstance(document_id, str):
            doc_uuid = uuid.UUID(document_id)
        else:
            doc_uuid = document_id
            
        logging.info(f"Initiating full cascade deletion for document {document_id}")
        
        doc = session.query(Document).filter(Document.id == doc_uuid).first()
        if doc and doc.storage_path:
            # Handle possible multiple paths stored with delimiter
            paths = doc.storage_path.split(";")
            for p in paths:
                try:
                    if os.path.exists(p):
                        os.remove(p)
                        logging.info(f"Deleted physical file: {p}")
                except Exception as e:
                    logging.error(f"Failed to delete file {p}: {e}")

        # 1. Identify all agent executions linked to this document via processing runs
        pr_ids = session.query(ProcessingRun.id).filter(ProcessingRun.document_id == doc_uuid).all()
        pr_id_list = [pr.id for pr in pr_ids]
        
        if pr_id_list:
            ae_ids = session.query(AgentExecution.id).filter(AgentExecution.processing_run_id.in_(pr_id_list)).all()
            ae_id_list = [ae.id for ae in ae_ids]
            
            if ae_id_list:
                # 2. Delete all agent outputs
                session.query(ValidationMapping).filter(ValidationMapping.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                session.query(FoundationSkillsMapping).filter(FoundationSkillsMapping.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                session.query(AssessmentConditionsValidation).filter(AssessmentConditionsValidation.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                session.query(KnowledgeEvidenceValidation).filter(KnowledgeEvidenceValidation.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                session.query(PerformanceEvidenceValidation).filter(PerformanceEvidenceValidation.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                session.query(MappingAgent).filter(MappingAgent.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                session.query(ComplianceValidation).filter(ComplianceValidation.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                
                # 3. Delete AuditLog entries related to agents or runs
                session.query(AuditLog).filter(AuditLog.agent_execution_id.in_(ae_id_list)).delete(synchronize_session=False)
                
                # 4. Delete AgentExecutions
                session.query(AgentExecution).filter(AgentExecution.id.in_(ae_id_list)).delete(synchronize_session=False)

            # 5. Delete AuditLog entries related to runs
            session.query(AuditLog).filter(AuditLog.processing_run_id.in_(pr_id_list)).delete(synchronize_session=False)
            
            # 6. Delete ProcessingRuns
            session.query(ProcessingRun).filter(ProcessingRun.document_id == doc_uuid).delete(synchronize_session=False)

        # 7. Delete other Document-linked data
        session.query(DocumentVersion).filter(DocumentVersion.document_id == doc_uuid).delete(synchronize_session=False)
        
        # First, get all validation jobs for this document to delete related credit_ledger entries
        vj_ids = session.query(ValidationJob.id).filter(ValidationJob.document_id == doc_uuid).all()
        vj_id_list = [vj.id for vj in vj_ids]
        
        if vj_id_list:
            # Delete credit_ledger entries that reference these validation jobs
            session.query(CreditLedger).filter(CreditLedger.validation_job_id.in_(vj_id_list)).delete(synchronize_session=False)
        
        # Now safe to delete validation jobs
        session.query(ValidationJob).filter(ValidationJob.document_id == doc_uuid).delete(synchronize_session=False)
        session.query(Export).filter(Export.document_id == doc_uuid).delete(synchronize_session=False)
        session.query(AuditLog).filter(AuditLog.document_id == doc_uuid).delete(synchronize_session=False)
        session.query(DemoToFullMap).filter(DemoToFullMap.document_id == doc_uuid).delete(synchronize_session=False)

        # 8. Finally delete the Document itself
        session.query(Document).filter(Document.id == doc_uuid).delete(synchronize_session=False)
        
        session.commit()
        logging.info(f"Cascade deletion successful for document {document_id}")
        
    except Exception as e:
        session.rollback()
        logging.error(f"Critical error during cascade deletion for document {document_id}: {e}")
        raise e
    finally:
        session.close()
