"""Точка входа consumer: python -m app.consumer.main. Подписчик payments.new, топология, остановка по SIGTERM."""

import asyncio
import signal
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import httpx
import structlog

from app.consumer.gateway import GatewayEmulator
from app.consumer.handler import register_handler
from app.consumer.webhook import HttpWebhookClient
from app.core.broker import create_broker, declare_topology
from app.core.config import get_settings
from app.core.db import database_engine, session_factory
from app.core.logging import setup_logging
from app.services.processing import ProcessingService
from app.services.uow import SqlUnitOfWork

settings = get_settings()
setup_logging("consumer", settings.log_level)
log = structlog.get_logger()

broker = create_broker(settings)


@asynccontextmanager
async def stop_signal() -> AsyncIterator[asyncio.Event]:
    # процесс работает как PID 1: без своего обработчика SIGTERM игнорируется
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    signals = (signal.SIGTERM, signal.SIGINT)
    for sig in signals:
        loop.add_signal_handler(sig, stop.set)
    try:
        yield stop
    finally:
        for sig in signals:
            loop.remove_signal_handler(sig)


async def main() -> None:
    # пул БД 2 x prefetch: блокировка и транзакция на сообщение (ADR-0016)
    async with (
        stop_signal() as stop,
        database_engine(settings, pool_size=2 * settings.consumer_prefetch) as engine,
        httpx.AsyncClient(timeout=settings.webhook_timeout_seconds) as http,
        broker,
    ):
        uow = SqlUnitOfWork(session_factory(engine))
        processing = ProcessingService(uow, GatewayEmulator(settings), HttpWebhookClient(http, settings))
        register_handler(broker, processing, settings.processing_timeout_seconds)
        await declare_topology(broker)
        await broker.start()
        log.info("consumer.started", prefetch=settings.consumer_prefetch)
        await stop.wait()
        log.info("consumer.stopping")
    log.info("consumer.stopped")


if __name__ == "__main__":
    asyncio.run(main())
