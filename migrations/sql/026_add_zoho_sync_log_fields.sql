-- Migration: 026_add_zoho_sync_log_fields
-- Description: Add organization and lead_stage columns to zoho_sync_logs
-- Author: Antigravity
-- Created: 2026-04-10

ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS organization VARCHAR(255);
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS lead_stage VARCHAR(100);
