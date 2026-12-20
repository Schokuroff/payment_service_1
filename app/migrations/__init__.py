"""Миграции Alembic. Запуск: upgrade_to_head() при старте api или python -m app.migrations.

Код лежит в zip (ADR-0024), а Alembic читает миграции из каталога. as_file распаковывает
каталог миграций во временную папку на время запуска и удаляет её после.
"""

from importlib.resources import as_file, files

import structlog
from alembic import command
from alembic.config import Config

log = structlog.get_logger()


def upgrade_to_head() -> None:
    with as_file(files(__name__)) as script_dir:
        config = Config()
        config.set_main_option("script_location", str(script_dir))
        # в образе только .pyc
        config.set_main_option("sourceless", "true")
        log.info("migrations.upgrade.started")
        command.upgrade(config, "head")
        log.info("migrations.upgrade.finished")
