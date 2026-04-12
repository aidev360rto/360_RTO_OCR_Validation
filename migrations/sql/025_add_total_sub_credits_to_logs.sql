-- Migration: 025_add_total_sub_credits_to_logs
-- Path: migrations/sql/025_add_total_sub_credits_to_logs.sql

ALTER TABLE zoho_sync_logs 
ADD COLUMN total_subscription_credits_purchased INTEGER DEFAULT 0;
