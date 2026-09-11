from sqlalchemy import true
from sqlalchemy.engine import URL
import os
from dotenv import load_dotenv

load_dotenv(override=True)


class DatabaseConfig:
    """Database configuration class for PostgreSQL connection"""
    
    # Database connection parameters
    DB_HOST = os.getenv('DB_HOST', 'localhost')
    DB_PORT = os.getenv('DB_PORT', '5432')
    DB_NAME = os.getenv('DB_NAME', 'rto_ocr_validation-1')
    DB_USER = os.getenv('DB_USER', 'postgres')
    DB_PASSWORD = os.getenv('DB_PASSWORD', 'postgres')
    
    # Connection pool settings
    DB_POOL_MIN_CONN = int(os.getenv('DB_POOL_MIN_CONN', '100'))
    DB_POOL_MAX_CONN = int(os.getenv('DB_POOL_MAX_CONN', '300'))
    
    # Connection timeout settings (in seconds)
    DB_CONNECT_TIMEOUT = int(os.getenv('DB_CONNECT_TIMEOUT', '10'))
    
    @classmethod
    def get_connection_string(cls):
        """
        Returns PostgreSQL connection string (for psycopg2 raw usage)
        """
        return (
            f"host={cls.DB_HOST} "
            f"port={cls.DB_PORT} "
            f"dbname={cls.DB_NAME} "
            f"user={cls.DB_USER} "
            f"password={cls.DB_PASSWORD}"
        )
    
    @classmethod
    def get_connection_url(cls):
        """
        Returns PostgreSQL connection URL using SQLAlchemy URL object
        (Safe for special characters in password)
        """
        return URL.create(
            drivername="postgresql+psycopg2",
            username=cls.DB_USER,
            password=cls.DB_PASSWORD,
            host=cls.DB_HOST,
            port=int(cls.DB_PORT),
            database=cls.DB_NAME,
        )
    
    @classmethod
    def validate_config(cls):
        """
        Validates that all required database configuration is present
        
        Returns:
            tuple: (bool, str) - (is_valid, error_message)
        """
        required_vars = {
            'DB_HOST': cls.DB_HOST,
            'DB_NAME': cls.DB_NAME,
            'DB_USER': cls.DB_USER,
            'DB_PASSWORD': cls.DB_PASSWORD
        }
        
        missing = [key for key, value in required_vars.items() if not value]
        
        if missing:
            return False, f"Missing required database configuration: {', '.join(missing)}"
        
        try:
            int(cls.DB_PORT)
        except ValueError:
            return False, f"Invalid DB_PORT: {cls.DB_PORT}"
        
        return True, "Configuration is valid"

