"""
Migration: 034_invoice_payment_reference_fields
Description: Add invoice bank transfer reference fields to payment transactions
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Add invoice bank transfer reference fields to payment transactions"""

    @property
    def migration_id(self) -> str:
        return '034_invoice_payment_reference_fields'

    @property
    def description(self) -> str:
        return 'Add invoice bank transfer reference fields to payment transactions'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('034_invoice_payment_reference_fields.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute('DROP INDEX IF EXISTS idx_payment_transactions_invoice_reference;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_reference_submitted_at;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_payment_verified_by;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_product_description;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_product_name;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_receipt_url;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_payment_notes;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_payment_date;')
        cursor.execute('ALTER TABLE payment_transactions DROP COLUMN IF EXISTS invoice_payment_reference;')
        return True
