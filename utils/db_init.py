"""
Database Initialization Script
Creates database tables and initial schema if they don't exist
"""
import os
import sys
import logging

# Add parent directory to path to allow imports when running from utils directory
current_dir = os.path.dirname(os.path.abspath(__file__))
parent_dir = os.path.dirname(current_dir)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)

from utils.database import get_db_connection_direct, test_connection
from utils.database_config import DatabaseConfig

logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


def create_tables():
    """
    Create database tables if they don't exist
    Modify this function to create tables specific to your application
    """
    conn = None
    try:
        # Validate configuration first
        is_valid, error_msg = DatabaseConfig.validate_config()
        if not is_valid:
            logger.error(f"Database configuration validation failed: {error_msg}")
            logger.info("Please set the following environment variables:")
            logger.info("  - DB_HOST (default: localhost)")
            logger.info("  - DB_PORT (default: 5432)")
            logger.info("  - DB_NAME (default: rto-oct-validation-1)")
            logger.info("  - DB_USER (default: postgres)")
            logger.info("  - DB_PASSWORD (required)")
            return False
        
        conn = get_db_connection_direct()
        cursor = conn.cursor()
        
        # Create tables
        tables_sql = [
            """
            CREATE TABLE IF NOT EXISTS users (
                id SERIAL PRIMARY KEY,
                email VARCHAR(255) UNIQUE NOT NULL,
                password VARCHAR(255) NOT NULL,
                first_name VARCHAR(100),
                last_name VARCHAR(100),
                status VARCHAR(50) DEFAULT 'active',
                role VARCHAR(50) DEFAULT 'user',
                created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        ]
        
        # Create indexes for better performance
        indexes_sql = [
            "CREATE INDEX IF NOT EXISTS idx_users_email ON users(email)"
        ]
        
        # Execute table creation
        logger.info("Creating database tables...")
        for table_sql in tables_sql:
            cursor.execute(table_sql)
            logger.info("Table created/verified successfully")
        
        # Execute index creation
        logger.info("Creating database indexes...")
        for index_sql in indexes_sql:
            cursor.execute(index_sql)
        
        conn.commit()
        logger.info("Database tables and indexes created successfully!")
        
        # Verify tables were created
        cursor.execute("""
            SELECT table_name 
            FROM information_schema.tables 
            WHERE table_schema = 'public'
            ORDER BY table_name
        """)
        tables = cursor.fetchall()
        logger.info(f"Tables in database: {[table[0] for table in tables]}")
        
        cursor.close()
        return True
        
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Error creating database tables: {str(e)}")
        return False
    finally:
        if conn:
            conn.close()


def drop_tables():
    """
    Drop all tables (use with caution - this will delete all data!)
    """
    conn = None
    try:
        conn = get_db_connection_direct()
        cursor = conn.cursor()
        
        # Drop tables
        tables = [
            'users'
        ]
        
        logger.warning("Dropping all tables...")
        for table in tables:
            cursor.execute(f"DROP TABLE IF EXISTS {table} CASCADE")
            logger.info(f"Dropped table: {table}")
        
        conn.commit()
        logger.info("All tables dropped successfully!")
        cursor.close()
        
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Error dropping tables: {str(e)}")
    finally:
        if conn:
            conn.close()


def main():
    """
    Main function to initialize database
    """
    import argparse
    
    parser = argparse.ArgumentParser(description='Initialize PostgreSQL database')
    parser.add_argument(
        '--drop',
        action='store_true',
        help='Drop all tables before creating (WARNING: This will delete all data!)'
    )
    parser.add_argument(
        '--test',
        action='store_true',
        help='Test database connection only'
    )
    
    args = parser.parse_args()
    
    if args.test:
        logger.info("Testing database connection...")
        if test_connection():
            logger.info("Database connection test: PASSED")
            sys.exit(0)
        else:
            logger.error("Database connection test: FAILED")
            sys.exit(1)
    
    if args.drop:
        response = input("Are you sure you want to drop all tables? This will delete all data! (yes/no): ")
        if response.lower() == 'yes':
            drop_tables()
        else:
            logger.info("Operation cancelled")
            sys.exit(0)
    
    logger.info("Initializing database...")
    logger.info(f"Connecting to database: {DatabaseConfig.DB_NAME} on {DatabaseConfig.DB_HOST}:{DatabaseConfig.DB_PORT}")
    
    if create_tables():
        logger.info("Database initialization completed successfully!")
        sys.exit(0)
    else:
        logger.error("Database initialization failed!")
        sys.exit(1)


if __name__ == '__main__':
    main()

