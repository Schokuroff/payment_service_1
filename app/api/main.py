"""Точка входа api: python -m app.api.main. Миграции, затем uvicorn; в lifespan топология и outbox relay."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import structlog
import uvicorn
from fastapi import FastAPI
from faststream.rabbit import RabbitBroker
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.api.routers import payments
from app.core.broker import RabbitEventPublisher, create_broker, declare_topology
from app.core.config import get_settings
from app.core.db import database_engine, session_factory
from app.core.logging import setup_logging
from app.migrations import upgrade_to_head
from app.outbox.relay import OutboxRelay, running
from app.services.outbox import OutboxService
from app.services.payment import PaymentService
from app.services.uow import SqlUnitOfWork

settings = get_settings()
setup_logging("api", settings.log_level)
log = structlog.get_logger()


def build_relay(sessions: async_sessionmaker[AsyncSession], broker: RabbitBroker) -> OutboxRelay:
    service = OutboxService(SqlUnitOfWork(sessions), RabbitEventPublisher(broker))
    return OutboxRelay(service, settings.outbox_poll_interval_seconds, settings.outbox_batch_size)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    broker = create_broker(settings)
    async with database_engine(settings) as engine, broker:
        # api тоже объявляет: relay может опубликовать раньше, чем стартует consumer
        await declare_topology(broker)
        sessions = session_factory(engine)
        app.state.settings = settings
        app.state.payment_service = PaymentService(SqlUnitOfWork(sessions))
        async with running(build_relay(sessions, broker)):
            log.info("api.started", port=settings.api_port)
            yield
            log.info("api.stopping")
    log.info("api.stopped")


app = FastAPI(title="Payment Service", version="0.1.0", lifespan=lifespan)
app.include_router(payments.router)


if __name__ == "__main__":
    # миграции до открытия порта: healthy api значит, что схема готова
    upgrade_to_head()
    # один worker: в api работает один outbox relay (ADR-0003)
    uvicorn.run(app, host=settings.api_bind_host, port=settings.api_port, workers=1, log_config=None)
