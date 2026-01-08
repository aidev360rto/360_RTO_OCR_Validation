CREATE TABLE IF NOT EXISTS compliance_validation (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    elements_and_performance_criteria JSONB NOT NULL DEFAULT '{}'::jsonb,
    foundation_skills JSONB NOT NULL DEFAULT '{}'::jsonb,
    performance_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    knowledge_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
    assessment_conditions JSONB NOT NULL DEFAULT '{}'::jsonb,
    traffic_light_totals JSONB NOT NULL DEFAULT '{}'::jsonb,
	created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
);

-- CREATE TABLE IF NOT EXISTS mapping_agent (
--     id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
--     agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
--     performance_criteria_id JSONB NOT NULL DEFAULT '{}'::jsonb,
--     performance_evidence JSONB NOT NULL DEFAULT '{}'::jsonb,
--     assessment_conditions JSONB NOT NULL DEFAULT '{}'::jsonb,
--     foundational_skills JSONB NOT NULL DEFAULT '{}'::jsonb,
--     practical_demonstration JSONB NOT NULL DEFAULT '{}'::jsonb,
--     written_knowledge JSONB NOT NULL DEFAULT '{}'::jsonb, 
-- 	created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
 
-- )

CREATE TABLE IF NOT EXISTS mapping_agent (
    id UUID PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id UUID NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    mapping_table JSONB NOT NULL DEFAULT '{}'::jsonb,
	created_at TIMESTAMPTZ DEFAULT CURRENT_TIMESTAMP
)




