-- =============================================================================
-- Migration 017: Production-grade payment schema upgrade
-- =============================================================================
-- Addresses all gaps identified for scale:
--   1. Fix critical bug: remove unique constraint on payment_events.stripe_session_id
--   2. Enhance PaymentEvent with event_type, raw_event_snapshot, processing_duration_ms
--   3. Enhance PaymentLog with failure_reason, refund fields, index
--   4. Enhance PaymentTransaction with expires_at, completed_at, ip_address,
--      stripe_customer_id, checkout_session_url, stripe_payment_method_type,
--      attempt_number, superseded_by + composite indexes
--   5. New PaymentRefund table
--   6. New PaymentWebhookRaw table
-- =============================================================================

-- -----------------------------------------------------------------------------
-- 1. Fix CRITICAL BUG: remove unique constraint on payment_events.stripe_session_id
--    payment_intent.payment_failed events have no session_id → empty string
--    collides on second failed payment event and crashes the webhook handler.
-- -----------------------------------------------------------------------------
DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM pg_indexes
        WHERE tablename = 'payment_events'
          AND indexname = 'payment_events_stripe_session_id_key'
    ) THEN
        ALTER TABLE payment_events DROP CONSTRAINT payment_events_stripe_session_id_key;
    END IF;
END $$;

-- Drop old unique index if it was created as an index (not constraint)
DROP INDEX IF EXISTS ix_payment_events_stripe_session_id;

-- Add a plain non-unique index instead (needed for lookups)
CREATE INDEX IF NOT EXISTS ix_pe_stripe_session_id
    ON payment_events (stripe_session_id)
    WHERE stripe_session_id IS NOT NULL AND stripe_session_id != '';

-- -----------------------------------------------------------------------------
-- 2. Enhance PaymentEvent
-- -----------------------------------------------------------------------------
ALTER TABLE payment_events
    ADD COLUMN IF NOT EXISTS event_type            VARCHAR(100)   NULL,
    ADD COLUMN IF NOT EXISTS raw_event_snapshot    JSONB          NULL,
    ADD COLUMN IF NOT EXISTS processing_duration_ms INTEGER       NULL;

-- Index for querying events by session + type
CREATE INDEX IF NOT EXISTS ix_pe_session_type
    ON payment_events (stripe_session_id, event_type)
    WHERE stripe_session_id IS NOT NULL AND stripe_session_id != '';

-- -----------------------------------------------------------------------------
-- 3. Enhance PaymentLog
-- -----------------------------------------------------------------------------
ALTER TABLE payment_logs
    ADD COLUMN IF NOT EXISTS failure_reason  TEXT           NULL,
    ADD COLUMN IF NOT EXISTS refund_amount   INTEGER        NULL,
    ADD COLUMN IF NOT EXISTS refunded_at     TIMESTAMPTZ    NULL;

-- Index on stripe_session_id for fast webhook resolution
CREATE INDEX IF NOT EXISTS ix_pl_stripe_session
    ON payment_logs (stripe_session_id);

-- Composite index for user payment history queries
CREATE INDEX IF NOT EXISTS ix_pl_user_created
    ON payment_logs (user_id, created_at DESC);

-- -----------------------------------------------------------------------------
-- 4. Enhance PaymentTransaction
-- -----------------------------------------------------------------------------
ALTER TABLE payment_transactions
    ADD COLUMN IF NOT EXISTS attempt_number              INTEGER        NOT NULL DEFAULT 1,
    ADD COLUMN IF NOT EXISTS superseded_by               UUID           NULL REFERENCES payment_transactions(id),
    ADD COLUMN IF NOT EXISTS stripe_customer_id          VARCHAR(255)   NULL,
    ADD COLUMN IF NOT EXISTS checkout_session_url        TEXT           NULL,
    ADD COLUMN IF NOT EXISTS stripe_payment_method_type  VARCHAR(100)   NULL,
    ADD COLUMN IF NOT EXISTS ip_address                  VARCHAR(45)    NULL,
    ADD COLUMN IF NOT EXISTS completed_at                TIMESTAMPTZ    NULL,
    ADD COLUMN IF NOT EXISTS expires_at                  TIMESTAMPTZ    NULL;

-- Composite indexes for scale
CREATE INDEX IF NOT EXISTS ix_pt_user_status
    ON payment_transactions (user_id, status);

CREATE INDEX IF NOT EXISTS ix_pt_user_created
    ON payment_transactions (user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS ix_pt_expires_status
    ON payment_transactions (expires_at, status)
    WHERE status = 'pending';

CREATE INDEX IF NOT EXISTS ix_pt_ip_created
    ON payment_transactions (ip_address, created_at DESC)
    WHERE ip_address IS NOT NULL;

-- -----------------------------------------------------------------------------
-- 5. PaymentRefund table (new)
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS payment_refunds (
    id                      UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_transaction_id  UUID            NOT NULL REFERENCES payment_transactions(id),
    user_id                 UUID            NOT NULL REFERENCES users(id),
    stripe_refund_id        VARCHAR(255)    NOT NULL UNIQUE,
    stripe_charge_id        VARCHAR(255)    NULL,
    amount_refunded         INTEGER         NOT NULL,   -- Cents
    currency                VARCHAR(10)     NOT NULL,
    credits_reversed        INTEGER         NOT NULL,
    reason                  VARCHAR(255)    NULL,       -- duplicate | fraudulent | requested_by_customer
    status                  VARCHAR(50)     NOT NULL DEFAULT 'pending',  -- pending | succeeded | failed | cancelled
    initiated_by            VARCHAR(50)     NOT NULL DEFAULT 'admin',    -- system | admin | stripe
    created_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at              TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_pr_user_id
    ON payment_refunds (user_id);

CREATE INDEX IF NOT EXISTS ix_pr_payment_transaction_id
    ON payment_refunds (payment_transaction_id);

-- -----------------------------------------------------------------------------
-- 6. PaymentWebhookRaw table (new) — append-only dead-letter queue
-- -----------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS payment_webhooks_raw (
    id                  UUID            PRIMARY KEY DEFAULT gen_random_uuid(),
    stripe_event_id     VARCHAR(255)    NOT NULL,   -- NOT unique — store every delivery attempt
    event_type          VARCHAR(100)    NOT NULL,
    payload             JSONB           NOT NULL,
    received_at         TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    processing_status   VARCHAR(50)     NOT NULL DEFAULT 'received',  -- received | processed | failed | skipped
    error_message       TEXT            NULL
);

-- Index for replaying/debugging by event_id (multiple rows possible for retries)
CREATE INDEX IF NOT EXISTS ix_pwr_stripe_event_id
    ON payment_webhooks_raw (stripe_event_id);

CREATE INDEX IF NOT EXISTS ix_pwr_received_status
    ON payment_webhooks_raw (received_at DESC, processing_status);
