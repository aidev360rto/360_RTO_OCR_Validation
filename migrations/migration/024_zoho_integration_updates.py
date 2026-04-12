"""
Migration: 024_zoho_integration_updates
Description: Consolidated Zoho integration updates (formerly 024, 025, 028)
Author: Antigravity
Created: 2026-04-09
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Consolidated Zoho Integration Updates
    Includes Table and Column changes for Zoology integration.
    """
    
    @property
    def migration_id(self) -> str:
        return '024_zoho_integration_updates'
    
    @property
    def description(self) -> str:
        return 'Consolidated Zoho integration updates'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration: add columns and create tables.
        """
        # Read the SQL file
        script = self.read_sql_file('024_zoho_integration_updates.sql')
        
        # Execute the SQL script
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback: drop columns and tables.
        """
        cursor.execute("DROP TABLE IF EXISTS zoho_sync_logs CASCADE;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS zoho_record_id CASCADE;")
        cursor.execute("ALTER TABLE users DROP COLUMN IF EXISTS zoho_contact_id CASCADE;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS zoho_record_id CASCADE;")
        cursor.execute("ALTER TABLE demo_sessions DROP COLUMN IF EXISTS zoho_contact_id CASCADE;")
        return True
