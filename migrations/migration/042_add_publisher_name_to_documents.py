from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add publisher_name column to the documents table.
    The field is optional (nullable) so existing records remain valid.
    """

    @property
    def migration_id(self) -> str:
        return '042_add_publisher_name_to_documents'

    @property
    def description(self) -> str:
        return 'Add optional publisher_name column to documents table'

    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        """
        script = self.read_sql_file('042_add_publisher_name_to_documents.sql')
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes)
        """
        cursor.execute("ALTER TABLE documents DROP COLUMN IF EXISTS publisher_name;")
        return True
