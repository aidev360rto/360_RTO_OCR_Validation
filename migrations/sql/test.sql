CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

CREATE TABLE users (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    fname VARCHAR(50),
    lname VARCHAR(50),
    email VARCHAR(255) UNIQUE NOT NULL,
    role VARCHAR(50) DEFAULT 'user',
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);



CREATE TABLE branding_profiles (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    name VARCHAR(100) NOT NULL,
    logo_path TEXT,
    theme JSONB NOT NULL,
    is_default BOOLEAN DEFAULT FALSE,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE documents (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_name VARCHAR(255) NOT NULL,
    document_type VARCHAR(50),
    document_size_mb NUMERIC(10,2),
    language VARCHAR(10) DEFAULT 'en',
    storage_path TEXT NOT NULL,
    file_hash VARCHAR(64),
    status VARCHAR(30) DEFAULT 'uploaded',
    uploaded_by UUID REFERENCES users(id),
    branding_profile_id UUID REFERENCES branding_profiles(id),
    branding_overrides JSONB DEFAULT '{}'::jsonb,
    uploaded_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);



CREATE TABLE processing_runs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    pipeline_version VARCHAR(20),
    status VARCHAR(30) DEFAULT 'queued',
    error_message TEXT,
    executed_by UUID REFERENCES users(id),
    executed_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    completed_at TIMESTAMPTZ
);

CREATE TABLE agent_executions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    processing_run_id UUID NOT NULL REFERENCES processing_runs(id) ON DELETE CASCADE,
    agent_key VARCHAR(50) NOT NULL,
    execution_order INTEGER NOT NULL,
    status VARCHAR(30) DEFAULT 'queued',
    raw_response JSONB NOT NULL,
    user_overrides JSONB DEFAULT '{}'::jsonb,
    error_message TEXT,
    retry_count INTEGER DEFAULT 0,
    model_used VARCHAR(100),
    prompt_version VARCHAR(50),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (processing_run_id, agent_key)
);


