-- Migration: drop_raw_response
-- Description: Drop redundant raw_response column from agent_executions

ALTER TABLE agent_executions DROP COLUMN IF EXISTS raw_response;
