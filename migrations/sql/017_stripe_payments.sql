-- Migration: 017_stripe_payments
-- Description: Consolidated Payment Infrastructure (Transactions, Events, Logs, Refunds, Webhooks)
-- This file contains the complete, normalized schema for the payment system.

-- 1. Users Table Enhancement
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS stripe_customer_id VARCHAR(255) NULL;

CREATE INDEX IF NOT EXISTS idx_users_stripe_customer_id
    ON users (stripe_customer_id);


-- 2. Payment Transactions (Operational Table)
CREATE TABLE IF NOT EXISTS payment_transactions (
    id                          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                     UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    stripe_session_id           VARCHAR(255) NULL UNIQUE,
    payment_intent_id           VARCHAR(255) NULL,
    
    package_id                  VARCHAR(100) NOT NULL,
    credits                     INTEGER NOT NULL,
    amount_total                INTEGER NOT NULL,        -- Smallest currency unit (cents)
    currency                    VARCHAR(10) NOT NULL,
    
    -- Status: pending | processing | completed | failed | cancelled | expired
    status                      VARCHAR(50) NOT NULL DEFAULT 'pending',
    failure_reason              TEXT NULL,
    
    -- Retry / attempt tracking
    attempt_number              INTEGER NOT NULL DEFAULT 1,
    superseded_by               UUID NULL REFERENCES payment_transactions(id),
    
    -- Stripe lifecycle snapshot fields
    stripe_customer_id          VARCHAR(255)   NULL,
    checkout_session_url        TEXT           NULL,
    stripe_payment_method_type  VARCHAR(100)   NULL,
    
    -- Operational / fraud-detection fields
    ip_address                  VARCHAR(45)    NULL,
    completed_at                TIMESTAMPTZ    NULL,
    expires_at                  TIMESTAMPTZ    NULL,
    
    created_at                  TIMESTAMPTZ    DEFAULT NOW(),
    updated_at                  TIMESTAMPTZ    DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_pt_user_id ON payment_transactions (user_id);
CREATE INDEX IF NOT EXISTS ix_pt_payment_intent_id ON payment_transactions (payment_intent_id) WHERE payment_intent_id IS NOT NULL;
CREATE INDEX IF NOT EXISTS ix_pt_user_status ON payment_transactions (user_id, status);
CREATE INDEX IF NOT EXISTS ix_pt_user_created ON payment_transactions (user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_pt_expires_status ON payment_transactions (expires_at, status) WHERE status = 'pending';
CREATE INDEX IF NOT EXISTS ix_pt_ip_created ON payment_transactions (ip_address, created_at DESC) WHERE ip_address IS NOT NULL;


-- 3. Payment Events (Idempotency / Webhook History)
CREATE TABLE IF NOT EXISTS payment_events (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_transaction_id  UUID NULL REFERENCES payment_transactions(id) ON DELETE SET NULL,
    stripe_event_id         VARCHAR(255) NOT NULL UNIQUE,
    stripe_session_id       VARCHAR(255) NULL, -- Kept for direct lookups
    user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    event_type              VARCHAR(100) NULL,
    raw_event_snapshot      JSONB NULL,
    processing_duration_ms  INTEGER NULL,
    processed_at            TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_pe_stripe_event_id ON payment_events (stripe_event_id);
CREATE INDEX IF NOT EXISTS ix_pe_user_id ON payment_events (user_id);
CREATE INDEX IF NOT EXISTS ix_pe_payment_transaction_id ON payment_events (payment_transaction_id);
CREATE INDEX IF NOT EXISTS ix_pe_stripe_session_id ON payment_events (stripe_session_id) WHERE stripe_session_id IS NOT NULL AND stripe_session_id != '';
CREATE INDEX IF NOT EXISTS ix_pe_session_type ON payment_events (stripe_session_id, event_type) WHERE stripe_session_id IS NOT NULL AND stripe_session_id != '';


-- 4. Payment Logs (Audit Trail - Normalized)
CREATE TABLE IF NOT EXISTS payment_logs (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_transaction_id  UUID NULL REFERENCES payment_transactions(id) ON DELETE SET NULL,
    user_id                 UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    stripe_session_id       VARCHAR(255) NOT NULL,
    credits_added           INTEGER NOT NULL,
    status                  VARCHAR(50) NOT NULL DEFAULT 'completed', -- completed | failed | refunded | partially_refunded
    failure_reason          TEXT NULL,
    refund_amount           INTEGER NULL, -- Population if refunded
    refunded_at             TIMESTAMPTZ NULL,
    created_at              TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_pl_user_id ON payment_logs (user_id);
CREATE INDEX IF NOT EXISTS ix_pl_payment_transaction_id ON payment_logs (payment_transaction_id);
CREATE INDEX IF NOT EXISTS ix_pl_stripe_session ON payment_logs (stripe_session_id);
CREATE INDEX IF NOT EXISTS ix_pl_user_created ON payment_logs (user_id, created_at DESC);


-- 5. Payment Refunds
CREATE TABLE IF NOT EXISTS payment_refunds (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_transaction_id  UUID NOT NULL REFERENCES payment_transactions(id),
    user_id                 UUID NOT NULL REFERENCES users(id),
    stripe_refund_id        VARCHAR(255) NOT NULL UNIQUE,
    stripe_charge_id        VARCHAR(255) NULL,
    amount_refunded         INTEGER NOT NULL,   -- Cents
    currency                VARCHAR(10) NOT NULL,
    credits_reversed        INTEGER NOT NULL,
    reason                  VARCHAR(255) NULL,       -- duplicate | fraudulent | requested_by_customer
    status                  VARCHAR(50) NOT NULL DEFAULT 'pending',  -- pending | succeeded | failed | cancelled
    initiated_by            VARCHAR(50) NOT NULL DEFAULT 'admin',    -- system | admin | stripe
    created_at              TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_pr_user_id ON payment_refunds (user_id);
CREATE INDEX IF NOT EXISTS ix_pr_payment_transaction_id ON payment_refunds (payment_transaction_id);


-- 6. Payment Webhooks Raw (Append-only delivery log)
CREATE TABLE IF NOT EXISTS payment_webhooks_raw (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stripe_event_id     VARCHAR(255) NOT NULL,   -- NOT unique
    event_type          VARCHAR(100) NOT NULL,
    payload             JSONB NOT NULL,
    received_at         TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processing_status   VARCHAR(50) NOT NULL DEFAULT 'received',  -- received | processed | failed | skipped
    error_message       TEXT NULL
);

CREATE INDEX IF NOT EXISTS ix_pwr_stripe_event_id ON payment_webhooks_raw (stripe_event_id);
CREATE INDEX IF NOT EXISTS ix_pwr_received_status ON payment_webhooks_raw (received_at DESC, processing_status);
