"""
Database connection and session management.
"""

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker, scoped_session
from contextlib import contextmanager
from tracker.config import config
from tracker.logger import get_logger
from tracker.db.models import Base

logger = get_logger('db')

# Database engine
engine = None
SessionLocal = None


def init_db():
    """Initialize database engine and create tables."""
    global engine, SessionLocal
    
    db_url = config.database_url
    echo = config.get('database.echo', False)
    
    logger.info(f"Initializing database: {db_url}")
    
    engine = create_engine(
        db_url,
        echo=echo,
        pool_pre_ping=True,
        connect_args={'check_same_thread': False} if 'sqlite' in db_url else {}
    )
    
    # Create all tables
    Base.metadata.create_all(bind=engine)
    logger.info("Database tables created successfully")
    
    # Session factory
    SessionLocal = scoped_session(sessionmaker(
        autocommit=False,
        autoflush=False,
        bind=engine
    ))
    
    return engine


def get_session():
    """Get a new database session."""
    if SessionLocal is None:
        init_db()
    return SessionLocal()


@contextmanager
def session_scope():
    """Provide a transactional scope around a series of operations."""
    session = get_session()
    try:
        yield session
        session.commit()
    except Exception as e:
        session.rollback()
        logger.error(f"Database session error: {e}")
        raise
    finally:
        session.close()


def close_db():
    """Close database connections."""
    global engine, SessionLocal
    if SessionLocal:
        SessionLocal.remove()
    if engine:
        engine.dispose()
        logger.info("Database connections closed")
