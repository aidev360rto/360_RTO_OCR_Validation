"""
Migration: 026_add_zoho_sync_log_fields
Description: Add organization and lead_stage columns to zoho_sync_logs
Author: Antigravity
Created: 2026-04-10
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add organization and lead_stage columns to zoho_sync_logs
    """
    
    @property
    def migration_id(self) -> str:
        return '026_add_zoho_sync_log_fields'
    
    @property
    def description(self) -> str:
        return 'Add organization and lead_stage columns to zoho_sync_logs'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration: add columns to sync logs.
        """
        # Read the SQL file
        script = self.read_sql_file('026_add_zoho_sync_log_fields.sql')
        
        # Execute the SQL script
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback: drop the columns.
        """
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS organization CASCADE;")
        cursor.execute("ALTER TABLE zoho_sync_logs DROP COLUMN IF EXISTS lead_stage CASCADE;")
        return True
