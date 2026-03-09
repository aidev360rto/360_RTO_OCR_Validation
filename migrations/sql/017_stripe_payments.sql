-- Migration: 015_stripe_payments
-- Description: Add Stripe payment tables and stripe_customer_id to users

-- Add stripe_customer_id to users table (idempotent)
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS stripe_customer_id VARCHAR(255) NULL;

CREATE INDEX IF NOT EXISTS idx_users_stripe_customer_id
    ON users (stripe_customer_id);


-- Idempotency table: one row per processed Stripe event
CREATE TABLE IF NOT EXISTS payment_events (
    id                UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stripe_event_id   VARCHAR(255) NOT NULL UNIQUE,
    stripe_session_id VARCHAR(255) NOT NULL UNIQUE,
    user_id           UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    processed_at      TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_payment_events_stripe_event_id
    ON payment_events (stripe_event_id);

CREATE INDEX IF NOT EXISTS idx_payment_events_user_id
    ON payment_events (user_id);


-- Audit / payment log table: one row per completed payment
CREATE TABLE IF NOT EXISTS payment_logs (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    stripe_session_id  VARCHAR(255) NOT NULL,
    payment_intent_id  VARCHAR(255) NULL,
    amount_total       INTEGER NOT NULL,   -- Smallest currency unit (cents)
    currency           VARCHAR(10) NOT NULL,
    credits_added      INTEGER NOT NULL,
    package_id         VARCHAR(100) NOT NULL,
    status             VARCHAR(50) NOT NULL DEFAULT 'completed',
    created_at         TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_payment_logs_user_id
    ON payment_logs (user_id);

CREATE INDEX IF NOT EXISTS idx_payment_logs_stripe_session_id
    ON payment_logs (stripe_session_id);
