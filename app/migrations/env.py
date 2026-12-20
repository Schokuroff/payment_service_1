"""Окружение Alembic: асинхронный движок, подключение из Settings."""

import asyncio

from alembic import context
from sqlalchemy.engine import Connection

from app.core.config import get_settings
from app.core.db import database_engine
from app.models import Base


def run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=Base.metadata, compare_type=True)
    with context.begin_transaction():
        context.run_migrations()


async def run_online() -> None:
    async with database_engine(get_settings(), pool_size=1) as engine, engine.connect() as connection:
        await connection.run_sync(run_migrations)


asyncio.run(run_online())
