-- Migration: 018_stripe_subscriptions
-- Description: Adds subscription fields to User, CreditWallet, and CreditLedger

-- 1. Users Table Enhancement
ALTER TABLE users
    ADD COLUMN IF NOT EXISTS stripe_subscription_id VARCHAR(255) NULL;

-- 2. Credit Wallet Enhancements
ALTER TABLE credit_wallet
    ADD COLUMN IF NOT EXISTS subscription_credits INTEGER DEFAULT 0,
    ADD COLUMN IF NOT EXISTS plan_id VARCHAR(100) NULL,
    ADD COLUMN IF NOT EXISTS plan_interval VARCHAR(50) NULL,
    ADD COLUMN IF NOT EXISTS next_credit_reset_date TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS subscription_end_date TIMESTAMPTZ NULL;

-- 3. Credit Ledger Enhancements
ALTER TABLE credit_ledger
    ADD COLUMN IF NOT EXISTS credit_type VARCHAR(50) DEFAULT 'one_off';



CREATE TABLE IF NOT EXISTS stripe_products (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stripe_product_id   VARCHAR(255) NOT NULL UNIQUE,
    name                VARCHAR(500) NOT NULL,
    description         TEXT         NULL,
    -- one_off | subscription
    plan_type           VARCHAR(50)  NOT NULL DEFAULT 'one_off',
    -- credits granted per billing period
    credits             INTEGER      NOT NULL DEFAULT 0,
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    images              JSONB        NULL,
    stripe_metadata     JSONB        NULL,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_stripe_products_id
    ON stripe_products (stripe_product_id);

CREATE INDEX IF NOT EXISTS ix_stripe_products_active_type
    ON stripe_products (is_active, plan_type);


CREATE TABLE IF NOT EXISTS stripe_prices (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stripe_price_id     VARCHAR(255) NOT NULL UNIQUE,
    product_id          UUID NOT NULL REFERENCES stripe_products(id) ON DELETE CASCADE,
    stripe_product_id   VARCHAR(255) NOT NULL,
    currency            VARCHAR(10)  NOT NULL,
    unit_amount         INTEGER      NOT NULL,   -- cents
    billing_interval    VARCHAR(50)  NULL,       -- 'month' | 'year' | NULL (one-off)
    billing_interval_count INTEGER   NULL,
    billing_scheme      VARCHAR(50)  NULL,
    is_active           BOOLEAN      NOT NULL DEFAULT TRUE,
    is_default          BOOLEAN      NOT NULL DEFAULT FALSE,
    stripe_metadata     JSONB        NULL,
    created_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_stripe_prices_id
    ON stripe_prices (stripe_price_id);

CREATE INDEX IF NOT EXISTS ix_stripe_prices_product
    ON stripe_prices (stripe_product_id, is_active);
