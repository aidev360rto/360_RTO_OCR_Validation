import os
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, declarative_base
from utils.database_config import DatabaseConfig

# Create SQLAlchemy engine
DATABASE_URL = DatabaseConfig.get_connection_url()

engine = create_engine(
    DATABASE_URL,
    pool_size=DatabaseConfig.DB_POOL_MIN_CONN,
    max_overflow=DatabaseConfig.DB_POOL_MAX_CONN,
    pool_timeout=30,
    pool_recycle=1800,
    pool_pre_ping=True,
    connect_args={
        "options": "-c idle_in_transaction_session_timeout=60000"
    }
)

SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)
Base = declarative_base()

def get_db():
    """
    Generator function for dependency injection (e.g. in FastAPI)
    or for context management
    """
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
