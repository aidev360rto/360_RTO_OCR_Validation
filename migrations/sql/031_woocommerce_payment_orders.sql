-- Migration: 031_woocommerce_payment_orders.sql
-- Description: Track WooCommerce orders created for Stripe payments

ALTER TABLE payment_transactions
    ADD COLUMN IF NOT EXISTS woocommerce_order_id INTEGER NULL,
    ADD COLUMN IF NOT EXISTS woocommerce_order_status VARCHAR(50) NULL,
    ADD COLUMN IF NOT EXISTS woocommerce_order_error TEXT NULL,
    ADD COLUMN IF NOT EXISTS woocommerce_order_created_at TIMESTAMPTZ NULL;

CREATE UNIQUE INDEX IF NOT EXISTS idx_payment_transactions_wc_order_id
    ON payment_transactions(woocommerce_order_id)
    WHERE woocommerce_order_id IS NOT NULL;
