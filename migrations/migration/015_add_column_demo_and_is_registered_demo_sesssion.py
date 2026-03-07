from .base import MigrationInterface


class Migration(MigrationInterface):
    @property
    def migration_id(self) -> str:
        return '015_add_demo_and_registered_to_users'
    
    @property
    def description(self) -> str:
        return 'Add Column Demo And Is Registered Demo Sesssion'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        # Read the SQL file (similar to fs.readFileSync)
        script = self.read_sql_file('015_add_demo_and_registered_to_users.sql')
        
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
