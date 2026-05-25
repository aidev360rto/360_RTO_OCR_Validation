"""
Migration 020: Add column to track subscription credits used in current cycle

This column helps track how many subscription credits have been used in the 
current billing cycle, making it easier to calculate upgrade credits and 
for reporting purposes.
"""

from sqlalchemy import text
from migrations.migration.base import BaseMigration

class Migration(BaseMigration):
    """
    Add subscription_credits_used_in_cycle column to credit_wallet table
    """
    
    @property
    def migration_id(self) -> str:
        return '020_track_subscription_credits_used'
    
    @property
    def description(self) -> str:
        return 'Track subscription credits used in current cycle'
    def up(self, cursor) -> bool:
        script = self.read_sql_file('020_track_subscription_credits_used.sql')
        self.query(cursor, script)
        return True
    
    def down(self, cursor) -> bool:
        # Tables can be dropped if needed, but per requirements we keep them functional
        # Typically we don't drop in production refactors immediately
        return True
