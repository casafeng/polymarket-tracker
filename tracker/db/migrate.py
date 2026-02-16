"""
Database migration and initialization script.
"""

import sys
from pathlib import Path

# Add parent directory to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

from tracker.db.database import init_db
from tracker.logger import get_logger

logger = get_logger('migrate')


def migrate():
    """Initialize database and create all tables."""
    try:
        logger.info("Starting database migration...")
        engine = init_db()
        logger.info(f"Migration completed successfully. Database: {engine.url}")
    except Exception as e:
        logger.error(f"Migration failed: {e}")
        raise


if __name__ == "__main__":
    migrate()
