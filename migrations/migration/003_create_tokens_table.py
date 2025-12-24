"""
Migration: 003_create_tokens_table
Description: Create tokens table for access tokens and refresh tokens with database integration

Similar to TypeORM pattern:
    public async up(queryRunner: QueryRunner): Promise<void> {
        const script = fs.readFileSync('src/database/sql-scripts/003_create_tokens_table.sql', 'utf-8');
        await queryRunner.query(script);
    }
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """Create tokens table for token-based authentication"""
    
    @property
    def migration_id(self) -> str:
        return '003_create_tokens_table'
    
    @property
    def description(self) -> str:
        return 'Create tokens table for access and refresh tokens'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        script = self.read_sql_file('003_create_tokens_table.sql')
        
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """Rollback the migration"""
        cursor.execute("DROP TRIGGER IF EXISTS trigger_update_user_tokens_updated_at ON user_tokens;")
        cursor.execute("DROP FUNCTION IF EXISTS update_user_tokens_updated_at();")
        cursor.execute("DROP TABLE IF EXISTS user_tokens;")
        return True

