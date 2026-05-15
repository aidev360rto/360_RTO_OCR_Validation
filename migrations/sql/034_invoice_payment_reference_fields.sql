ALTER TABLE payment_transactions
    ADD COLUMN IF NOT EXISTS invoice_payment_reference VARCHAR(255) NULL,
    ADD COLUMN IF NOT EXISTS invoice_payment_date TIMESTAMPTZ NULL,
    ADD COLUMN IF NOT EXISTS invoice_payment_notes TEXT NULL,
    ADD COLUMN IF NOT EXISTS invoice_receipt_url TEXT NULL,
    ADD COLUMN IF NOT EXISTS invoice_product_name VARCHAR(255) NULL,
    ADD COLUMN IF NOT EXISTS invoice_product_description TEXT NULL,
    ADD COLUMN IF NOT EXISTS invoice_payment_verified_by UUID NULL REFERENCES users(id),
    ADD COLUMN IF NOT EXISTS invoice_reference_submitted_at TIMESTAMPTZ NULL;

CREATE INDEX IF NOT EXISTS idx_payment_transactions_invoice_reference
    ON payment_transactions(invoice_payment_reference)
    WHERE invoice_payment_reference IS NOT NULL;
