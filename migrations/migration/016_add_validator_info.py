from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add validator_info and uoc_extraction columns
    Similar to TypeORM's MigrationInterface pattern
    """
    
    @property
    def migration_id(self) -> str:
        return '016_add_validator_info'
    
    @property
    def description(self) -> str:
        return 'Add validator_info and uoc_extraction'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        # Read the SQL file (similar to fs.readFileSync)
        script = self.read_sql_file('016_add_validator_info.sql')
        
        # Execute the SQL script (similar to queryRunner.query(script))
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes)
        Optional - implement if you need rollback functionality
        """
        # Implement rollback logic here if needed
        # Example:
        # cursor.execute("DROP TABLE IF EXISTS table_name;")
        return True
