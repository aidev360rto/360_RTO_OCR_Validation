-- Migration: Add validator_info and uoc_extraction columns
-- Description: Move UoC data and validator signatures from validator.json to the database.

-- Add columns to documents table
ALTER TABLE documents ADD COLUMN IF NOT EXISTS validator_info JSONB;
ALTER TABLE documents ADD COLUMN IF NOT EXISTS uoc_extraction JSONB;

-- Add columns to demo_sessions table
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS validator_info JSONB;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS uoc_extraction JSONB;
