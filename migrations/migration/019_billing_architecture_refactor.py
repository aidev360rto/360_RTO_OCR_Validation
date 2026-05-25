from .base import MigrationInterface

class Migration(MigrationInterface):
    """
    Production-Grade Billing Architecture Refactor
    """
    
    @property
    def migration_id(self) -> str:
        return '019_billing_architecture_refactor'
    
    @property
    def description(self) -> str:
        return 'Refactor billing architecture: subscriptions table, ledger enhancements, and payment idempotency'
    
    def up(self, cursor) -> bool:
        script = self.read_sql_file('019_billing_architecture_refactor.sql')
        self.query(cursor, script)
        return True
    
    def down(self, cursor) -> bool:
        # Tables can be dropped if needed, but per requirements we keep them functional
        # Typically we don't drop in production refactors immediately
        return True
