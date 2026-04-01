"""
Migration: 023_drop_raw_response
Description: Drop redundant raw_response column from agent_executions
Reason: Data is now stored in structured agent-specific tables
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Drop Raw Response
    Standardized migration for removing the redundant raw_response column.
    """
    
    @property
    def migration_id(self) -> str:
        return '023_drop_raw_response'
    
    @property
    def description(self) -> str:
        return 'Drop Redundant Raw Response Column'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration: drop the column IF IT EXISTS.
        """
        # Read the SQL file
        script = self.read_sql_file('023_drop_raw_response.sql')
        
        # Execute the SQL script
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback is not strictly necessary for dropping a redundant column, 
        but we keep the interface consistent.
        """
        return True
