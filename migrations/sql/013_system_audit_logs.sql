-- Migration: 013_system_audit_logs
-- Description: Create system_audit_logs table for tracking system activities
-- Created: 2026-02-23

-- Create the system_audit_logs table
CREATE TABLE IF NOT EXISTS system_audit_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    action_type VARCHAR(100) NOT NULL,
    module_name VARCHAR(100) NOT NULL,
    description TEXT,
    ip_address VARCHAR(45),
    user_agent VARCHAR(500),
    metadata JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Create indexes for efficient querying
CREATE INDEX IF NOT EXISTS idx_system_audit_logs_user_id 
ON system_audit_logs(user_id);

CREATE INDEX IF NOT EXISTS idx_system_audit_logs_created_at 
ON system_audit_logs(created_at);

CREATE INDEX IF NOT EXISTS idx_system_audit_logs_action_type 
ON system_audit_logs(action_type);

CREATE INDEX IF NOT EXISTS idx_system_audit_logs_module_name 
ON system_audit_logs(module_name);

CREATE INDEX IF NOT EXISTS idx_system_audit_logs_user_created 
ON system_audit_logs(user_id, created_at);
