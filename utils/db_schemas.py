"""Auto-generated DB schemas (introspected from live DB).
Do not edit manually - regenerate with `scripts/generate_db_schemas.py`
"""

from typing import Optional, TypedDict
from pydantic import BaseModel
from datetime import datetime
from decimal import Decimal
import uuid

class AgentExecutionsRow(TypedDict, total=False):
    """TypedDict for agent_executions table"""
    id: uuid.UUID
    processing_run_id: uuid.UUID
    agent_key: str
    execution_order: int
    status: Optional[str]
    raw_response: dict
    user_overrides: Optional[dict]
    error_message: Optional[str]
    retry_count: Optional[int]
    model_used: Optional[str]
    prompt_version: Optional[str]
    started_at: Optional[datetime]
    completed_at: Optional[datetime]
    created_at: Optional[datetime]

class AgentExecutionsModel(BaseModel):
    """Pydantic model for `agent_executions` table."""
    id: uuid.UUID = ...
    processing_run_id: uuid.UUID = ...
    agent_key: str = ...
    execution_order: int = ...
    status: Optional[str] = None
    raw_response: dict = ...
    user_overrides: Optional[dict] = None
    error_message: Optional[str] = None
    retry_count: Optional[int] = None
    model_used: Optional[str] = None
    prompt_version: Optional[str] = None
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

class AssessmentConditionsValidationRow(TypedDict, total=False):
    """TypedDict for assessment_conditions_validation table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    number: int
    heading: str
    level: int
    assessment_instructions: dict
    marking_guide: dict
    assessment_instrument: dict
    is_user_modified: Optional[bool]
    modified_by: Optional[uuid.UUID]
    modified_at: Optional[datetime]
    created_at: Optional[datetime]
    children: Optional[dict]
    updated_at: Optional[datetime]

class AssessmentConditionsValidationModel(BaseModel):
    """Pydantic model for `assessment_conditions_validation` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    number: int = ...
    heading: str = ...
    level: int = ...
    assessment_instructions: dict = ...
    marking_guide: dict = ...
    assessment_instrument: dict = ...
    is_user_modified: Optional[bool] = None
    modified_by: Optional[uuid.UUID] = None
    modified_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    children: Optional[dict] = None
    updated_at: Optional[datetime] = None

class AuditLogsRow(TypedDict, total=False):
    """TypedDict for audit_logs table"""
    id: uuid.UUID
    document_id: Optional[uuid.UUID]
    processing_run_id: Optional[uuid.UUID]
    agent_execution_id: Optional[uuid.UUID]
    user_id: Optional[uuid.UUID]
    event_type: str
    event_metadata: Optional[dict]
    created_at: Optional[datetime]

class AuditLogsModel(BaseModel):
    """Pydantic model for `audit_logs` table."""
    id: uuid.UUID = ...
    document_id: Optional[uuid.UUID] = None
    processing_run_id: Optional[uuid.UUID] = None
    agent_execution_id: Optional[uuid.UUID] = None
    user_id: Optional[uuid.UUID] = None
    event_type: str = ...
    event_metadata: Optional[dict] = None
    created_at: Optional[datetime] = None

class BrandingProfilesRow(TypedDict, total=False):
    """TypedDict for branding_profiles table"""
    id: uuid.UUID
    name: str
    logo_path: Optional[str]
    theme: dict
    is_default: Optional[bool]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class BrandingProfilesModel(BaseModel):
    """Pydantic model for `branding_profiles` table."""
    id: uuid.UUID = ...
    name: str = ...
    logo_path: Optional[str] = None
    theme: dict = ...
    is_default: Optional[bool] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class ComplianceValidationRow(TypedDict, total=False):
    """TypedDict for compliance_validation table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    elements_and_performance_criteria: dict
    foundation_skills: dict
    performance_evidence: dict
    knowledge_evidence: dict
    assessment_conditions: dict
    traffic_light_totals: dict
    created_at: Optional[datetime]

class ComplianceValidationModel(BaseModel):
    """Pydantic model for `compliance_validation` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    elements_and_performance_criteria: dict = ...
    foundation_skills: dict = ...
    performance_evidence: dict = ...
    knowledge_evidence: dict = ...
    assessment_conditions: dict = ...
    traffic_light_totals: dict = ...
    created_at: Optional[datetime] = None

