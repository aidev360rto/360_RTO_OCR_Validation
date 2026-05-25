"""
Database Migration Runner
Handles running Python migrations that use SQL files and tracking executed migrations
"""
import os
import sys
import re
import importlib.util
import logging
from datetime import datetime
from pathlib import Path
from typing import List, Dict, Any

# Add parent directory to path to allow imports when running from migrations directory
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

from utils.database import get_db_connection_direct
from utils.database_config import DatabaseConfig

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


class MigrationRunner:
    """Handles database migrations using Python migration files"""
    
    def __init__(self):
        self.migrations_base_dir = Path(__file__).parent
        self.migration_dir = self.migrations_base_dir / 'migration'
        self.sql_dir = self.migrations_base_dir / 'sql'
        
        self.migration_dir.mkdir(parents=True, exist_ok=True)
        self.sql_dir.mkdir(parents=True, exist_ok=True)
    
    def ensure_migrations_table(self, conn):
        """Ensure the schema_migrations table exists"""
        cursor = conn.cursor()
        try:
            # Check if table exists
            cursor.execute("""
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public'
                    AND table_name = 'schema_migrations'
                )
            """)
            table_exists = cursor.fetchone()[0]
            
            if not table_exists:
                migrations_sql = self.sql_dir / '000_create_migrations_table.sql'
                if migrations_sql.exists():
                    with open(migrations_sql, 'r', encoding='utf-8') as f:
                        sql_content = f.read()
                    
                    statements = self._parse_sql_statements(sql_content)
                    for statement in statements:
                        if statement.strip():
                            cursor.execute(statement)
                else:
                    cursor.execute("""
                        CREATE TABLE schema_migrations (
                            id SERIAL PRIMARY KEY,
                            migration_name VARCHAR(255) UNIQUE NOT NULL,
                            executed_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                        )
                    """)
                    cursor.execute("""
                        CREATE INDEX idx_schema_migrations_name 
                        ON schema_migrations(migration_name)
                    """)
                conn.commit()
                logger.info("Created schema_migrations table")
            
            return True
        except Exception as e:
            conn.rollback()
            logger.error(f"Error ensuring migrations table: {str(e)}")
            return False
        finally:
            cursor.close()
    
    def _parse_sql_statements(self, sql: str) -> List[str]:
        """
        Parse SQL string into individual statements
        Handles strings, comments, and semicolons properly
        """
        lines = []
        for line in sql.split('\n'):
            if '--' in line:
                comment_pos = line.find('--')
                before_comment = line[:comment_pos]
                single_quotes = before_comment.count("'") - before_comment.count("\\'")
                double_quotes = before_comment.count('"') - before_comment.count('\\"')
                if single_quotes % 2 == 0 and double_quotes % 2 == 0:
                    line = line[:comment_pos].rstrip()
            if line.strip():
                lines.append(line)
        
        content = '\n'.join(lines)
        
        statements = []
        current_stmt = []
        in_single_quote = False
        in_double_quote = False
        i = 0
        
        while i < len(content):
            char = content[i]
            next_char = content[i + 1] if i + 1 < len(content) else None
            
            if char == '\\' and next_char:
                current_stmt.append(char + next_char)
                i += 2
                continue
            
            if char == "'" and not in_double_quote:
                in_single_quote = not in_single_quote
            elif char == '"' and not in_single_quote:
                in_double_quote = not in_double_quote
            
            if char == ';' and not in_single_quote and not in_double_quote:
                stmt = ''.join(current_stmt).strip()
                if stmt:
                    statements.append(stmt)
                current_stmt = []
            else:
                current_stmt.append(char)
            
            i += 1
        
        if current_stmt:
            stmt = ''.join(current_stmt).strip()
            if stmt:
                statements.append(stmt)
        
        return statements
    
    def get_executed_migrations(self, conn):
        """Get list of executed migrations"""
        cursor = conn.cursor()
        try:
            cursor.execute("SELECT migration_name FROM schema_migrations ORDER BY id")
            return {row[0] for row in cursor.fetchall()}
        except Exception as e:
            logger.error(f"Error getting executed migrations: {str(e)}")
            return set()
        finally:
            cursor.close()
    
    def load_migration_class(self, migration_file: Path):
        """
        Dynamically load a migration class from a Python file
        
        Args:
            migration_file: Path to the migration Python file
            
        Returns:
            Migration class instance
        """
        try:
            module_name = f"migrations.migration.{migration_file.stem}"
            
            spec = importlib.util.spec_from_file_location(module_name, migration_file)
            if spec is None or spec.loader is None:
                raise ImportError(f"Could not load spec from {migration_file}")
            
            module = importlib.util.module_from_spec(spec)
            
            parent_dir = str(self.migrations_base_dir.parent)
            if parent_dir not in sys.path:
                sys.path.insert(0, parent_dir)
            
            try:
                spec.loader.exec_module(module)
            finally:
                if parent_dir in sys.path:
                    sys.path.remove(parent_dir)
            
            if not hasattr(module, 'Migration'):
                raise AttributeError(f"Module {module_name} does not have a Migration class")
            
            migration_class = module.Migration
            migration_instance = migration_class()
            
            return migration_instance
            
        except Exception as e:
            logger.error(f"Error loading migration from {migration_file}: {str(e)}")
            raise
    
    def get_migration_files(self) -> List[Path]:
        """
        Get all Python migration files sorted by name
        
        Returns:
            List of Path objects to migration Python files
        """
        migration_files = sorted(self.migration_dir.glob('*.py'))
        # Filter out __init__.py, base.py, and example/template files
        excluded_files = ['__init__.py', 'base.py', 'example_migration_template.py']
        migration_files = [
            f for f in migration_files 
            if f.name not in excluded_files and f.is_file()
        ]
        return migration_files
    
    def run_migration(self, conn, migration_file: Path):
        """
        Run a single migration file
        
        Args:
            conn: Database connection
            migration_file: Path to the migration Python file
            
        Returns:
            True if migration succeeded, False otherwise
        """
        cursor = conn.cursor()
        
        try:
            # Load the migration class
            migration = self.load_migration_class(migration_file)
            migration_id = migration.migration_id
            description = migration.description
            
            logger.info(f"Running migration: {migration_id} - {description}")
            
            # Execute the migration's up() method
            success = migration.up(cursor)
            
            if not success:
                logger.error(f"Migration {migration_id} returned False")
                return False
            
            # Record migration as executed
            cursor.execute(
                "INSERT INTO schema_migrations (migration_name) VALUES (%s) ON CONFLICT (migration_name) DO NOTHING",
                (migration_id,)
            )
            
            conn.commit()
            logger.info(f"Successfully executed migration: {migration_id}")
            return True
            
        except Exception as e:
            conn.rollback()
            logger.error(f"Error running migration {migration_file.name}: {str(e)}")
            import traceback
            logger.error(traceback.format_exc())
            return False
        finally:
            cursor.close()
    
    def run_migrations(self, force=False):
        """
        Run all pending migrations
        
        Args:
            force: If True, continue running migrations even if one fails
            
        Returns:
            True if all migrations succeeded, False otherwise
        """
        conn = None
        try:
            # Validate configuration
            is_valid, error_msg = DatabaseConfig.validate_config()
            if not is_valid:
                logger.error(f"Database configuration validation failed: {error_msg}")
                return False
            
            conn = get_db_connection_direct()
            
            # Ensure migrations table exists
            if not self.ensure_migrations_table(conn):
                return False
            
            # Get executed migrations
            executed = self.get_executed_migrations(conn)
            logger.info(f"Found {len(executed)} already executed migrations")
            
            # Get all migration files
            migration_files = self.get_migration_files()
            logger.info(f"Found {len(migration_files)} migration files")
            
            if not migration_files:
                logger.info("No migration files found")
                return True
            
            # Filter pending migrations
            pending = []
            for migration_file in migration_files:
                try:
                    migration = self.load_migration_class(migration_file)
                    migration_id = migration.migration_id
                    if migration_id not in executed:
                        pending.append((migration_file, migration_id))
                except Exception as e:
                    logger.warning(f"Could not load migration {migration_file.name}: {str(e)}")
                    if not force:
                        return False
            
            if not pending:
                logger.info("No pending migrations to run")
                return True
            
            logger.info(f"Found {len(pending)} pending migrations")
            
            # Run pending migrations in order
            success_count = 0
            for migration_file, migration_id in pending:
                if self.run_migration(conn, migration_file):
                    success_count += 1
                else:
                    if not force:
                        logger.error(f"Migration failed. Stopping execution.")
                        return False
            
            logger.info(f"Successfully executed {success_count}/{len(pending)} migrations")
            return True
            
        except Exception as e:
            logger.error(f"Error running migrations: {str(e)}")
            import traceback
            logger.error(traceback.format_exc())
            return False
        finally:
            if conn:
                conn.close()
    
    def generate_migration(self, migration_name: str, sql_filename: str = None):
        """
        Generate a new migration file
        
        Args:
            migration_name: Name for the migration (e.g., 'create_products_table')
            sql_filename: Optional SQL filename to reference (e.g., '003_create_products_table.sql')
            
        Returns:
            True if migration file created successfully
        """
        # Sanitize migration name
        migration_name = re.sub(r'[^a-zA-Z0-9_]', '_', migration_name)
        migration_name = migration_name.strip('_').lower()
        
        # Get next migration number
        migration_files = self.get_migration_files()
        if migration_files:
            # Extract numbers from existing migrations
            numbers = []
            for f in migration_files:
                match = re.match(r'^(\d+)', f.name)
                if match:
                    numbers.append(int(match.group(1)))
            next_num = max(numbers) + 1 if numbers else 1
        else:
            next_num = 1
        
        # Create migration file
        filename = f"{next_num:03d}_{migration_name}.py"
        file_path = self.migration_dir / filename
        
        if file_path.exists():
            logger.error(f"Migration file already exists: {filename}")
            return False
        
        if sql_filename is None:
            sql_filename = f"{next_num:03d}_{migration_name}.sql"
        
        template = f'''"""
Migration: {next_num:03d}_{migration_name}
Description: {migration_name.replace('_', ' ').title()}

Similar to TypeORM pattern:
    import {{ MigrationInterface, QueryRunner }} from "typeorm";
    import * as fs from 'fs';
    
    export class DbStructure201736741590152 implements MigrationInterface {{
        public async up(queryRunner: QueryRunner): Promise<void> {{
            const script = fs.readFileSync('src/database/sql-scripts/soc_coe_db_design_20.sql', 'utf-8');
            await queryRunner.query(script);
        }}
        public async down(queryRunner: QueryRunner): Promise<void> {{
        }}
    }}
"""
from .base import MigrationInterface


class Migration(MigrationInterface):
    """
    {migration_name.replace('_', ' ').title()}
    Similar to TypeORM's MigrationInterface pattern
    """
    
    @property
    def migration_id(self) -> str:
        return '{next_num:03d}_{migration_name}'
    
    @property
    def description(self) -> str:
        return '{migration_name.replace('_', ' ').title()}'
    
    def up(self, cursor) -> bool:
        """
        Execute the migration (apply changes)
        Similar to TypeORM's: await queryRunner.query(script)
        """
        # Read the SQL file (similar to fs.readFileSync)
        script = self.read_sql_file('{sql_filename}')
        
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
'''
        
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(template)
        
        logger.info(f"Created new migration file: {filename}")
        logger.info(f"Location: {file_path}")
        logger.info(f"Remember to create the SQL file: {self.sql_dir / sql_filename}")
        return True
    
    def status(self):
        """Show migration status"""
        conn = None
        try:
            is_valid, error_msg = DatabaseConfig.validate_config()
            if not is_valid:
                logger.error(f"Database configuration validation failed: {error_msg}")
                return False
            
            conn = get_db_connection_direct()
            
            # Ensure migrations table exists
            self.ensure_migrations_table(conn)
            
            # Get executed migrations
            executed = self.get_executed_migrations(conn)
            
            # Get all migration files
            migration_files = self.get_migration_files()
            
            logger.info("\n" + "="*60)
            logger.info("Migration Status")
            logger.info("="*60)
            logger.info(f"Total migration files: {len(migration_files)}")
            logger.info(f"Executed migrations: {len(executed)}")
            
            migration_details = []
            for migration_file in migration_files:
                try:
                    migration = self.load_migration_class(migration_file)
                    migration_id = migration.migration_id
                    description = migration.description
                    status = "✓ EXECUTED" if migration_id in executed else "✗ PENDING"
                    migration_details.append((status, migration_id, description))
                except Exception as e:
                    migration_details.append(("✗ ERROR", migration_file.name, f"Error loading: {str(e)}"))
            
            logger.info(f"Pending migrations: {len([m for m in migration_details if m[0] == '✗ PENDING'])}")
            logger.info("\nMigration Details:")
            logger.info("-"*60)
            
            for status, migration_id, description in migration_details:
                logger.info(f"{status:12} | {migration_id:35} | {description}")
            
            logger.info("="*60 + "\n")
            
            return True
            
        except Exception as e:
            logger.error(f"Error getting migration status: {str(e)}")
            import traceback
            logger.error(traceback.format_exc())
            return False
        finally:
            if conn:
                conn.close()


