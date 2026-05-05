"""
Migration: 028_stripe_price_history
Description: Add append-only Stripe price history snapshots
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Create stripe_price_history table.
    """

    @property
    def migration_id(self) -> str:
        return '028_stripe_price_history'

    @property
    def description(self) -> str:
        return 'Add append-only Stripe price history snapshots'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('028_stripe_price_history.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("DROP TABLE IF EXISTS stripe_price_history CASCADE;")
        return True
