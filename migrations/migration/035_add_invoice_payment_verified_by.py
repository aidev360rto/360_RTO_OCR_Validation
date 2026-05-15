"""
Migration: 035_add_invoice_payment_verified_by
Description: Add admin verifier tracking for invoice payments
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Add admin verifier tracking for invoice payments"""

    @property
    def migration_id(self) -> str:
        return '035_add_invoice_payment_verified_by'

    @property
    def description(self) -> str:
        return 'Add admin verifier tracking for invoice payments'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('035_add_invoice_payment_verified_by.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_payment_verified_by;')
        return True
