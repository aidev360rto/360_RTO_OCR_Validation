-- Migration: Production-Grade Billing Architecture Refactor
-- Description: Creates subscriptions table, enhances ledger, and adds traceability/idempotency fields.

-- 1. Create Subscriptions Table
CREATE TABLE IF NOT EXISTS subscriptions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    stripe_subscription_id VARCHAR(255) UNIQUE NOT NULL,
    stripe_customer_id VARCHAR(255) NOT NULL,
    price_id UUID REFERENCES stripe_prices(id),
    status VARCHAR(50) NOT NULL,
    current_period_start TIMESTAMPTZ,
    current_period_end TIMESTAMPTZ,
    cancel_at_period_end BOOLEAN DEFAULT FALSE,
    cancelled_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    updated_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_subscriptions_user ON subscriptions(user_id);
CREATE INDEX IF NOT EXISTS idx_subscriptions_status ON subscriptions(status);
CREATE UNIQUE INDEX IF NOT EXISTS unique_active_subscription ON subscriptions(user_id) WHERE status = 'active';

-- 2. Enhance Credit Ledger
ALTER TABLE credit_ledger ADD COLUMN IF NOT EXISTS payment_transaction_id UUID NULL REFERENCES payment_transactions(id);
ALTER TABLE credit_ledger ADD COLUMN IF NOT EXISTS subscription_id UUID NULL REFERENCES subscriptions(id);
ALTER TABLE credit_ledger ADD COLUMN IF NOT EXISTS validation_job_id UUID NULL REFERENCES validation_jobs(id);
ALTER TABLE credit_ledger ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_credit_ledger_user ON credit_ledger(client_id);
CREATE INDEX IF NOT EXISTS idx_credit_ledger_created ON credit_ledger(created_at);

-- 3. Relax Credit Ledger Constraints and Increase Length
ALTER TABLE credit_ledger ALTER COLUMN reason TYPE VARCHAR(100);

DO $$
BEGIN
    -- Drop old constraints if they exist (Postgres usually names them table_column_check)
    ALTER TABLE credit_ledger DROP CONSTRAINT IF EXISTS credit_ledger_entry_type_check;
    ALTER TABLE credit_ledger DROP CONSTRAINT IF EXISTS credit_ledger_reason_check;
    
    -- Add new flexible constraints
    IF NOT EXISTS (SELECT 1 FROM pg_constraint WHERE conname = 'credit_ledger_entry_type_check_v2') THEN
        ALTER TABLE credit_ledger ADD CONSTRAINT credit_ledger_entry_type_check_v2 
            CHECK (entry_type IN ('CREDIT', 'DEBIT', 'credit', 'debit'));
    END IF;
END $$;

-- 3. Update Payment Transactions
ALTER TABLE payment_transactions ADD COLUMN IF NOT EXISTS stripe_price_id VARCHAR(255) NULL;

-- 4. Ensure Idempotency Safety for Payments
-- Need to remove existing non-unique index if it exists and add unique constraint
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'unique_payment_intent'
    ) THEN
        ALTER TABLE payment_transactions ADD CONSTRAINT unique_payment_intent UNIQUE(payment_intent_id);
    END IF;
END $$;

-- 5. Wallet Integrity
DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'wallet_non_negative'
    ) THEN
        ALTER TABLE credit_wallet ADD CONSTRAINT wallet_non_negative CHECK (available_credits >= 0);
    END IF;
END $$;
