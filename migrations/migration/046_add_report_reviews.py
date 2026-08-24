"""
Migration: 046_add_report_reviews
Description: Add report_reviews table and review tracking fields to zoho_sync_logs
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '046_add_report_reviews'

    @property
    def description(self) -> str:
        return 'Add report_reviews table and review tracking fields to zoho_sync_logs'

    def up(self, cursor) -> bool:
        script = self.read_sql_file('046_add_report_reviews.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        cursor.execute("DROP TABLE IF EXISTS report_reviews CASCADE;")
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS latest_rating;")
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS latest_review_text;")
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS average_rating;")
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS total_reviews_count;")
        return True
