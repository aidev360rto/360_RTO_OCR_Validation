"""
Migration: 000_create_migrations_table
Description: Create migrations tracking table to track which migrations have been executed

Similar to TypeORM pattern:
    public async up(queryRunner: QueryRunner): Promise<void> {{
        const script = fs.readFileSync('src/database/sql-scripts/000_create_migrations_table.sql', 'utf-8');
        await queryRunner.query(script);
    }}
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Create schema_migrations table"""
    
    @property
    def migration_id(self) -> str:
        return '000_create_migrations_table'
    
    @property
    def description(self) -> str:
        return 'Create migrations tracking table'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        script = self.read_sql_file('000_create_migrations_table.sql')
        
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """Rollback the migration"""
        cursor.execute("DROP TABLE IF EXISTS schema_migrations;")
        return True

