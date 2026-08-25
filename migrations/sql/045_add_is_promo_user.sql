-- Migration: 045_add_is_promo_user.sql
-- Description: Add is_promo_user boolean flag to users, demo_sessions, and zoho_sync_logs tables.

ALTER TABLE users ADD COLUMN IF NOT EXISTS is_promo_user BOOLEAN DEFAULT FALSE;
ALTER TABLE demo_sessions ADD COLUMN IF NOT EXISTS is_promo_user BOOLEAN DEFAULT FALSE;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS is_promo_user BOOLEAN DEFAULT FALSE;
