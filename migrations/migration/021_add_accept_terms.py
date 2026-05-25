"""
Migration 021: Add accept_terms column to users and demo_sessions tables
"""

from migrations.migration.base import BaseMigration

class Migration(BaseMigration):
    """
    Add accept_terms column to users and demo_sessions tables
    """
    
    @property
    def migration_id(self) -> str:
        return '021_add_accept_terms'
    
    @property
    def description(self) -> str:
        return 'Add accept_terms checkbox status to users and demo_sessions tables'
    
    def up(self, cursor) -> bool:
        script = self.read_sql_file('021_add_accept_terms.sql')
        self.query(cursor, script)
        return True
    
    def down(self, cursor) -> bool:
        return True
