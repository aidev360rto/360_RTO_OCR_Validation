import uuid
from sqlalchemy import Column, String, DateTime, ForeignKey, Text, Boolean, Integer, Numeric, JSON
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.sql import func
from sqlalchemy.orm import relationship
from database.engine import Base

# ==========================================
# Core User & Role Models
# ==========================================

class Role(Base):
    __tablename__ = "roles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, unique=True, nullable=False)
    slug = Column(String, unique=True, nullable=False)
    description = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    users = relationship("User", back_populates="role")
    
    
    
class Organization(Base):
    __tablename__ = "organizations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, unique=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    users = relationship("User", back_populates="organization")

class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, unique=True, nullable=False)
    password = Column(String, nullable=False)
    first_name = Column(String, nullable=True)
    last_name = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    status = Column(String, default="active")
    role_id = Column(UUID(as_uuid=True), ForeignKey("roles.id"), nullable=True)
    organization_id = Column(UUID(as_uuid=True), ForeignKey("organizations.id"), nullable=True)
    stripe_customer_id = Column(String, nullable=True)  # Stripe Customer ID for recurring payments
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    role = relationship("Role", back_populates="users")
    organization = relationship("Organization", back_populates="users")
    documents = relationship("Document", back_populates="uploader")
    tokens = relationship("UserToken", back_populates="user")
    credit_wallet = relationship("CreditWallet", uselist=False, back_populates="user")
    credit_ledger_entries = relationship("CreditLedger", back_populates="user")
    validation_jobs = relationship("ValidationJob", back_populates="client")
    system_audit_logs = relationship("SystemAuditLog", back_populates="user")

    def to_dict(self):
        """Convert model instance to dictionary, excluding sensitive data like password"""
        return {
            "id": str(self.id),
            "email": self.email,
            # "password": self.password, # Do not return password by default
            "first_name": self.first_name,
            "last_name": self.last_name,
            "phone": self.phone,
            "status": self.status,
            "role_id": str(self.role_id) if self.role_id else None,
            "organization_id": str(self.organization_id) if self.organization_id else None,
            "created_at": self.created_at,
            "updated_at": self.updated_at
        }

class UserToken(Base):
    __tablename__ = "user_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    access_token = Column(String, nullable=False)
    refresh_token = Column(String, nullable=False)
    token_type = Column(String, nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)
    refresh_expires_at = Column(DateTime(timezone=True), nullable=False)
    last_activity_at = Column(DateTime(timezone=True), nullable=True)
    is_revoked = Column(Boolean, default=False)
    ip_address = Column(String, nullable=True)
    user_agent = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="tokens")


# ==========================================
# Branding
# ==========================================