def main():
    """Main function for CLI"""
    import argparse
    
    parser = argparse.ArgumentParser(description='Database Migration Tool')
    subparsers = parser.add_subparsers(dest='command', help='Available commands')
    
    # Run migrations command
    run_parser = subparsers.add_parser('run', help='Run pending migrations')
    run_parser.add_argument(
        '--force',
        action='store_true',
        help='Continue running migrations even if one fails'
    )
    
    # Generate migration command
    generate_parser = subparsers.add_parser('generate', help='Generate a new migration file')
    generate_parser.add_argument('name', help='Migration name (e.g., create_products_table)')
    generate_parser.add_argument(
        '--sql-file',
        dest='sql_file',
        help='SQL filename to reference (e.g., 003_create_products_table.sql). If not provided, will be auto-generated.'
    )
    
    # Status command
    status_parser = subparsers.add_parser('status', help='Show migration status')
    
    args = parser.parse_args()
    
    runner = MigrationRunner()
    
    if args.command == 'run':
        success = runner.run_migrations(force=args.force)
        sys.exit(0 if success else 1)
    
    elif args.command == 'generate':
        success = runner.generate_migration(args.name, args.sql_file)
        sys.exit(0 if success else 1)
    
    elif args.command == 'status':
        success = runner.status()
        sys.exit(0 if success else 1)
    
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == '__main__':
    main()

