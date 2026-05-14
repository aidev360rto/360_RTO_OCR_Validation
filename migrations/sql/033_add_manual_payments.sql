-- Migration: 033_add_manual_payments
-- Description: Add manual bank transfer payment request workflow

CREATE TABLE IF NOT EXISTS manual_payment_requests (
    id                         UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id                    UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    requested_amount_aud       NUMERIC(10, 2) NOT NULL,
    credits_requested          INTEGER NOT NULL,
    plan_reference             VARCHAR(255) NULL,
    status                     VARCHAR(50) NOT NULL DEFAULT 'AWAITING_PROOF',
    reviewed_by                UUID NULL REFERENCES users(id),
    reviewed_at                TIMESTAMPTZ NULL,
    admin_notes                TEXT NULL,
    rejection_reason           TEXT NULL,
    credits_allocated          INTEGER NULL,
    credit_ledger_id           UUID NULL REFERENCES credit_ledger(id),
    allocation_idempotency_key VARCHAR(255) UNIQUE NULL,
    proof_deadline             TIMESTAMPTZ NULL,
    payment_reference          VARCHAR(100) UNIQUE NOT NULL,
    ip_address                 VARCHAR(45) NULL,
    user_agent                 VARCHAR(500) NULL,
    created_at                 TIMESTAMPTZ DEFAULT NOW(),
    updated_at                 TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mpr_user_id ON manual_payment_requests(user_id);
CREATE INDEX IF NOT EXISTS idx_mpr_status ON manual_payment_requests(status);
CREATE INDEX IF NOT EXISTS idx_mpr_reference ON manual_payment_requests(payment_reference);

CREATE TABLE IF NOT EXISTS manual_payment_proofs (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id       UUID NOT NULL REFERENCES manual_payment_requests(id) ON DELETE CASCADE,
    uploaded_by      UUID NOT NULL REFERENCES users(id),
    transaction_id   VARCHAR(255) NOT NULL,
    transaction_date TIMESTAMPTZ NULL,
    payer_name       VARCHAR(255) NULL,
    payment_method   VARCHAR(100) NULL,
    notes            TEXT NULL,
    proof_status     VARCHAR(50) NOT NULL DEFAULT 'PENDING',
    reviewer_notes   TEXT NULL,
    created_at       TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mpp_request_id ON manual_payment_proofs(request_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_mpp_transaction_id ON manual_payment_proofs(transaction_id);

CREATE TABLE IF NOT EXISTS bank_account_details (
    id             UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    label          VARCHAR(255) NOT NULL,
    bank_name      VARCHAR(255) NOT NULL,
    account_name   VARCHAR(255) NOT NULL,
    bsb            VARCHAR(20) NULL,
    account_number VARCHAR(50) NOT NULL,
    swift_code     VARCHAR(20) NULL,
    iban           VARCHAR(50) NULL,
    currency       VARCHAR(10) NOT NULL DEFAULT 'AUD',
    instructions   TEXT NULL,
    is_active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMPTZ DEFAULT NOW(),
    updated_at     TIMESTAMPTZ DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS manual_payment_state_log (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    request_id  UUID NOT NULL REFERENCES manual_payment_requests(id) ON DELETE CASCADE,
    from_status VARCHAR(50) NULL,
    to_status   VARCHAR(50) NOT NULL,
    actor_id    UUID NULL REFERENCES users(id),
    actor_type  VARCHAR(20) NOT NULL,
    notes       TEXT NULL,
    created_at  TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_mpsl_request_id ON manual_payment_state_log(request_id);
