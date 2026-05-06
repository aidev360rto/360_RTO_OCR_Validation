"""
Migration: 029_password_reset_tokens
Description: Add one-time password reset tokens
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Add one-time password reset tokens"""

    @property
    def migration_id(self) -> str:
        return '029_password_reset_tokens'

    @property
    def description(self) -> str:
        return 'Add one-time password reset tokens'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('029_password_reset_tokens.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("DROP TABLE IF EXISTS password_reset_tokens;")
        return True
