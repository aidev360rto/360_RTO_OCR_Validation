-- Migration: 016_payment_transactions
-- Description: Add payment_transactions table for full payment lifecycle tracking

CREATE TABLE IF NOT EXISTS payment_transactions (
    id                 UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id            UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    stripe_session_id  VARCHAR(255) NULL,
    payment_intent_id  VARCHAR(255) NULL,
    package_id         VARCHAR(100) NOT NULL,
    credits            INTEGER NOT NULL,
    amount_total       INTEGER NOT NULL,        -- Smallest currency unit (cents)
    currency           VARCHAR(10) NOT NULL,
    status             VARCHAR(50) NOT NULL DEFAULT 'pending',
    failure_reason     TEXT NULL,
    created_at         TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at         TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Unique index so we can look up exactly one record per Stripe session
CREATE UNIQUE INDEX IF NOT EXISTS idx_pt_stripe_session_id
    ON payment_transactions (stripe_session_id)
    WHERE stripe_session_id IS NOT NULL;

-- Non-unique index: one user can have many payment attempts
CREATE INDEX IF NOT EXISTS idx_pt_user_id
    ON payment_transactions (user_id);

-- Lookup by payment_intent on failure webhooks
CREATE INDEX IF NOT EXISTS idx_pt_payment_intent_id
    ON payment_transactions (payment_intent_id)
    WHERE payment_intent_id IS NOT NULL;
