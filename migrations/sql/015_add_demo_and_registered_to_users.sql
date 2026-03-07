-- Migration: Add demo and registration flags to users and demo_sessions
-- Created at: 2026-03-06

-- Add is_demo column to users
DO $$ 
BEGIN 
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='users' AND column_name='is_demo') THEN
        ALTER TABLE users ADD COLUMN is_demo BOOLEAN DEFAULT FALSE;
    END IF;
END $$;

-- Add is_demo column to demo_sessions
DO $$ 
BEGIN 
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='demo_sessions' AND column_name='is_demo') THEN
        ALTER TABLE demo_sessions ADD COLUMN is_demo BOOLEAN DEFAULT TRUE;
    END IF;
END $$;

-- Add is_registered column to demo_sessions
DO $$ 
BEGIN 
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='demo_sessions' AND column_name='is_registered') THEN
        ALTER TABLE demo_sessions ADD COLUMN is_registered BOOLEAN DEFAULT FALSE;
    END IF;
END $$;
