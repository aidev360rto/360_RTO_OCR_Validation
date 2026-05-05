-- Migration: 028_stripe_price_history
-- Description: Add append-only Stripe price history snapshots

CREATE TABLE IF NOT EXISTS stripe_price_history (
    id                      UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    stripe_price_id         VARCHAR(255) NOT NULL,
    product_id              UUID NOT NULL,
    stripe_product_id       VARCHAR(255) NOT NULL,

    currency                VARCHAR(10)  NOT NULL,
    unit_amount             INTEGER      NOT NULL,
    billing_interval        VARCHAR(50)  NULL,
    billing_interval_count  INTEGER      NULL,
    billing_scheme          VARCHAR(50)  NULL,

    is_active               BOOLEAN      NOT NULL,
    is_default              BOOLEAN      NOT NULL,

    valid_from              TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    valid_to                TIMESTAMPTZ  NULL,

    change_reason           VARCHAR(255) NULL,

    created_at              TIMESTAMPTZ  NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_stripe_price_history_price
    ON stripe_price_history (stripe_price_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_stripe_price_history_product
    ON stripe_price_history (stripe_product_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_stripe_price_history_validity
    ON stripe_price_history (stripe_price_id, valid_from DESC, valid_to);
