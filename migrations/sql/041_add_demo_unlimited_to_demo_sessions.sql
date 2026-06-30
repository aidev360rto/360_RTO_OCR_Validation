-- Migration: 041_add_demo_unlimited_to_demo_sessions.sql
-- Add demo_unlimited flag to demo_sessions to allow unlimited tests for specific emails.

ALTER TABLE demo_sessions
    ADD COLUMN IF NOT EXISTS demo_unlimited BOOLEAN NOT NULL DEFAULT FALSE;
