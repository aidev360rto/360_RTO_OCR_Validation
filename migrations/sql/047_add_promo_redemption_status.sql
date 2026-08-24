-- Migration: 047_add_promo_redemption_status.sql
-- Description: Add promo_redemption_status to zoho_sync_logs table.

ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS promo_redemption_status VARCHAR(100) NULL;
