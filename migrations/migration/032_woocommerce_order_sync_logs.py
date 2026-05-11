"""
Migration: 032_woocommerce_order_sync_logs
Description: Store append-only WooCommerce order sync payload logs
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Store append-only WooCommerce order sync payload logs"""

    @property
    def migration_id(self) -> str:
        return '032_woocommerce_order_sync_logs'

    @property
    def description(self) -> str:
        return 'Store append-only WooCommerce order sync payload logs'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('032_woocommerce_order_sync_logs.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute('DROP INDEX IF EXISTS idx_wc_order_sync_logs_created_at;')
        cursor.execute('DROP INDEX IF EXISTS idx_wc_order_sync_logs_order_id;')
        cursor.execute('DROP INDEX IF EXISTS idx_wc_order_sync_logs_payment_transaction_id;')
        cursor.execute('DROP TABLE IF EXISTS woocommerce_order_sync_logs;')
        return True
