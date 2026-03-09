"""
Migration: 016_payment_transactions
Description: Add payment_transactions table for full payment lifecycle tracking.
             Tracks status: pending → processing → completed / failed / cancelled / expired
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Payment Transactions Schema
    Similar to TypeORM's MigrationInterface pattern
    """

    @property
    def migration_id(self) -> str:
        return "016_payment_transactions"

    @property
    def description(self) -> str:
        return "Add payment_transactions table for full payment lifecycle tracking"

    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes).
        Reads and runs migrations/sql/016_payment_transactions.sql
        """
        script = self.read_sql_file("016_payment_transactions.sql")
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback: drops payment_transactions table and its indexes.
        """
        cursor.execute("DROP TABLE IF EXISTS payment_transactions;")
        return True
