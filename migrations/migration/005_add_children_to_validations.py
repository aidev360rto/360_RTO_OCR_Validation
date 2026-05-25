"""
Migration: 005_add_children_to_validations
Description: Add children column to knowledge_evidence_validation and assessment_conditions_validation tables

Similar to TypeORM pattern:
    import { MigrationInterface, QueryRunner } from "typeorm";
    import * as fs from 'fs';
    
    export class AddChildrenToValidations implements MigrationInterface {
        public async up(queryRunner: QueryRunner): Promise<void> {
            const script = fs.readFileSync('migrations/sql/005_add_children_to_agent_tables.sql', 'utf-8');
            await queryRunner.query(script);
        }
        public async down(queryRunner: QueryRunner): Promise<void> {
            // Revert changes
        }
    }
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    Add children column to agent validation tables
    Enables hierarchical/nested validation data support (main points, sub-points, sub-sub-points)
    """
    
    @property
    def migration_id(self) -> str:
        return '005_add_children_to_validations'
    
    @property
    def description(self) -> str:
        return 'Add children column to knowledge_evidence_validation and assessment_conditions_validation tables'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Adds JSONB children columns and indexes to support hierarchical data
        """
        # Read the SQL file
        script = self.read_sql_file('005_add_children_to_agent_tables.sql')
        
        # Execute the SQL script
        self.query(cursor, script)
        
        return True
    
    def down(self, cursor) -> bool:
        """
        Rollback the migration (revert changes)
        Drops children columns and related indexes
        """
        try:
            # Drop indexes
            self.query(cursor, "DROP INDEX IF EXISTS idx_ke_validation_children_gin;")
            self.query(cursor, "DROP INDEX IF EXISTS idx_ac_validation_children_gin;")
            
            # Drop columns
            self.query(cursor, "ALTER TABLE knowledge_evidence_validation DROP COLUMN IF EXISTS children;")
            self.query(cursor, "ALTER TABLE assessment_conditions_validation DROP COLUMN IF EXISTS children;")
            
            return True
        except Exception as e:
            print(f"Error rolling back migration 005: {e}")
            return False
