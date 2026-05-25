"""
Migration: 010_add_super_admin_role
Description: Add super_admin role to the roles table

Similar to TypeORM pattern:
    import { MigrationInterface, QueryRunner } from "typeorm";
    import * as fs from 'fs';
    
    export class AddSuperAdminRole implements MigrationInterface {
        public async up(queryRunner: QueryRunner): Promise<void> {
            const script = fs.readFileSync('src/database/sql-scripts/010_add_super_admin_role.sql', 'utf-8');
            await queryRunner.query(script);
        }
        public async down(queryRunner: QueryRunner): Promise<void> {
        }
    }
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add super_admin role
    Similar to TypeORM's MigrationInterface pattern
    """
    
    @property
    def migration_id(self) -> str:
        return '010_add_super_admin_role'
    
    @property
    def description(self) -> str:
        return 'Add super_admin role'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        script = self.read_sql_file('010_add_super_admin_role.sql')

        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes)
        Optional - implement if you need rollback functionality
        """
        return True
