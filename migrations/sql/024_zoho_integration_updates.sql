-- Migration: 024_zoho_integration_updates
-- Description: Consolidated Zoho integration updates (formerly 024, 025, 028)
-- Includes: zoho_record_id & zoho_contact_id for users and demo_sessions, and zoho_sync_logs table.
-- Author: Antigravity
-- Created: 2026-04-09

-- 1. Users Table: Add zoho_record_id and zoho_contact_id
DO $$ 
BEGIN 
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns 
                   WHERE table_name='users' AND column_name='zoho_record_id') THEN
        ALTER TABLE users ADD COLUMN zoho_record_id VARCHAR(255);
    END IF;
    
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns 
                   WHERE table_name='users' AND column_name='zoho_contact_id') THEN
        ALTER TABLE users ADD COLUMN zoho_contact_id VARCHAR(255);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_users_zoho_record_id ON users(zoho_record_id);
CREATE INDEX IF NOT EXISTS idx_users_zoho_contact_id ON users(zoho_contact_id);

-- 2. Demo Sessions Table: Add zoho_record_id and zoho_contact_id
DO $$ 
BEGIN 
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns 
                   WHERE table_name='demo_sessions' AND column_name='zoho_record_id') THEN
        ALTER TABLE demo_sessions ADD COLUMN zoho_record_id VARCHAR(255);
    END IF;
    
    IF NOT EXISTS (SELECT 1 FROM information_schema.columns 
                   WHERE table_name='demo_sessions' AND column_name='zoho_contact_id') THEN
        ALTER TABLE demo_sessions ADD COLUMN zoho_contact_id VARCHAR(255);
    END IF;
END $$;

CREATE INDEX IF NOT EXISTS idx_demo_sessions_zoho_contact_id ON demo_sessions(zoho_contact_id);

-- 3. Zoho Sync Logs Table
CREATE TABLE IF NOT EXISTS zoho_sync_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID REFERENCES users(id) ON DELETE SET NULL,
    module_name VARCHAR(100) NOT NULL,
    action VARCHAR(100) NOT NULL,
    status VARCHAR(50) NOT NULL,
    
    -- Detailed Payload Fields
    email VARCHAR(255),
    external_user_id VARCHAR(100),
    full_name VARCHAR(255),
    
    -- Section A - Identity
    first_name VARCHAR(100),
    last_name VARCHAR(100),
    phone VARCHAR(50),
    lead_source VARCHAR(100),
    account_status VARCHAR(50),
    signup_at VARCHAR(100),
    
    -- Section B - Demo
    demo_taken BOOLEAN,
    demo_date VARCHAR(100),
    demo_status VARCHAR(50),
    demo_terms_accepted BOOLEAN,
    demo_converted BOOLEAN,
    
    -- Section C - Subscription
    current_stage VARCHAR(50),
    subscription_status VARCHAR(50),
    plan_name VARCHAR(100),
    subscription_renewal_date VARCHAR(100),
    stripe_customer_id VARCHAR(100),
    stripe_subscription_id VARCHAR(100),
    
    -- Section D - Subscription & Billing
    plan_interval VARCHAR(50),
    subscription_start_date VARCHAR(100),
    subscription_cancelled BOOLEAN DEFAULT FALSE,
    subscription_cancellation_date VARCHAR(100),
    subscription_end_date VARCHAR(100),
    
    -- Section E - Credits & Usage
    available_credits INTEGER,
    total_credits_purchased INTEGER,
    credits_used_lifetime INTEGER,
    total_validations_run INTEGER,
    total_documents_uploaded INTEGER,
    last_validation_date VARCHAR(100),
    credit_type VARCHAR(50),
    credit_reset_date VARCHAR(100),
    credit_end_date VARCHAR(100),
    topup_count INTEGER DEFAULT 0,
    total_topup_spend NUMERIC(10, 2) DEFAULT 0.00,
    
    -- Section F - Payments & Engagement
    total_payments_made INTEGER,
    last_payment_date VARCHAR(100),
    last_payment_amount_aud NUMERIC,
    payment_method VARCHAR(100),
    has_refund BOOLEAN,
    refund_amount NUMERIC,
    last_login_date VARCHAR(100),
    last_active_date VARCHAR(100),
    
    -- Raw JSON Payloads
    request_payload JSONB,
    response_data JSONB,
    error_message TEXT,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
);

-- Indexes for zoho_sync_logs
CREATE INDEX IF NOT EXISTS idx_zoho_sync_logs_user_id ON zoho_sync_logs(user_id);
CREATE INDEX IF NOT EXISTS idx_zoho_sync_logs_email ON zoho_sync_logs(email);
CREATE INDEX IF NOT EXISTS idx_zoho_sync_logs_status_date ON zoho_sync_logs(status, created_at);

