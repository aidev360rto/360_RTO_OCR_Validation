"""
Migration: 031_woocommerce_payment_orders
Description: Track WooCommerce orders created for Stripe payments
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Track WooCommerce orders created for Stripe payments"""

    @property
    def migration_id(self) -> str:
        return '031_woocommerce_payment_orders'

    @property
    def description(self) -> str:
        return 'Track WooCommerce orders created for Stripe payments'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('031_woocommerce_payment_orders.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute('DROP INDEX IF EXISTS idx_payment_transactions_wc_order_id;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS woocommerce_order_created_at;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS woocommerce_order_error;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS woocommerce_order_status;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS woocommerce_order_id;')
        return True
