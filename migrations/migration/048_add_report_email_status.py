"""
Migration: 048_add_report_email_status
Description: Add report email delivery tracking columns (is_email_sent, email_status, email_sent_at, email_error) to demo_sessions, processing_runs, and validation_jobs tables.
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '048_add_report_email_status'

    @property
    def description(self) -> str:
        return 'Add report email delivery tracking columns to demo_sessions, processing_runs, and validation_jobs'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('048_add_report_email_status.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        for table in ('demo_sessions', 'processing_runs', 'validation_jobs'):
            cursor.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS is_email_sent;")
            cursor.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS email_status;")
            cursor.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS email_sent_at;")
            cursor.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS email_error;")
        return True
