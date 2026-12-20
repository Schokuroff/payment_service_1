"""python -m app.migrations: применить миграции и выйти."""

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.migrations import upgrade_to_head

setup_logging("migrations", get_settings().log_level)
upgrade_to_head()
