-- Migration: 022_add_origin_source_columns.sql
-- Description: Add origin_source column to users and demo_sessions tables
-- Created: 2026-03-30

ALTER TABLE users ADD COLUMN IF NOT EXISTS origin_source VARCHAR DEFAULT 'direct';
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS origin_source VARCHAR DEFAULT 'direct';
