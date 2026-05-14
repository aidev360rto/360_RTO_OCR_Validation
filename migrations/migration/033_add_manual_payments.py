"""
Migration: 033_add_manual_payments
Description: Add manual bank transfer payment request workflow
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Add manual bank transfer payment request workflow"""

    @property
    def migration_id(self) -> str:
        return '033_add_manual_payments'

    @property
    def description(self) -> str:
        return 'Add manual bank transfer payment request workflow'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('033_add_manual_payments.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute('DROP INDEX IF EXISTS idx_mpsl_request_id;')
        cursor.execute('DROP INDEX IF EXISTS idx_mpp_transaction_id;')
        cursor.execute('DROP INDEX IF EXISTS idx_mpp_request_id;')
        cursor.execute('DROP INDEX IF EXISTS idx_mpr_reference;')
        cursor.execute('DROP INDEX IF EXISTS idx_mpr_status;')
        cursor.execute('DROP INDEX IF EXISTS idx_mpr_user_id;')
        cursor.execute('DROP TABLE IF EXISTS manual_payment_state_log;')
        cursor.execute('DROP TABLE IF EXISTS manual_payment_proofs;')
        cursor.execute('DROP TABLE IF EXISTS bank_account_details;')
        cursor.execute('DROP TABLE IF EXISTS manual_payment_requests;')
        return True
