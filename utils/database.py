"""
Database Connection Module
Provides PostgreSQL database connection and utility functions
"""
import psycopg2
import psycopg2.pool
import logging
from contextlib import contextmanager
from typing import Optional, Dict, Any, List, Tuple
from utils.database_config import DatabaseConfig
import uuid

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Threaded connection pool
_connection_pool: Optional[psycopg2.pool.ThreadedConnectionPool] = None


def _adapt_params(params: Optional[tuple]) -> Optional[tuple]:
    """Convert parameters that psycopg2 can't adapt (e.g., uuid.UUID) into adapted forms.

    Accepts a single param (UUID) or an iterable of params. Returns None when params is None.
    """
    if params is None:
        return None
    if isinstance(params, uuid.UUID):
        return (str(params),)
    if not isinstance(params, (list, tuple)):
        return (params,)

    adapted: List[Any] = []
    for p in params:
        if isinstance(p, uuid.UUID):
            adapted.append(str(p))
        else:
            adapted.append(p)
    return tuple(adapted)


def init_db_pool():
    """
    Initialize the database connection pool
    
    Returns:
        bool: True if pool initialized successfully, False otherwise
    """
    global _connection_pool
    
    try:
        is_valid, error_msg = DatabaseConfig.validate_config()
        if not is_valid:
            logger.error(f"Database configuration validation failed: {error_msg}")
            return False
        
        _connection_pool = psycopg2.pool.ThreadedConnectionPool(
            minconn=DatabaseConfig.DB_POOL_MIN_CONN,
            maxconn=DatabaseConfig.DB_POOL_MAX_CONN,
            host=DatabaseConfig.DB_HOST,
            port=DatabaseConfig.DB_PORT,
            database=DatabaseConfig.DB_NAME,
            user=DatabaseConfig.DB_USER,
            password=DatabaseConfig.DB_PASSWORD,
            connect_timeout=DatabaseConfig.DB_CONNECT_TIMEOUT
        )
        
        logger.info("Database connection pool initialized successfully")
        return True
        
    except Exception as e:
        logger.error(f"Failed to initialize database connection pool: {str(e)}")
        _connection_pool = None
        return False


def get_db_pool():
    """
    Get the database connection pool
    
    Returns:
        psycopg2.pool.ThreadedConnectionPool: Connection pool instance
    """
    global _connection_pool
    
    if _connection_pool is None:
        init_db_pool()
    
    return _connection_pool


def close_db_pool():
    """Close all connections in the pool"""
    global _connection_pool
    
    if _connection_pool is not None:
        _connection_pool.closeall()
        _connection_pool = None
        logger.info("Database connection pool closed")


@contextmanager
def get_db_connection():
    """
    Context manager for database connections from the pool
    
    Usage:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM table")
            results = cursor.fetchall()
    
    Yields:
        psycopg2.connection: Database connection
    """
    pool = get_db_pool()
    if pool is None:
        raise Exception("Database connection pool not initialized")
    
    conn = None
    try:
        conn = pool.getconn()
        yield conn
        conn.commit()
    except Exception as e:
        if conn:
            conn.rollback()
        logger.error(f"Database error: {str(e)}")
        raise
    finally:
        if conn:
            pool.putconn(conn)


def get_db_connection_direct():
    """
    Get a direct database connection (not from pool)
    Use this for initialization scripts or one-off operations
    
    Returns:
        psycopg2.connection: Database connection
    """
    try:
        conn = psycopg2.connect(
            host=DatabaseConfig.DB_HOST,
            port=DatabaseConfig.DB_PORT,
            database=DatabaseConfig.DB_NAME,
            user=DatabaseConfig.DB_USER,
            password=DatabaseConfig.DB_PASSWORD,
            connect_timeout=DatabaseConfig.DB_CONNECT_TIMEOUT
        )
        return conn
    except Exception as e:
        logger.error(f"Failed to get direct database connection: {str(e)}")
        raise


def execute_query(query: str, params: Optional[tuple] = None, fetch: bool = True) -> List[Dict[str, Any]]:
    """
    Execute a SELECT query and return results
    
    Args:
        query: SQL query string
        params: Query parameters tuple
        fetch: Whether to fetch results (default: True)
    
    Returns:
        List of dictionaries containing query results
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        try:
            adapted = _adapt_params(params)
            logger.debug("execute_query adapted params: %s", adapted)
            cursor.execute(query, adapted)
            
            if fetch:
                columns = [desc[0] for desc in cursor.description] if cursor.description else []
                rows = cursor.fetchall()
                return [dict(zip(columns, row)) for row in rows]
            return []
        finally:
            cursor.close()


def execute_update(query: str, params: Optional[tuple] = None) -> int:
    """
    Execute an INSERT, UPDATE, or DELETE query
    
    Args:
        query: SQL query string
        params: Query parameters tuple
    
    Returns:
        int: Number of affected rows
    """
    with get_db_connection() as conn:
        cursor = conn.cursor()
        try:
            adapted = _adapt_params(params)
            logger.debug("execute_update adapted params: %s", adapted)
            cursor.execute(query, adapted)
            affected_rows = cursor.rowcount
            return affected_rows
        finally:
            cursor.close()


def execute_many(query: str, params_list: List[tuple]) -> int:
    """
    Execute a query multiple times with different parameters
    
    Args:
        query: SQL query string
        params_list: List of parameter tuples
    
    Returns:
        int: Number of affected rows
    """
    adapted_list = [ _adapt_params(p) for p in params_list ]
    with get_db_connection() as conn:
        cursor = conn.cursor()
        try:
            cursor.executemany(query, adapted_list)
            affected_rows = cursor.rowcount
            return affected_rows
        finally:
            cursor.close()


def test_connection() -> bool:
    """
    Test database connection
    
    Returns:
        bool: True if connection successful, False otherwise
    """
    try:
        with get_db_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT version();")
            version = cursor.fetchone()
            cursor.close()
            logger.info(f"Database connection successful. PostgreSQL version: {version[0]}")
            return True
    except Exception as e:
        logger.error(f"Database connection test failed: {str(e)}")
        return False

