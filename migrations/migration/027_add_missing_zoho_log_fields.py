"""
Migration: 027_add_missing_zoho_log_fields
Description: Add missing total_subscription_credits_purchased column
Author: Antigravity
Created: 2026-04-13
"""
from .base import MigrationInterface

class Migration(MigrationInterface):
    """
    Add missing total_subscription_credits_purchased column to zoho_sync_logs
    """
    
    @property
    def migration_id(self) -> str:
        return '027_add_missing_zoho_log_fields'
    
    @property
    def description(self) -> str:
        return 'Add missing total_subscription_credits_purchased column to zoho_sync_logs'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration: add columns to sync logs.
        """
        script = self.read_sql_file('027_add_missing_zoho_log_fields.sql')
        self.query(cursor, script)
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback: drop the column.
        """
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS total_subscription_credits_purchased CASCADE;")
        return True
