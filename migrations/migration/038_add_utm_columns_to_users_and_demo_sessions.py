"""
Migration: 038_add_utm_columns_to_users_and_demo_sessions
Description: Add UTM attribution columns to users and demo_sessions.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '038_add_utm_columns_to_users_and_demo_sessions'

    @property
    def description(self) -> str:
        return 'Add UTM attribution columns to users and demo_sessions'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('038_add_utm_columns_to_users_and_demo_sessions.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS utm_source;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS utm_medium;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS utm_campaign;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS utm_content;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS utm_term;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS utm_source;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS utm_medium;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS utm_campaign;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS utm_content;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS utm_term;")
        return True
