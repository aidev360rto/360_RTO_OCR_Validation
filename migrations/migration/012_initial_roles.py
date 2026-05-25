"""
Migration: 012_initial_roles
Description: Setup Initial Roles (user, moderator, super_admin)

Similar to TypeORM pattern:
    import { MigrationInterface, QueryRunner } from "typeorm";
    import * as fs from 'fs';
    
    export class InitialRolesMigration implements MigrationInterface {
        public async up(queryRunner: QueryRunner): Promise<void> {
            const script = fs.readFileSync('src/database/sql-scripts/012_initial_roles.sql', 'utf-8');
            await queryRunner.query(script);
        }
        public async down(queryRunner: QueryRunner): Promise<void> {
        }
    }
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Setup Initial Roles
    Similar to TypeORM's MigrationInterface pattern
    """
    
    @property
    def migration_id(self) -> str:
        return '012_initial_roles'
    
    @property
    def description(self) -> str:
        return 'Setup initial roles (user, moderator, super_admin)'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        # Read the SQL file (similar to fs.readFileSync)
        script = self.read_sql_file('012_initial_roles.sql')
        
        # Execute the SQL script (similar to queryRunner.query(script))
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes)
        """
        # Optional: We could delete the roles, but usually roles are permanent once established.
        # cursor.execute("DELETE FROM roles WHERE name IN ('user', 'moderator', 'super_admin');")
        return True