class BrandingProfile(Base):
    __tablename__ = "branding_profiles"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    logo_path = Column(String, nullable=True)
    theme = Column(JSONB, default={})
    is_default = Column(Boolean, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    documents = relationship("Document", back_populates="branding_profile")


# ==========================================
# Documents & Processing
# ==========================================

class Document(Base):
    __tablename__ = "documents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_name = Column(String, nullable=False)
    uoc_code = Column(String, nullable=True)
    unit_title = Column(String, nullable=True)
    document_type = Column(String, nullable=True)
    document_size_mb = Column(Numeric, nullable=True)
    language = Column(String, nullable=True)
    storage_path = Column(String, nullable=False)
    file_hash = Column(String, nullable=True)
    status = Column(String, nullable=True)
    uploaded_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    branding_profile_id = Column(UUID(as_uuid=True), ForeignKey("branding_profiles.id"), nullable=True)
    branding_overrides = Column(JSONB, nullable=True)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    uploader = relationship("User", back_populates="documents")
    branding_profile = relationship("BrandingProfile", back_populates="documents")
    processing_runs = relationship("ProcessingRun", back_populates="document")
    validation_jobs = relationship("ValidationJob", back_populates="document")
    exports = relationship("Export", back_populates="document")
    versions = relationship("DocumentVersion", back_populates="document")

class DocumentVersion(Base):
    __tablename__ = "document_versions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    report_version = Column(Integer, nullable=True)
    is_latest = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    document = relationship("Document", back_populates="versions")

class ProcessingRun(Base):
    __tablename__ = "processing_runs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    pipeline_version = Column(String, nullable=True)
    status = Column(String, nullable=True)
    error_message = Column(Text, nullable=True)
    executed_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    executed_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    document = relationship("Document", back_populates="processing_runs")
    agent_executions = relationship("AgentExecution", back_populates="processing_run")

class AgentExecution(Base):
    __tablename__ = "agent_executions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id"), nullable=False)
    agent_key = Column(String, nullable=False)
    execution_order = Column(Integer, nullable=False)
    status = Column(String, nullable=True)
    raw_response = Column(JSONB, nullable=True)
    user_overrides = Column(JSONB, nullable=True)
    error_message = Column(Text, nullable=True)
    retry_count = Column(Integer, default=0)
    model_used = Column(String, nullable=True)
    prompt_version = Column(String, nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    processing_run = relationship("ProcessingRun", back_populates="agent_executions")
    
    # Mapping Relationships (One-to-One or One-to-Many depending on logic, simplified here)
    # Note: These tables link back to agent_execution_id

class Export(Base):
    __tablename__ = "exports"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    available_formats = Column(JSONB, nullable=True)
    branding_snapshot = Column(JSONB, nullable=True)
    export_path = Column(String, nullable=True)
    export_count = Column(Integer, default=0)
    last_exported_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    document = relationship("Document", back_populates="exports")

class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=True)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id"), nullable=True)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    event_type = Column(String, nullable=False)
    event_metadata = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class SystemAuditLog(Base):
    __tablename__ = "system_audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    action_type = Column(String(100), nullable=False)
    module_name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    ip_address = Column(String(45), nullable=True)
    user_agent = Column(String(500), nullable=True)
    log_metadata = Column("metadata", JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    user = relationship("User", back_populates="system_audit_logs")


# ==========================================
# Credit System
# ==========================================

class CreditPackage(Base):
    __tablename__ = "credit_packages"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name = Column(String, nullable=False)
    credits = Column(Integer, nullable=False)
    price = Column(Numeric, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class CreditWallet(Base):
    __tablename__ = "credit_wallet"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), unique=True, nullable=False)
    total_credits = Column(Integer, default=0)
    used_credits = Column(Integer, default=0)
    available_credits = Column(Integer, default=0)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    user = relationship("User", back_populates="credit_wallet")

class CreditLedger(Base):
    __tablename__ = "credit_ledger"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    reference_id = Column(UUID(as_uuid=True), nullable=True) # Could be job_id or package_id
    entry_type = Column(String, nullable=False) # CREDIT or DEBIT
    amount = Column(Integer, nullable=False)
    reason = Column(String, nullable=False)
    balance_after = Column(Integer, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship("User", back_populates="credit_ledger_entries")

class ValidationJob(Base):
    __tablename__ = "validation_jobs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    client_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    status = Column(String, default="PENDING")
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    completed_at = Column(DateTime(timezone=True), nullable=True)

    client = relationship("User", back_populates="validation_jobs")
    document = relationship("Document", back_populates="validation_jobs")


# ==========================================
# Assessment Mapping Tables
# ==========================================

class ValidationMapping(Base):
    __tablename__ = "validation_mapping"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    element = Column(String, nullable=False)
    performance_criteria = Column(JSONB, nullable=False)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class FoundationSkillsMapping(Base):
    __tablename__ = "foundation_skills_mapping"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    skill_id = Column(String, nullable=True)
    skill_name = Column(String, nullable=True)
    description = Column(String, nullable=True)
    mapping_status = Column(String, nullable=False)
    gaps = Column(JSONB, nullable=True)
    assessment_activities = Column(JSONB, nullable=True)
    validation_notes = Column(JSONB, nullable=True)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class AssessmentConditionsValidation(Base):
    __tablename__ = "assessment_conditions_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    number = Column(Integer, nullable=False)
    heading = Column(String, nullable=False)
    level = Column(Integer, nullable=False)
    assessment_instructions = Column(JSONB, nullable=False)
    marking_guide = Column(JSONB, nullable=False)
    assessment_instrument = Column(JSONB, nullable=False)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    children = Column(JSONB, nullable=True)
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class KnowledgeEvidenceValidation(Base):
    __tablename__ = "knowledge_evidence_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    number = Column(String, nullable=False)
    heading = Column(String, nullable=False)
    level = Column(Integer, nullable=False)
    assessment_instructions = Column(JSONB, nullable=False)
    marking_guide = Column(JSONB, nullable=False)
    assessment_instrument = Column(JSONB, nullable=False)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    children = Column(JSONB, nullable=True)
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())

