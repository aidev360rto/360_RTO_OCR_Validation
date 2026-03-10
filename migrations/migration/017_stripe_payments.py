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
        return "017_stripe_payments"

    @property
    def description(self) -> str:
        return "Consolidated Payment Infrastructure: Transactions, Events, Logs, Refunds, and Webhooks"

    def up(self, cursor) -> bool:
        script = self.read_sql_file("017_stripe_payments.sql")
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback: removes all payment-related tables and the stripe_customer_id from users.
        """
        # Drop tables in reverse order of dependency
        cursor.execute("DROP TABLE IF EXISTS payment_webhooks_raw;")
        cursor.execute("DROP TABLE IF EXISTS payment_refunds;")
        cursor.execute("DROP TABLE IF EXISTS payment_logs;")
        cursor.execute("DROP TABLE IF EXISTS payment_events;")
        cursor.execute("DROP TABLE IF EXISTS payment_transactions;")

        # Remove column from users
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS stripe_customer_id;")

        return True
