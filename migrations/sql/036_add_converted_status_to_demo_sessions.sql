-- Add 'converted' to demo_sessions status check constraint
-- Migration: 036_add_converted_status_to_demo_sessions.sql
-- Created: 2026-05-22

-- Drop the old check constraint and recreate it with 'converted' included
ALTER TABLE demo_sessions
    DROP CONSTRAINT IF EXISTS demo_sessions_status_check;

ALTER TABLE demo_sessions
    ADD CONSTRAINT demo_sessions_status_check
    CHECK (status IN ('created', 'demo_processing', 'demo_done', 'upgraded', 'full_processing', 'completed', 'failed', 'expired', 'converted'));