class PerformanceEvidenceValidation(Base):
    __tablename__ = "performance_evidence_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    evidence = Column(String, nullable=False)
    sub_evidence = Column(JSONB, nullable=True)
    source_references = Column(JSONB, nullable=True)
    assessment_instructions = Column(JSONB, nullable=False)
    marking_guide = Column(JSONB, nullable=False)
    assessment_instrument = Column(JSONB, nullable=False)
    sub_evidence_validations = Column(JSONB, nullable=True)
    is_user_modified = Column(Boolean, default=False)
    modified_by = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    modified_at = Column(DateTime(timezone=True), onupdate=func.now())
    
class MappingAgent(Base):
    __tablename__ = "mapping_agent"
    
    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    mapping_table = Column(JSONB, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class SchemaMigration(Base):
    __tablename__ = "schema_migrations"
    
    id = Column(Integer, primary_key=True)
    migration_name = Column(String, nullable=False)
    executed_at = Column(DateTime(timezone=True), server_default=func.now())

class ComplianceValidation(Base):
    __tablename__ = "compliance_validation"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    agent_execution_id = Column(UUID(as_uuid=True), ForeignKey("agent_executions.id"), nullable=False)
    elements_and_performance_criteria = Column(JSONB, nullable=True)
    foundation_skills = Column(JSONB, nullable=True)
    performance_evidence = Column(JSONB, nullable=True)
    knowledge_evidence = Column(JSONB, nullable=True)
    assessment_conditions = Column(JSONB, nullable=True)
    traffic_light_totals = Column(JSONB, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class DemoSession(Base):
    __tablename__ = "demo_sessions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email = Column(String, nullable=True)
    trainer_guide_path = Column(String, nullable=True)
    uoc_path = Column(String, nullable=True)
    uoc_code = Column(String, nullable=True)
    industry_context = Column(String, nullable=True)
    eapc_result_json = Column(JSONB, nullable=True)
    fs_result_json = Column(JSONB, nullable=True)
    pe_result_json = Column(JSONB, nullable=True)
    ke_result_json = Column(JSONB, nullable=True)
    ac_result_json = Column(JSONB, nullable=True)
    cv_result_json = Column(JSONB, nullable=True)
    mapping_result_json = Column(JSONB, nullable=True)
    status = Column(String, default="created")
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class DemoToFullMap(Base):
    __tablename__ = "demo_to_full_map"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    demo_session_id = Column(UUID(as_uuid=True), ForeignKey("demo_sessions.id"), nullable=False)
    document_id = Column(UUID(as_uuid=True), ForeignKey("documents.id"), nullable=False)
    processing_run_id = Column(UUID(as_uuid=True), ForeignKey("processing_runs.id"), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())



# ==========================================
# Stripe Payment Models
# ==========================================

class PaymentEvent(Base):
    """
    Idempotency table for Stripe webhook events.
    Each stripe_event_id stored once; duplicate webhook deliveries are silently skipped.
    """
    __tablename__ = "payment_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    stripe_event_id = Column(String(255), unique=True, nullable=False, index=True)
    stripe_session_id = Column(String(255), unique=True, nullable=False, index=True)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    processed_at = Column(DateTime(timezone=True), server_default=func.now())


class PaymentLog(Base):
    """
    Full payment audit trail — one record per completed payment.
    Stores amount_total in cents for amount-validation audit trail.
    """
    __tablename__ = "payment_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=False)
    stripe_session_id = Column(String(255), nullable=False)
    payment_intent_id = Column(String(255), nullable=True)
    amount_total = Column(Integer, nullable=False)      # Smallest currency unit (cents)
    currency = Column(String(10), nullable=False)
    credits_added = Column(Integer, nullable=False)
    package_id = Column(String(100), nullable=False)
    status = Column(String(50), nullable=False, default="completed")  # completed | failed
    created_at = Column(DateTime(timezone=True), server_default=func.now())
