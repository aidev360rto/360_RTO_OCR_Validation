"""
Migration: 036_add_converted_status_to_demo_sessions
Description: Add 'converted' status to demo_sessions status check constraint
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add 'converted' to demo_sessions status check constraint.
    The app sets status='converted' when a demo user registers,
    but the original CHECK constraint did not include this value.
    """

    @property
    def migration_id(self) -> str:
        return '036_add_converted_status_to_demo_sessions'

    @property
    def description(self) -> str:
        return "Add 'converted' status to demo_sessions status check constraint"

    def up(self, cursor) -> bool:
        """
        Drop the old check constraint and recreate it with 'converted' included.
        """
        script = self.read_sql_file('036_add_converted_status_to_demo_sessions.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback: restore the original constraint without 'converted'.
        """
        cursor.execute(
            "ALTER TABLE demo_sessions DROP CONSTRAINT IF EXISTS demo_sessions_status_check;"
        )
        cursor.execute(
            "ALTER TABLE demo_sessions ADD CONSTRAINT demo_sessions_status_check "
            "CHECK (status IN ('created', 'demo_processing', 'demo_done', 'upgraded', "
            "'full_processing', 'completed', 'failed', 'expired'));"
        )
        return True
