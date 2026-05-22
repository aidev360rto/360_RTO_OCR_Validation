"""
Migration 036: Allow lead-only demo sessions.
"""

from .base import MigrationInterface


class Migration(MigrationInterface):
    """Allow demo_sessions rows to exist before files are uploaded."""

    @property
    def migration_id(self) -> str:
        return '036_allow_lead_only_demo_sessions'

    @property
    def description(self) -> str:
        return 'Allow lead-only demo sessions before file upload'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('036_allow_lead_only_demo_sessions.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("ALTER TABLE demo_sessions ALTER COLUMN trainer_guide_path SET NOT NULL;")
        return True
