-- Migration: 027_add_missing_zoho_log_fields
-- Description: Add missing total_subscription_credits_purchased column to zoho_sync_logs

ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS total_subscription_credits_purchased INTEGER DEFAULT 0;