CREATE TABLE foundation_skills_mapping (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    skill_id VARCHAR(50),
    skill_name VARCHAR(255),
    description TEXT,
    mapping_status VARCHAR(30) NOT NULL,
    gaps JSONB DEFAULT '[]',
    assessment_activities JSONB DEFAULT '[]',
    validation_notes JSONB DEFAULT '[]',
    is_user_modified BOOLEAN DEFAULT FALSE,
    modified_by UUID REFERENCES users(id),
    modified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE performance_evidence_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    evidence TEXT NOT NULL,
    sub_evidence JSONB DEFAULT '[]',
    source_references JSONB DEFAULT '[]',
    assessment_instructions JSONB NOT NULL,
    marking_guide JSONB NOT NULL,
    assessment_instrument JSONB NOT NULL,
    sub_evidence_validations JSONB DEFAULT '[]',
    is_user_modified BOOLEAN DEFAULT FALSE,
    modified_by UUID REFERENCES users(id),
    modified_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE knowledge_evidence_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE knowledge_evidence_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    knowledge_evidence_point TEXT NOT NULL,
    mapping_status VARCHAR(20) NOT NULL, -- 'Fully maps', 'Partially maps', 'Does not map'
    assessment_instructions JSONB NOT NULL DEFAULT '{}'::jsonb,
    marking_guide JSONB NOT NULL DEFAULT '{}'::jsonb,
    assessment_instrument JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_references JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_ke_validation_run ON knowledge_evidence_validation(validation_run_id);
CREATE INDEX idx_ke_validation_status ON knowledge_evidence_validation(mapping_status);
CREATE INDEX idx_ke_validation_instructions_gin ON knowledge_evidence_validation USING GIN (assessment_instructions);
CREATE INDEX idx_ke_validation_sources_gin ON knowledge_evidence_validation USING GIN (source_references);


CREATE TABLE assessment_conditions_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE validation_mapping (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    element TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE validation_mapping_criteria (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    validation_mapping_id UUID NOT NULL REFERENCES validation_mapping(id) ON DELETE CASCADE,
    payload JSONB NOT NULL,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);


CREATE TABLE document_versions (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    report_version INTEGER DEFAULT 1,
    is_latest BOOLEAN DEFAULT TRUE,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE UNIQUE INDEX ux_document_latest
ON document_versions(document_id)
WHERE is_latest = TRUE;


CREATE TABLE exports (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    available_formats JSONB DEFAULT '[]',
    branding_snapshot JSONB,
    export_path TEXT,
    export_count INTEGER DEFAULT 0,
    last_exported_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE audit_logs (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    document_id UUID REFERENCES documents(id) ON DELETE CASCADE,
    processing_run_id UUID REFERENCES processing_runs(id) ON DELETE CASCADE,
    agent_execution_id UUID REFERENCES agent_executions(id) ON DELETE CASCADE,
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    event_type VARCHAR(100) NOT NULL,
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);


CREATE INDEX idx_documents_branding ON documents(branding_profile_id);

CREATE INDEX idx_processing_runs_document
ON processing_runs(document_id);

CREATE INDEX idx_agent_exec_run
ON agent_executions(processing_run_id);

CREATE INDEX idx_agent_exec_order
ON agent_executions(processing_run_id, execution_order);

CREATE INDEX idx_agent_exec_status
ON agent_executions(status);

CREATE INDEX idx_fs_agent_exec
ON foundation_skills_mapping(agent_execution_id);

CREATE INDEX idx_pe_agent_exec
ON performance_evidence_validation(agent_execution_id);

CREATE INDEX idx_audit_event
ON audit_logs(event_type);

CREATE INDEX idx_audit_metadata
ON audit_logs USING GIN (metadata);









-- ==================================================
-- Knowledge Evidence Validation



CREATE TABLE knowledge_evidence_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    validation_run_id UUID NOT NULL REFERENCES validation_runs(id) ON DELETE CASCADE,
    knowledge_id VARCHAR(50),
    knowledge_evidence_point TEXT NOT NULL,
    mapping_status VARCHAR(20) NOT NULL, -- 'Fully maps', 'Partially maps', 'Does not map'
    assessment_instructions JSONB NOT NULL DEFAULT '{}'::jsonb,
    marking_guide JSONB NOT NULL DEFAULT '{}'::jsonb,
    assessment_instrument JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_references JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_ke_validation_run ON knowledge_evidence_validation(validation_run_id);
CREATE INDEX idx_ke_validation_status ON knowledge_evidence_validation(mapping_status);
CREATE INDEX idx_ke_validation_instructions_gin ON knowledge_evidence_validation USING GIN (assessment_instructions);
CREATE INDEX idx_ke_validation_sources_gin ON knowledge_evidence_validation USING GIN (source_references);

-- Performance Evidence Validation
CREATE TABLE performance_evidence_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    validation_run_id UUID NOT NULL REFERENCES validation_runs(id) ON DELETE CASCADE,
    evidence_id VARCHAR(50),
    requirement TEXT NOT NULL,
    mapping_status VARCHAR(20) NOT NULL, -- 'Fully maps', 'Partially maps', 'Does not map'
    assessment_instructions JSONB NOT NULL DEFAULT '{}'::jsonb,
    marking_guide JSONB NOT NULL DEFAULT '{}'::jsonb,
    assessment_instrument JSONB NOT NULL DEFAULT '{}'::jsonb,
    source_references JSONB DEFAULT '[]'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX idx_pe_validation_run ON performance_evidence_validation(validation_run_id);
CREATE INDEX idx_pe_validation_status ON performance_evidence_validation(mapping_status);
CREATE INDEX idx_pe_validation_instructions_gin ON performance_evidence_validation USING GIN (assessment_instructions);
CREATE INDEX idx_pe_validation_sources_gin ON performance_evidence_validation USING GIN (source_references);

-- Assessment Conditions Validation
CREATE TABLE assessment_conditions_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    validation_run_id UUID NOT NULL REFERENCES validation_runs(id) ON DELETE CASCADE,
    condition_id VARCHAR(50),
    assessment_conditions TEXT NOT NULL,
    mapping_status VARCHAR(20) NOT NULL, -- 'Fully maps', 'Partially maps', 'Does not map'
    assessment_tool_address JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP
);
