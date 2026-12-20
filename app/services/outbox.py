"""Публикация пачки событий outbox: одна транзакция на пачку (architecture.md, связи 5 и 6)."""

from dataclasses import dataclass
from datetime import UTC, datetime

import structlog

from app.models import OutboxEvent
from app.services.ports import EventPublisher, UnitOfWork

log = structlog.get_logger()


@dataclass(frozen=True)
class BatchResult:
    taken: int
    published: int

    @property
    def failed(self) -> int:
        return self.taken - self.published


class OutboxService:
    def __init__(self, uow: UnitOfWork, publisher: EventPublisher) -> None:
        self.uow = uow
        self.publisher = publisher

    async def publish_pending(self, batch_size: int) -> BatchResult:
        async with self.uow.begin() as repos:
            events = await repos.outbox.lock_pending(batch_size)
            published = [event.id for event in events if await self._publish(event)]
            if published:
                # только после подтверждения брокера; без него событие уйдёт в следующем цикле
                await repos.outbox.mark_published(published, datetime.now(UTC))
        return BatchResult(taken=len(events), published=len(published))

    async def _publish(self, event: OutboxEvent) -> bool:
        try:
            await self.publisher.publish(event.payload, message_id=str(event.id))
        except Exception as error:  # noqa: BLE001
            log.warning(
                "outbox.publish_failed",
                event_id=str(event.id),
                payment_id=str(event.aggregate_id),
                error=f"{type(error).__name__}: {error}",
            )
            return False
        log.info("outbox.published", event_id=str(event.id), payment_id=str(event.aggregate_id))
        return True
