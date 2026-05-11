-- Migration: 032_woocommerce_order_sync_logs.sql
-- Description: Store append-only WooCommerce order sync payload logs

CREATE TABLE IF NOT EXISTS woocommerce_order_sync_logs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    payment_transaction_id UUID NOT NULL REFERENCES payment_transactions(id) ON DELETE CASCADE,
    woocommerce_order_id INTEGER NULL,
    action VARCHAR(50) NOT NULL,
    target_status VARCHAR(50) NULL,
    billing_interval VARCHAR(50) NULL,
    request_payload JSONB NULL,
    response_payload JSONB NULL,
    error_message TEXT NULL,
    created_at TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_wc_order_sync_logs_payment_transaction_id
    ON woocommerce_order_sync_logs(payment_transaction_id);

CREATE INDEX IF NOT EXISTS idx_wc_order_sync_logs_order_id
    ON woocommerce_order_sync_logs(woocommerce_order_id);

CREATE INDEX IF NOT EXISTS idx_wc_order_sync_logs_created_at
    ON woocommerce_order_sync_logs(created_at);
