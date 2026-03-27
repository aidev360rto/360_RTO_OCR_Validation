-- Migration: Add accept_terms to users and demo_sessions tables
ALTER TABLE users ADD COLUMN IF NOT EXISTS accept_terms BOOLEAN DEFAULT FALSE;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS accept_terms BOOLEAN DEFAULT FALSE;
