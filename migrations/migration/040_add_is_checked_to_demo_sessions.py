"""
Migration: 040_add_is_checked_to_demo_sessions
Description: Add admin checked flag to demo sessions.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '040_add_is_checked_to_demo_sessions'

    @property
    def description(self) -> str:
        return 'Add admin checked flag to demo sessions'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('040_add_is_checked_to_demo_sessions.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("DROP INDEX IF EXISTS idx_demo_sessions_is_checked;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS is_checked;")
        return True
