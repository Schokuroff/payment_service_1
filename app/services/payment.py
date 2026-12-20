"""Создание и чтение платежа: идемпотентность, платёж и outbox в одной транзакции (ADR-0007, ADR-0012)."""

from datetime import UTC, datetime
from uuid import UUID, uuid4

import structlog

from app.domain.enums import PaymentStatus
from app.domain.errors import DuplicateIdempotencyKey, IdempotencyConflict, PaymentNotFound
from app.models import OutboxEvent, Payment
from app.schemas.events import PaymentCreatedEvent
from app.schemas.payment import PaymentAccepted, PaymentCreate, PaymentRead
from app.services.ports import UnitOfWork

log = structlog.get_logger()


class PaymentService:
    def __init__(self, uow: UnitOfWork) -> None:
        self.uow = uow

    async def create(self, data: PaymentCreate, idempotency_key: str) -> PaymentAccepted:
        payment = await self._create_if_new(data, idempotency_key)
        if payment is not None:
            log.info(
                "payment.created", payment_id=str(payment.id), amount=str(payment.amount), currency=payment.currency
            )
            return self._accepted(payment)
        async with self.uow.begin() as repos:
            existing = await repos.payments.get_by_idempotency_key(idempotency_key)
        if existing is None:
            raise RuntimeError("ключ занят, но платёж не найден")
        return self._replay(existing, data)

    async def get(self, payment_id: str) -> PaymentRead:
        try:
            parsed = UUID(payment_id)
        except ValueError:
            # иначе PostgreSQL вернёт ошибку типа и ответ будет 500
            raise PaymentNotFound(payment_id) from None
        async with self.uow.begin() as repos:
            payment = await repos.payments.get(parsed)
        if payment is None:
            raise PaymentNotFound(payment_id)
        return self._read(payment)

    async def _create_if_new(self, data: PaymentCreate, idempotency_key: str) -> Payment | None:
        """Новый платёж и событие в outbox. None, если ключ уже занят."""
        try:
            async with self.uow.begin() as repos:
                if await repos.payments.get_by_idempotency_key(idempotency_key):
                    return None
                payment = self._new_payment(data, idempotency_key)
                repos.payments.add(payment)
                repos.outbox.add(self._created_event(payment))
        except DuplicateIdempotencyKey:
            # параллельный запрос с тем же ключом закоммитил первым
            log.info("payment.idempotency_race", idempotency_key=idempotency_key)
            return None
        return payment

    def _replay(self, existing: Payment, data: PaymentCreate) -> PaymentAccepted:
        if not self._same_fields(existing, data):
            log.info("payment.idempotency_conflict", payment_id=str(existing.id))
            raise IdempotencyConflict(f"Idempotency-Key уже использован платежом {existing.id} с другими полями")
        log.info("payment.replayed", payment_id=str(existing.id), status=existing.status)
        return self._accepted(existing)

    @staticmethod
    def _same_fields(existing: Payment, data: PaymentCreate) -> bool:
        # Decimal: 100 == 100.00; dict: порядок ключей не важен (ADR-0012)
        return (
            existing.amount == data.amount
            and existing.currency == data.currency
            and existing.description == data.description
            and existing.metadata_ == data.metadata
            and existing.webhook_url == str(data.webhook_url)
        )

    @staticmethod
    def _new_payment(data: PaymentCreate, idempotency_key: str) -> Payment:
        return Payment(
            id=uuid4(),
            amount=data.amount,
            currency=data.currency.value,
            description=data.description,
            metadata_=data.metadata,
            status=PaymentStatus.PENDING.value,
            idempotency_key=idempotency_key,
            webhook_url=str(data.webhook_url),
            created_at=datetime.now(UTC),
        )

    @staticmethod
    def _created_event(payment: Payment) -> OutboxEvent:
        event = PaymentCreatedEvent(event_id=uuid4(), payment_id=payment.id, occurred_at=payment.created_at)
        return OutboxEvent(
            id=event.event_id,
            aggregate_id=payment.id,
            event_type=event.event_type,
            payload=event.model_dump(mode="json"),
            created_at=payment.created_at,
        )

    @staticmethod
    def _accepted(payment: Payment) -> PaymentAccepted:
        return PaymentAccepted(
            payment_id=payment.id, status=PaymentStatus(payment.status), created_at=payment.created_at
        )

    @staticmethod
    def _read(payment: Payment) -> PaymentRead:
        return PaymentRead(
            payment_id=payment.id,
            amount=payment.amount,
            currency=payment.currency,
            description=payment.description,
            metadata=payment.metadata_,
            status=PaymentStatus(payment.status),
            idempotency_key=payment.idempotency_key,
            webhook_url=payment.webhook_url,
            created_at=payment.created_at,
            processed_at=payment.processed_at,
            failure_reason=payment.failure_reason,
        )
