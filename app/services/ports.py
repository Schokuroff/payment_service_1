"""Что сервисам нужно снаружи. Реализации передают точки входа, в тестах фейки (tests/fakes.py)."""

from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from app.domain.enums import FailureReason
from app.models import OutboxEvent, Payment
from app.schemas.webhook import WebhookPayload


class PaymentRepo(Protocol):
    async def get(self, payment_id: UUID) -> Payment | None: ...
    async def get_by_idempotency_key(self, key: str) -> Payment | None: ...
    def add(self, payment: Payment) -> None: ...
    async def set_result(
        self, payment_id: UUID, status: str, processed_at: datetime, failure_reason: str | None
    ) -> None: ...
    async def mark_webhook_sent(self, payment_id: UUID, sent_at: datetime) -> None: ...


class OutboxRepo(Protocol):
    def add(self, event: OutboxEvent) -> None: ...
    async def lock_pending(self, limit: int) -> Sequence[OutboxEvent]: ...
    async def mark_published(self, event_ids: list[UUID], published_at: datetime) -> None: ...


@dataclass(frozen=True)
class Repositories:
    """Репозитории одной транзакции."""

    payments: PaymentRepo
    outbox: OutboxRepo


class UnitOfWork(Protocol):
    def begin(self) -> AbstractAsyncContextManager[Repositories]:
        """Транзакция: commit при выходе, rollback при исключении.

        Занятый ключ идемпотентности: DuplicateIdempotencyKey.
        """

    def advisory_lock(self, payment_id: UUID) -> AbstractAsyncContextManager[None]:
        """Блокировка платежа на время обработки сообщения (ADR-0006)."""


class EventPublisher(Protocol):
    async def publish(self, payload: dict[str, Any], message_id: str) -> None:
        """Опубликовать событие; вернуться только после подтверждения брокера, иначе исключение."""


class Gateway(Protocol):
    async def charge(self, payment_id: UUID) -> FailureReason | None:
        """Провести платёж. None: успех; иначе причина отказа шлюза."""


class WebhookClient(Protocol):
    async def send(self, url: str, payload: WebhookPayload) -> None:
        """Отправить webhook. Любая ошибка доставки: исключение."""
