"""Фейки портов из app/services/ports.py: данные в памяти, вызовы записываются для проверок."""

from collections.abc import AsyncIterator, Callable, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
from uuid import UUID

from app.domain.enums import FailureReason
from app.domain.errors import DuplicateIdempotencyKey
from app.models import OutboxEvent, Payment
from app.schemas.webhook import WebhookPayload
from app.services.ports import Repositories


@dataclass
class FakeDatabase:
    """Закоммиченные данные. Новые записи попадают сюда только при выходе из begin() без исключения."""

    payments: dict[UUID, Payment] = field(default_factory=dict)
    outbox: dict[UUID, OutboxEvent] = field(default_factory=dict)


class FakePaymentRepo:
    def __init__(self, db: FakeDatabase, staged: list[Payment]) -> None:
        self.db = db
        self.staged = staged

    async def get(self, payment_id: UUID) -> Payment | None:
        return self.db.payments.get(payment_id)

    async def get_by_idempotency_key(self, key: str) -> Payment | None:
        return next((p for p in self.db.payments.values() if p.idempotency_key == key), None)

    def add(self, payment: Payment) -> None:
        self.staged.append(payment)

    async def set_result(
        self, payment_id: UUID, status: str, processed_at: datetime, failure_reason: str | None
    ) -> None:
        payment = self.db.payments[payment_id]
        payment.status, payment.processed_at, payment.failure_reason = status, processed_at, failure_reason

    async def mark_webhook_sent(self, payment_id: UUID, sent_at: datetime) -> None:
        self.db.payments[payment_id].webhook_sent_at = sent_at


class FakeOutboxRepo:
    def __init__(self, db: FakeDatabase, staged: list[OutboxEvent]) -> None:
        self.db = db
        self.staged = staged

    def add(self, event: OutboxEvent) -> None:
        self.staged.append(event)

    async def lock_pending(self, limit: int) -> Sequence[OutboxEvent]:
        pending = [event for event in self.db.outbox.values() if event.published_at is None]
        return sorted(pending, key=lambda event: event.created_at)[:limit]

    async def mark_published(self, event_ids: list[UUID], published_at: datetime) -> None:
        for event_id in event_ids:
            self.db.outbox[event_id].published_at = published_at


class FakeUnitOfWork:
    def __init__(self) -> None:
        self.db = FakeDatabase()
        self.locked: list[UUID] = []
        # вызывается перед commit: так тест изображает параллельный запрос
        self.before_commit: Callable[[], None] | None = None

    def insert(self, payment: Payment) -> None:
        self.db.payments[payment.id] = payment

    @asynccontextmanager
    async def begin(self) -> AsyncIterator[Repositories]:
        payments: list[Payment] = []
        events: list[OutboxEvent] = []
        yield Repositories(FakePaymentRepo(self.db, payments), FakeOutboxRepo(self.db, events))
        if self.before_commit is not None:
            self.before_commit()
            self.before_commit = None
        self._commit(payments, events)

    @asynccontextmanager
    async def advisory_lock(self, payment_id: UUID) -> AsyncIterator[None]:
        self.locked.append(payment_id)
        yield

    def _commit(self, payments: list[Payment], events: list[OutboxEvent]) -> None:
        taken = {payment.idempotency_key for payment in self.db.payments.values()}
        if any(payment.idempotency_key in taken for payment in payments):
            raise DuplicateIdempotencyKey("занят")
        self.db.payments.update({payment.id: payment for payment in payments})
        self.db.outbox.update({event.id: event for event in events})


@dataclass
class FakeGateway:
    """Отвечает по очереди из results: None успех, иначе причина отказа. Пусто: успех."""

    results: list[FailureReason | None] = field(default_factory=list)
    calls: list[UUID] = field(default_factory=list)

    async def charge(self, payment_id: UUID) -> FailureReason | None:
        self.calls.append(payment_id)
        return self.results.pop(0) if self.results else None


@dataclass
class FakeWebhooks:
    """Первые fail_times отправок падают, остальные проходят."""

    fail_times: int = 0
    sent: list[tuple[str, WebhookPayload]] = field(default_factory=list)

    async def send(self, url: str, payload: WebhookPayload) -> None:
        if self.fail_times:
            self.fail_times -= 1
            raise ConnectionError("получатель недоступен")
        self.sent.append((url, payload))


@dataclass
class FakePublisher:
    """Публикация событий из failing падает."""

    failing: set[str] = field(default_factory=set)
    published: list[tuple[dict[str, Any], str]] = field(default_factory=list)

    async def publish(self, payload: dict[str, Any], message_id: str) -> None:
        if message_id in self.failing:
            raise RuntimeError("брокер не подтвердил")
        self.published.append((payload, message_id))
