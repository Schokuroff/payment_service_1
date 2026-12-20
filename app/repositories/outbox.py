"""Запросы к таблице outbox."""

from collections.abc import Sequence
from datetime import datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OutboxEvent


class OutboxRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    def add(self, event: OutboxEvent) -> None:
        self.session.add(event)

    async def lock_pending(self, limit: int) -> Sequence[OutboxEvent]:
        # SKIP LOCKED: другой relay не возьмёт те же записи
        statement = (
            select(OutboxEvent)
            .where(OutboxEvent.published_at.is_(None))
            .order_by(OutboxEvent.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return (await self.session.scalars(statement)).all()

    async def mark_published(self, event_ids: list[UUID], published_at: datetime) -> None:
        statement = update(OutboxEvent).where(OutboxEvent.id.in_(event_ids)).values(published_at=published_at)
        await self.session.execute(statement)
