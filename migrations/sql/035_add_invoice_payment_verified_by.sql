ALTER TABLE payment_transactions
    ADD COLUMN IF NOT EXISTS invoice_payment_verified_by UUID NULL REFERENCES users(id);
