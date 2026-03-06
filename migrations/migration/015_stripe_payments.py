"""
Migration: 015_stripe_payments
Description: Add Stripe payment tables (payment_events, payment_logs)
             and stripe_customer_id column to users table.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Stripe Payments Schema
    Similar to TypeORM's MigrationInterface pattern
    """

    @property
    def migration_id(self) -> str:
        return "015_stripe_payments"

    @property
    def description(self) -> str:
        return "Add Stripe payment tables and stripe_customer_id to users"

    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes).
        Reads and runs migrations/sql/015_stripe_payments.sql
        """
        script = self.read_sql_file("015_stripe_payments.sql")
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback: drops payment tables and removes stripe_customer_id column.
        """
        cursor.execute("DROP TABLE IF EXISTS payment_logs;")
        cursor.execute("DROP TABLE IF EXISTS payment_events;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS stripe_customer_id;")
        return True
