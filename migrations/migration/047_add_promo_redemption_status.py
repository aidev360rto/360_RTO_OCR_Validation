"""
Migration: 047_add_promo_redemption_status
Description: Add promo_redemption_status column to zoho_sync_logs table.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '047_add_promo_redemption_status'

    @property
    def description(self) -> str:
        return 'Add promo_redemption_status column to zoho_sync_logs table'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('047_add_promo_redemption_status.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS promo_redemption_status;")
        return True
