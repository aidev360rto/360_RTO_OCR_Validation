"""
Migration: 045_add_is_promo_user
Description: Add is_promo_user boolean flag to users, demo_sessions, and zoho_sync_logs tables.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '045_add_is_promo_user'

    @property
    def description(self) -> str:
        return 'Add is_promo_user boolean flag to users, demo_sessions, and zoho_sync_logs tables'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('045_add_is_promo_user.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS is_promo_user;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS is_promo_user;")
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS is_promo_user;")
        return True
