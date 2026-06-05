-- Migration: 040_add_is_checked_to_demo_sessions.sql
-- Track whether an admin has opened a demo user from the admin list.

ALTER TABLE demo_sessions
    ADD COLUMN IF NOT EXISTS is_checked BOOLEAN NOT NULL DEFAULT FALSE;

CREATE INDEX IF NOT EXISTS idx_demo_sessions_is_checked
    ON demo_sessions (is_checked);
