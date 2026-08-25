-- Migration 044: Stripe Coupon Redemptions & Zoho Sync Log Fields

CREATE TABLE IF NOT EXISTS coupon_redemptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    stripe_customer_id VARCHAR(255),
    stripe_coupon_id VARCHAR(255) NOT NULL,
    coupon_code VARCHAR(100),
    discount_type VARCHAR(50),
    discount_value DOUBLE PRECISION,
    amount_saved INTEGER DEFAULT 0,
    currency VARCHAR(10) DEFAULT 'aud',
    stripe_session_id VARCHAR(255),
    stripe_invoice_id VARCHAR(255),
    stripe_subscription_id VARCHAR(255),
    redeemed_at TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT CURRENT_TIMESTAMP,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_coupon_redemptions_user_id ON coupon_redemptions(user_id);
CREATE INDEX IF NOT EXISTS idx_coupon_redemptions_session_id ON coupon_redemptions(stripe_session_id);
CREATE INDEX IF NOT EXISTS idx_coupon_redemptions_invoice_id ON coupon_redemptions(stripe_invoice_id);

-- Add coupon tracking fields to zoho_sync_logs table
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS last_redeemed_coupon VARCHAR(100);
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS last_coupon_discount_amount NUMERIC;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS coupon_redeemed_at VARCHAR(100);
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS total_coupon_redemptions_count INTEGER DEFAULT 0;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS total_coupon_discount_savings NUMERIC;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS has_used_coupon BOOLEAN DEFAULT FALSE;
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS last_discount_type VARCHAR(50);
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS first_redeemed_coupon VARCHAR(100);
ALTER TABLE zoho_sync_logs ADD COLUMN IF NOT EXISTS first_coupon_redeemed_at VARCHAR(100);

