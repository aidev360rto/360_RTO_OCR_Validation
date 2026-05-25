"""
Migration: 001_create_users_table
Description: Create users table for authentication and user management

Similar to TypeORM pattern:
    public async up(queryRunner: QueryRunner): Promise<void> {{
        const script = fs.readFileSync('src/database/sql-scripts/001_create_users_table.sql', 'utf-8');
        await queryRunner.query(script);
    }}
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Create users table"""
    
    @property
    def migration_id(self) -> str:
        return '001_create_users_table'
    
    @property
    def description(self) -> str:
        return 'Create users table'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        script = self.read_sql_file('001_create_users_table.sql')
        
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """Rollback the migration"""
        cursor.execute("DROP TABLE IF EXISTS users;")
        return True

