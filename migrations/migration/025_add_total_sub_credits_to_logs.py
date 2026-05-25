"""
Migration: 025_add_total_sub_credits_to_logs
Description: Add total_subscription_credits_purchased to zoho_sync_logs
Author: Antigravity
Created: 2026-04-09
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add total_subscription_credits_purchased to zoho_sync_logs
    """
    
    @property
    def migration_id(self) -> str:
        return '025_add_total_sub_credits_to_logs'
    
    @property
    def description(self) -> str:
        return 'Add total_subscription_credits_purchased to zoho_sync_logs'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration: add internal tracking column to sync logs.
        """
        # Read the SQL file
        script = self.read_sql_file('025_add_total_sub_credits_to_logs.sql')
        
        # Execute the SQL script
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback: drop the column.
        """
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS total_subscription_credits_purchased CASCADE;")
        return True
