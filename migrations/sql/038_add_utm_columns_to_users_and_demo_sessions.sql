-- Migration: 038_add_utm_columns_to_users_and_demo_sessions.sql
-- Purpose: Persist marketing attribution for app registrations and demo leads.

ALTER TABLE users ADD COLUMN IF NOT EXISTS utm_source TEXT NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS utm_medium TEXT NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS utm_campaign TEXT NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS utm_content TEXT NULL;
ALTER TABLE users ADD COLUMN IF NOT EXISTS utm_term TEXT NULL;

ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS utm_source TEXT NULL;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS utm_medium TEXT NULL;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS utm_campaign TEXT NULL;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS utm_content TEXT NULL;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS utm_term TEXT NULL;
