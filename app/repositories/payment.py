"""Запросы к таблице payments и advisory lock платежа."""

from datetime import datetime
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Payment


def lock_key(payment_id: UUID) -> int:
    # pg_advisory_lock принимает bigint: первые 8 байт UUID
    return int.from_bytes(payment_id.bytes[:8], "big", signed=True)


class PaymentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get(self, payment_id: UUID) -> Payment | None:
        return await self.session.get(Payment, payment_id)

    async def get_by_idempotency_key(self, key: str) -> Payment | None:
        return await self.session.scalar(select(Payment).where(Payment.idempotency_key == key))

    def add(self, payment: Payment) -> None:
        self.session.add(payment)

    async def set_result(
        self, payment_id: UUID, status: str, processed_at: datetime, failure_reason: str | None
    ) -> None:
        statement = (
            update(Payment)
            .where(Payment.id == payment_id)
            .values(status=status, processed_at=processed_at, failure_reason=failure_reason)
        )
        await self.session.execute(statement)

    async def mark_webhook_sent(self, payment_id: UUID, sent_at: datetime) -> None:
        statement = update(Payment).where(Payment.id == payment_id).values(webhook_sent_at=sent_at)
        await self.session.execute(statement)

    async def advisory_lock(self, payment_id: UUID) -> None:
        await self.session.execute(select(func.pg_advisory_lock(lock_key(payment_id))))

    async def advisory_unlock(self, payment_id: UUID) -> None:
        await self.session.execute(select(func.pg_advisory_unlock(lock_key(payment_id))))
