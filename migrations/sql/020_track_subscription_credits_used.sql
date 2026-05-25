-- Migration 020: Add column to track subscription credits used in current cycle
-- This column helps track how many subscription credits have been used in the 
-- current billing cycle, making it easier to calculate upgrade credits and 
-- for reporting purposes.

ALTER TABLE credit_wallet 
ADD COLUMN IF NOT EXISTS subscription_credits_used_in_cycle INTEGER DEFAULT 0;
