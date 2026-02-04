-- Demo Pipeline Tables
-- Migration: 007_demo_pipeline.sql
-- Created: 2026-02-02

-- Demo Sessions Table (Source of Truth for demo state)
CREATE TABLE IF NOT EXISTS demo_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    email TEXT NULL,
    trainer_guide_path TEXT NOT NULL,
    uoc_path TEXT NULL,
    uoc_code TEXT NULL,
    industry_context TEXT NULL,
    eapc_result_json JSONB NULL,
    status TEXT NOT NULL DEFAULT 'created' CHECK (status IN ('created', 'demo_processing', 'demo_done', 'upgraded', 'full_processing', 'completed', 'failed', 'expired')),
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    expires_at TIMESTAMP WITH TIME ZONE DEFAULT (NOW() + INTERVAL '30 minutes')
);

-- Demo to Full Mapping Table (Links demo session to production entities after upgrade)
CREATE TABLE IF NOT EXISTS demo_to_full_map (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    demo_session_id UUID NOT NULL REFERENCES demo_sessions(id) ON DELETE CASCADE,
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    processing_run_id UUID NULL REFERENCES processing_runs(id) ON DELETE SET NULL,
    upgraded_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    UNIQUE(demo_session_id)
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_demo_sessions_status ON demo_sessions(status);
CREATE INDEX IF NOT EXISTS idx_demo_sessions_expires_at ON demo_sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_demo_sessions_created_at ON demo_sessions(created_at);
CREATE INDEX IF NOT EXISTS idx_demo_to_full_map_document_id ON demo_to_full_map(document_id);
