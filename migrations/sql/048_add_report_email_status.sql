-- Migration: 048_add_report_email_status.sql
-- Description: Add email delivery tracking columns to demo_sessions, processing_runs, and validation_jobs tables.

ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS is_email_sent BOOLEAN DEFAULT FALSE;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS email_status VARCHAR(50) DEFAULT 'PENDING';
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS email_sent_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS email_error TEXT;

ALTER TABLE processing_runs ADD COLUMN IF NOT EXISTS is_email_sent BOOLEAN DEFAULT FALSE;
ALTER TABLE processing_runs ADD COLUMN IF NOT EXISTS email_status VARCHAR(50) DEFAULT 'PENDING';
ALTER TABLE processing_runs ADD COLUMN IF NOT EXISTS email_sent_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE processing_runs ADD COLUMN IF NOT EXISTS email_error TEXT;

ALTER TABLE validation_jobs ADD COLUMN IF NOT EXISTS is_email_sent BOOLEAN DEFAULT FALSE;
ALTER TABLE validation_jobs ADD COLUMN IF NOT EXISTS email_status VARCHAR(50) DEFAULT 'PENDING';
ALTER TABLE validation_jobs ADD COLUMN IF NOT EXISTS email_sent_at TIMESTAMP WITH TIME ZONE;
ALTER TABLE validation_jobs ADD COLUMN IF NOT EXISTS email_error TEXT;
