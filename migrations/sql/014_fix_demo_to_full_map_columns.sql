-- Migration: 014_fix_demo_to_full_map_columns.sql
-- Description: Rename upgraded_at to created_at in demo_to_full_map
-- Created: 2026-03-05

ALTER TABLE demo_to_full_map RENAME COLUMN upgraded_at TO created_at;
