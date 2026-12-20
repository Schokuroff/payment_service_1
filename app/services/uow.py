"""UnitOfWork на SQLAlchemy: транзакция с репозиториями и advisory lock платежа."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from uuid import UUID

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.db import transaction
from app.domain.errors import DuplicateIdempotencyKey
from app.repositories.outbox import OutboxRepository
from app.repositories.payment import PaymentRepository
from app.services.ports import Repositories


class SqlUnitOfWork:
    def __init__(self, sessions: async_sessionmaker[AsyncSession]) -> None:
        self.sessions = sessions

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[Repositories]:
        try:
            async with transaction(self.sessions) as session:
                yield Repositories(PaymentRepository(session), OutboxRepository(session))
        except IntegrityError as error:
            # единственное уникальное ограничение кроме PK: idempotency_key
            raise DuplicateIdempotencyKey(str(error.orig)) from error

    @asynccontextmanager
    async def advisory_lock(self, payment_id: UUID) -> AsyncIterator[None]:
        """Session-level lock на отдельном соединении: дубль того же платежа ждёт."""
        async with self.sessions() as session:
            payments = PaymentRepository(session)
            await payments.advisory_lock(payment_id)
            try:
                yield
            finally:
                # без явного unlock блокировка останется на соединении в пуле
                await payments.advisory_unlock(payment_id)
                await session.commit()
