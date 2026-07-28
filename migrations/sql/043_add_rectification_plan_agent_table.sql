-- Migration: 043_add_rectification_plan_agent_table
-- Description: Create the rectification_plan_agent table to persist the output of the
--              rectification plan agent. The full plan JSON is stored in plan_data (JSONB)
--              so it can be retrieved cheaply without regenerating (idempotency).
--
-- Relationship: one row per agent_execution, linked to agent_executions.id.
-- The unique constraint on agent_execution_id ensures a processing run can only
-- have one rectification plan record.

CREATE TABLE IF NOT EXISTS rectification_plan_agent (
    id                  UUID        PRIMARY KEY DEFAULT uuid_generate_v4(),
    agent_execution_id  UUID        NOT NULL REFERENCES agent_executions(id) ON DELETE CASCADE,
    plan_data           JSONB       NOT NULL DEFAULT '{}'::jsonb,
    created_at          TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_rectification_plan_agent_execution UNIQUE (agent_execution_id)
);

-- Fast lookup by agent_execution_id (JOIN path from processing_run_id)
CREATE INDEX IF NOT EXISTS idx_rectification_plan_agent_execution
    ON rectification_plan_agent (agent_execution_id);

-- GIN index on plan_data for potential future JSON queries (e.g. filter by unit_code)
CREATE INDEX IF NOT EXISTS idx_rectification_plan_agent_plan_data_gin
    ON rectification_plan_agent USING GIN (plan_data);
