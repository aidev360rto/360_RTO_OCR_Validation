"""
Migration: 004_cv_and_mapping_agent
Description: Create compliance_validation and mapping_agent tables
"""

from .base import MigrationInterface


class Migration(MigrationInterface):
    """Create CV validation and mapping agent tables"""

    @property
    def migration_id(self) -> str:
        return "004_cv_&_mapping_agent"

    @property
    def description(self) -> str:
        return "Create compliance validation and mapping agent tables"

    def up(self, cursor) -> bool:
        """
        Apply migration
        Similar to TypeORM:
            await queryRunner.query(script)
        """
        script = self.read_sql_file("004_cv_&_mapping_agent.sql")
        self.query(cursor, script)
        return True

    def down(self, cursor) -> bool:
        """Rollback migration"""
        cursor.execute("DROP TABLE IF EXISTS mapping_agent;")
        cursor.execute("DROP TABLE IF EXISTS compliance_validation;")
        return True