class CreditLedgerRow(TypedDict, total=False):
    """TypedDict for credit_ledger table"""
    id: uuid.UUID
    client_id: uuid.UUID
    reference_id: Optional[uuid.UUID]
    entry_type: str
    amount: int
    reason: str
    balance_after: int
    created_at: Optional[datetime]

class CreditLedgerModel(BaseModel):
    """Pydantic model for `credit_ledger` table."""
    id: uuid.UUID = ...
    client_id: uuid.UUID = ...
    reference_id: Optional[uuid.UUID] = None
    entry_type: str = ...
    amount: int = ...
    reason: str = ...
    balance_after: int = ...
    created_at: Optional[datetime] = None

class CreditPackagesRow(TypedDict, total=False):
    """TypedDict for credit_packages table"""
    id: uuid.UUID
    name: str
    credits: int
    price: Optional[Decimal]
    is_active: Optional[bool]
    created_at: Optional[datetime]

class CreditPackagesModel(BaseModel):
    """Pydantic model for `credit_packages` table."""
    id: uuid.UUID = ...
    name: str = ...
    credits: int = ...
    price: Optional[Decimal] = None
    is_active: Optional[bool] = None
    created_at: Optional[datetime] = None

class CreditWalletRow(TypedDict, total=False):
    """TypedDict for credit_wallet table"""
    id: uuid.UUID
    client_id: uuid.UUID
    total_credits: int
    used_credits: int
    available_credits: int
    expires_at: Optional[datetime]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class CreditWalletModel(BaseModel):
    """Pydantic model for `credit_wallet` table."""
    id: uuid.UUID = ...
    client_id: uuid.UUID = ...
    total_credits: int = ...
    used_credits: int = ...
    available_credits: int = ...
    expires_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class DocumentVersionsRow(TypedDict, total=False):
    """TypedDict for document_versions table"""
    id: uuid.UUID
    document_id: uuid.UUID
    report_version: Optional[int]
    is_latest: Optional[bool]
    created_at: Optional[datetime]

class DocumentVersionsModel(BaseModel):
    """Pydantic model for `document_versions` table."""
    id: uuid.UUID = ...
    document_id: uuid.UUID = ...
    report_version: Optional[int] = None
    is_latest: Optional[bool] = None
    created_at: Optional[datetime] = None

class DocumentsRow(TypedDict, total=False):
    """TypedDict for documents table"""
    id: uuid.UUID
    document_name: str
    uoc_code: Optional[str]
    unit_title: Optional[str]
    document_type: Optional[str]
    document_size_mb: Optional[Decimal]
    language: Optional[str]
    storage_path: str
    file_hash: Optional[str]
    status: Optional[str]
    uploaded_by: Optional[uuid.UUID]
    branding_profile_id: Optional[uuid.UUID]
    branding_overrides: Optional[dict]
    uploaded_at: Optional[datetime]

class DocumentsModel(BaseModel):
    """Pydantic model for `documents` table."""
    id: uuid.UUID = ...
    document_name: str = ...
    uoc_code: Optional[str] = None
    unit_title: Optional[str] = None
    document_type: Optional[str] = None
    document_size_mb: Optional[Decimal] = None
    language: Optional[str] = None
    storage_path: str = ...
    file_hash: Optional[str] = None
    status: Optional[str] = None
    uploaded_by: Optional[uuid.UUID] = None
    branding_profile_id: Optional[uuid.UUID] = None
    branding_overrides: Optional[dict] = None
    uploaded_at: Optional[datetime] = None

class ExportsRow(TypedDict, total=False):
    """TypedDict for exports table"""
    id: uuid.UUID
    document_id: Optional[uuid.UUID]
    available_formats: Optional[dict]
    branding_snapshot: Optional[dict]
    export_path: Optional[str]
    export_count: Optional[int]
    last_exported_at: Optional[datetime]
    created_at: Optional[datetime]

class ExportsModel(BaseModel):
    """Pydantic model for `exports` table."""
    id: uuid.UUID = ...
    document_id: Optional[uuid.UUID] = None
    available_formats: Optional[dict] = None
    branding_snapshot: Optional[dict] = None
    export_path: Optional[str] = None
    export_count: Optional[int] = None
    last_exported_at: Optional[datetime] = None
    created_at: Optional[datetime] = None

