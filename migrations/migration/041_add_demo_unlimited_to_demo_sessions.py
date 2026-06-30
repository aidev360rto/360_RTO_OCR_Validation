"""
Migration: 041_add_demo_unlimited_to_demo_sessions
Description: Add demo_unlimited flag to demo sessions.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '041_add_demo_unlimited_to_demo_sessions'

    @property
    def description(self) -> str:
        return 'Add demo_unlimited flag to demo sessions'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('041_add_demo_unlimited_to_demo_sessions.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS demo_unlimited;")
        return True
