
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Payment Transactions Schema
    Similar to TypeORM's MigrationInterface pattern
    """

    @property
    def migration_id(self) -> str:
        return "018_payment_transactions"

    @property
    def description(self) -> str:
        return "Add payment_transactions table for full payment lifecycle tracking"

    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes).
        Reads and runs migrations/sql/018_payment_transactions.sql
        """
        script = self.read_sql_file("018_payment_transactions.sql")
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback: drops payment_transactions table and its indexes.
        """
        cursor.execute("DROP TABLE IF EXISTS payment_transactions;")
        return True