class FoundationSkillsMappingRow(TypedDict, total=False):
    """TypedDict for foundation_skills_mapping table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    skill_id: Optional[str]
    skill_name: Optional[str]
    description: Optional[str]
    mapping_status: str
    gaps: Optional[dict]
    assessment_activities: Optional[dict]
    validation_notes: Optional[dict]
    is_user_modified: Optional[bool]
    modified_by: Optional[uuid.UUID]
    modified_at: Optional[datetime]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class FoundationSkillsMappingModel(BaseModel):
    """Pydantic model for `foundation_skills_mapping` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    skill_id: Optional[str] = None
    skill_name: Optional[str] = None
    description: Optional[str] = None
    mapping_status: str = ...
    gaps: Optional[dict] = None
    assessment_activities: Optional[dict] = None
    validation_notes: Optional[dict] = None
    is_user_modified: Optional[bool] = None
    modified_by: Optional[uuid.UUID] = None
    modified_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class KnowledgeEvidenceValidationRow(TypedDict, total=False):
    """TypedDict for knowledge_evidence_validation table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    number: str
    heading: str
    level: int
    assessment_instructions: dict
    marking_guide: dict
    assessment_instrument: dict
    is_user_modified: Optional[bool]
    modified_by: Optional[uuid.UUID]
    modified_at: Optional[datetime]
    created_at: Optional[datetime]
    children: Optional[dict]
    updated_at: Optional[datetime]

class KnowledgeEvidenceValidationModel(BaseModel):
    """Pydantic model for `knowledge_evidence_validation` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    number: str = ...
    heading: str = ...
    level: int = ...
    assessment_instructions: dict = ...
    marking_guide: dict = ...
    assessment_instrument: dict = ...
    is_user_modified: Optional[bool] = None
    modified_by: Optional[uuid.UUID] = None
    modified_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    children: Optional[dict] = None
    updated_at: Optional[datetime] = None

class MappingAgentRow(TypedDict, total=False):
    """TypedDict for mapping_agent table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    mapping_table: dict
    created_at: Optional[datetime]

class MappingAgentModel(BaseModel):
    """Pydantic model for `mapping_agent` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    mapping_table: dict = ...
    created_at: Optional[datetime] = None

class PerformanceEvidenceValidationRow(TypedDict, total=False):
    """TypedDict for performance_evidence_validation table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    evidence: str
    sub_evidence: Optional[dict]
    source_references: Optional[dict]
    assessment_instructions: dict
    marking_guide: dict
    assessment_instrument: dict
    sub_evidence_validations: Optional[dict]
    is_user_modified: Optional[bool]
    modified_by: Optional[uuid.UUID]
    modified_at: Optional[datetime]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class PerformanceEvidenceValidationModel(BaseModel):
    """Pydantic model for `performance_evidence_validation` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    evidence: str = ...
    sub_evidence: Optional[dict] = None
    source_references: Optional[dict] = None
    assessment_instructions: dict = ...
    marking_guide: dict = ...
    assessment_instrument: dict = ...
    sub_evidence_validations: Optional[dict] = None
    is_user_modified: Optional[bool] = None
    modified_by: Optional[uuid.UUID] = None
    modified_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class ProcessingRunsRow(TypedDict, total=False):
    """TypedDict for processing_runs table"""
    id: uuid.UUID
    document_id: uuid.UUID
    pipeline_version: Optional[str]
    status: Optional[str]
    error_message: Optional[str]
    executed_by: Optional[uuid.UUID]
    executed_at: Optional[datetime]
    completed_at: Optional[datetime]

class ProcessingRunsModel(BaseModel):
    """Pydantic model for `processing_runs` table."""
    id: uuid.UUID = ...
    document_id: uuid.UUID = ...
    pipeline_version: Optional[str] = None
    status: Optional[str] = None
    error_message: Optional[str] = None
    executed_by: Optional[uuid.UUID] = None
    executed_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

class RolesRow(TypedDict, total=False):
    """TypedDict for roles table"""
    id: uuid.UUID
    name: str
    description: Optional[str]
    created_at: Optional[datetime]

