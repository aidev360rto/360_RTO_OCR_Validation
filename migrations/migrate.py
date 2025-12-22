"""
Database Migration Runner
Handles running SQL migrations and tracking executed migrations
"""
import os
import sys
import re
import logging
from datetime import datetime
from pathlib import Path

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
    """Handles database migrations"""
    
    def __init__(self):
        self.migrations_dir = Path(__file__).parent / 'sql'
        self.migrations_dir.mkdir(parents=True, exist_ok=True)
    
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
                # Create migrations table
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
    
    def get_migration_files(self):
        """Get all SQL migration files sorted by name"""
        sql_files = sorted(self.migrations_dir.glob('*.sql'))
        return [f for f in sql_files if f.is_file()]
    
    def parse_sql_file(self, file_path):
        """Parse SQL file and extract individual statements"""
        with open(file_path, 'r', encoding='utf-8') as f:
            content = f.read()
        
        # Remove SQL comments (-- style)
        lines = []
        for line in content.split('\n'):
            # Remove inline comments (everything after --)
            if '--' in line:
                comment_pos = line.find('--')
                # Check if -- is inside a string
                before_comment = line[:comment_pos]
                single_quotes = before_comment.count("'") - before_comment.count("\\'")
                double_quotes = before_comment.count('"') - before_comment.count('\\"')
                # Only remove comment if not inside a string
                if single_quotes % 2 == 0 and double_quotes % 2 == 0:
                    line = line[:comment_pos].rstrip()
            if line.strip():  # Only add non-empty lines
                lines.append(line)
        
        content = '\n'.join(lines)
        
        # Split by semicolons that are not inside strings
        statements = []
        current_stmt = []
        in_single_quote = False
        in_double_quote = False
        i = 0
        
        while i < len(content):
            char = content[i]
            next_char = content[i + 1] if i + 1 < len(content) else None
            
            # Handle escape sequences
            if char == '\\' and next_char:
                current_stmt.append(char + next_char)
                i += 2
                continue
            
            # Track string boundaries
            if char == "'" and not in_double_quote:
                in_single_quote = not in_single_quote
            elif char == '"' and not in_single_quote:
                in_double_quote = not in_double_quote
            
            # Split on semicolon if not inside a string
            if char == ';' and not in_single_quote and not in_double_quote:
                stmt = ''.join(current_stmt).strip()
                if stmt:
                    statements.append(stmt)
                current_stmt = []
            else:
                current_stmt.append(char)
            
            i += 1
        
        # Add any remaining statement
        if current_stmt:
            stmt = ''.join(current_stmt).strip()
            if stmt:
                statements.append(stmt)
        
        return statements
    
    def run_migration(self, conn, migration_file):
        """Run a single migration file"""
        migration_name = migration_file.name
        cursor = conn.cursor()
        
        try:
            logger.info(f"Running migration: {migration_name}")
            
            # Parse SQL file into statements
            statements = self.parse_sql_file(migration_file)
            
            if not statements:
                logger.warning(f"No SQL statements found in {migration_name}")
                return False
            
            # Execute each statement
            for i, statement in enumerate(statements, 1):
                if statement.strip():
                    try:
                        cursor.execute(statement)
                        logger.debug(f"  Executed statement {i}/{len(statements)}")
                    except Exception as e:
                        logger.error(f"Error executing statement {i} in {migration_name}: {str(e)}")
                        raise
            
            # Record migration as executed
            cursor.execute(
                "INSERT INTO schema_migrations (migration_name) VALUES (%s) ON CONFLICT (migration_name) DO NOTHING",
                (migration_name,)
            )
            
            conn.commit()
            logger.info(f"Successfully executed migration: {migration_name}")
            return True
            
        except Exception as e:
            conn.rollback()
            logger.error(f"Error running migration {migration_name}: {str(e)}")
            return False
        finally:
            cursor.close()
    
    def run_migrations(self, force=False):
        """Run all pending migrations"""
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
            
            # Filter pending migrations
            pending = [f for f in migration_files if f.name not in executed]
            
            if not pending:
                logger.info("No pending migrations to run")
                return True
            
            logger.info(f"Found {len(pending)} pending migrations")
            
            # Run pending migrations in order
            success_count = 0
            for migration_file in pending:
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
            return False
        finally:
            if conn:
                conn.close()
    
    def generate_migration(self, migration_name):
        """Generate a new migration file"""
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
        filename = f"{next_num:03d}_{migration_name}.sql"
        file_path = self.migrations_dir / filename
        
        if file_path.exists():
            logger.error(f"Migration file already exists: {filename}")
            return False
        
        # Write template to file
        template = f"""-- Migration: {filename}
-- Description: {migration_name.replace('_', ' ').title()}
-- Created: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}

-- Add your SQL statements here
-- Example:
-- CREATE TABLE IF NOT EXISTS example_table (
--     id SERIAL PRIMARY KEY,
--     name VARCHAR(255) NOT NULL,
--     created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
-- );

"""
        
        with open(file_path, 'w', encoding='utf-8') as f:
            f.write(template)
        
        logger.info(f"Created new migration file: {filename}")
        logger.info(f"Location: {file_path}")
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
            logger.info(f"Pending migrations: {len(migration_files) - len(executed)}")
            logger.info("\nMigration Details:")
            logger.info("-"*60)
            
            for migration_file in migration_files:
                status = "✓ EXECUTED" if migration_file.name in executed else "✗ PENDING"
                logger.info(f"{status:12} | {migration_file.name}")
            
            logger.info("="*60 + "\n")
            
            return True
            
        except Exception as e:
            logger.error(f"Error getting migration status: {str(e)}")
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
    generate_parser.add_argument('name', help='Migration name (e.g., add_new_column_to_users)')
    
    # Status command
    status_parser = subparsers.add_parser('status', help='Show migration status')
    
    args = parser.parse_args()
    
    runner = MigrationRunner()
    
    if args.command == 'run':
        success = runner.run_migrations(force=args.force)
        sys.exit(0 if success else 1)
    
    elif args.command == 'generate':
        success = runner.generate_migration(args.name)
        sys.exit(0 if success else 1)
    
    elif args.command == 'status':
        success = runner.status()
        sys.exit(0 if success else 1)
    
    else:
        parser.print_help()
        sys.exit(1)


if __name__ == '__main__':
    main()

