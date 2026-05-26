"""
Migration: 039_add_demo_counter_to_demo_sessions
Description: Add demo counter column to demo_sessions.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '039_add_demo_counter_to_demo_sessions'

    @property
    def description(self) -> str:
        return 'Add demo counter column to demo_sessions'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('039_add_demo_counter_to_demo_sessions.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("DROP INDEX IF EXISTS idx_demo_sessions_email_demo_counter;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS demo_counter;")
        return True