class RolesModel(BaseModel):
    """Pydantic model for `roles` table."""
    id: uuid.UUID = ...
    name: str = ...
    description: Optional[str] = None
    created_at: Optional[datetime] = None

class SchemaMigrationsRow(TypedDict, total=False):
    """TypedDict for schema_migrations table"""
    id: int
    migration_name: str
    executed_at: Optional[datetime]

class SchemaMigrationsModel(BaseModel):
    """Pydantic model for `schema_migrations` table."""
    id: int = ...
    migration_name: str = ...
    executed_at: Optional[datetime] = None

class UserTokensRow(TypedDict, total=False):
    """TypedDict for user_tokens table"""
    id: uuid.UUID
    user_id: uuid.UUID
    access_token: str
    refresh_token: str
    token_type: Optional[str]
    expires_at: datetime
    refresh_expires_at: datetime
    last_activity_at: Optional[datetime]
    is_revoked: Optional[bool]
    ip_address: Optional[str]
    user_agent: Optional[str]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class UserTokensModel(BaseModel):
    """Pydantic model for `user_tokens` table."""
    id: uuid.UUID = ...
    user_id: uuid.UUID = ...
    access_token: str = ...
    refresh_token: str = ...
    token_type: Optional[str] = None
    expires_at: datetime = ...
    refresh_expires_at: datetime = ...
    last_activity_at: Optional[datetime] = None
    is_revoked: Optional[bool] = None
    ip_address: Optional[str] = None
    user_agent: Optional[str] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class UsersRow(TypedDict, total=False):
    """TypedDict for users table"""
    id: uuid.UUID
    email: str
    password: str
    first_name: Optional[str]
    last_name: Optional[str]
    status: Optional[str]
    phone: Optional[str]
    role_id: Optional[uuid.UUID]
    organization_id: Optional[uuid.UUID]
    created_at: Optional[datetime]
    updated_at: Optional[datetime]

class UsersModel(BaseModel):
    """Pydantic model for `users` table."""
    id: uuid.UUID = ...
    email: str = ...
    password: str = ...
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    status: Optional[str] = None
    phone: Optional[str] = None
    role_id: Optional[uuid.UUID] = None
    organization_id: Optional[uuid.UUID] = None
    created_at: Optional[datetime] = None
    updated_at: Optional[datetime] = None

class ValidationJobsRow(TypedDict, total=False):
    """TypedDict for validation_jobs table"""
    id: uuid.UUID
    client_id: uuid.UUID
    document_id: uuid.UUID
    status: Optional[str]
    created_at: Optional[datetime]
    completed_at: Optional[datetime]

class ValidationJobsModel(BaseModel):
    """Pydantic model for `validation_jobs` table."""
    id: uuid.UUID = ...
    client_id: uuid.UUID = ...
    document_id: uuid.UUID = ...
    status: Optional[str] = None
    created_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None

class ValidationMappingRow(TypedDict, total=False):
    """TypedDict for validation_mapping table"""
    id: uuid.UUID
    agent_execution_id: uuid.UUID
    element: str
    performance_criteria: dict
    is_user_modified: Optional[bool]
    modified_by: Optional[uuid.UUID]
    modified_at: Optional[datetime]
    created_at: Optional[datetime]
    performance_criteria_code: Optional[str]
    mapping_status: Optional[str]
    assessment_instructions: Optional[dict]
    marking_guide: Optional[dict]
    assessment_instrument: Optional[dict]
    updated_at: Optional[datetime]

class ValidationMappingModel(BaseModel):
    """Pydantic model for `validation_mapping` table."""
    id: uuid.UUID = ...
    agent_execution_id: uuid.UUID = ...
    element: str = ...
    performance_criteria: dict = ...
    is_user_modified: Optional[bool] = None
    modified_by: Optional[uuid.UUID] = None
    modified_at: Optional[datetime] = None
    created_at: Optional[datetime] = None
    performance_criteria_code: Optional[str] = None
    mapping_status: Optional[str] = None
    assessment_instructions: Optional[dict] = None
    marking_guide: Optional[dict] = None
    assessment_instrument: Optional[dict] = None
    updated_at: Optional[datetime] = None
