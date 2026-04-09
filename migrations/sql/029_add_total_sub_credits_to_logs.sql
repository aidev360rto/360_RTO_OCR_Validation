-- Migration: Add total_subscription_credits_purchased to zoho_sync_logs
-- Path: migrations/sql/029_add_total_sub_credits_to_logs.sql

ALTER TABLE zoho_sync_logs 
ADD COLUMN total_subscription_credits_purchased INTEGER DEFAULT 0;
