"""Outbox relay: фоновая задача в api, опрашивает outbox по интервалу (ADR-0003)."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

import structlog

from app.services.outbox import OutboxService

log = structlog.get_logger()


class OutboxRelay:
    def __init__(self, service: OutboxService, interval_seconds: float, batch_size: int) -> None:
        self.service = service
        self.interval_seconds = interval_seconds
        self.batch_size = batch_size

    async def run(self, stop: asyncio.Event) -> None:
        log.info("outbox.relay.started", interval_seconds=self.interval_seconds, batch_size=self.batch_size)
        while not stop.is_set():
            full = await self._cycle()
            if full:
                # пачка полная: в outbox ещё есть записи, без паузы
                continue
            with suppress(TimeoutError):
                await asyncio.wait_for(stop.wait(), self.interval_seconds)
        log.info("outbox.relay.stopped")

    async def _cycle(self) -> bool:
        """Одна пачка. True, если пачка полная и все события опубликованы."""
        try:
            result = await self.service.publish_pending(self.batch_size)
        except Exception:
            # БД или брокер недоступны: пропустить цикл, попробовать в следующем (ADR-0021)
            log.exception("outbox.relay.cycle_failed")
            return False
        if result.taken:
            log.info("outbox.relay.batch", taken=result.taken, published=result.published, failed=result.failed)
        return result.taken == self.batch_size and result.failed == 0


@asynccontextmanager
async def running(relay: OutboxRelay) -> AsyncIterator[None]:
    """Relay работает, пока открыт блок. При выходе дожидается текущей пачки."""
    stop = asyncio.Event()
    task = asyncio.create_task(relay.run(stop))
    try:
        yield
    finally:
        stop.set()
        await task
