"""Обработка платежа под advisory lock: шлюз, статус, webhook (architecture.md, связи 8–11; ADR-0006)."""

from contextlib import AbstractAsyncContextManager
from datetime import UTC, datetime
from enum import StrEnum
from uuid import UUID

import structlog

from app.domain.enums import PaymentStatus
from app.domain.errors import PaymentNotFound
from app.models import Payment
from app.schemas.webhook import WebhookPayload
from app.services.ports import Gateway, UnitOfWork, WebhookClient

log = structlog.get_logger()


class Outcome(StrEnum):
    PROCESSED = "processed"
    WEBHOOK_ONLY = "webhook_only"
    ALREADY_DONE = "already_done"


class ProcessingService:
    def __init__(self, uow: UnitOfWork, gateway: Gateway, webhooks: WebhookClient) -> None:
        self.uow = uow
        self.gateway = gateway
        self.webhooks = webhooks

    def lock(self, payment_id: UUID) -> AbstractAsyncContextManager[None]:
        """Дубль того же платежа ждёт, пока блок не закончится (ADR-0006)."""
        return self.uow.advisory_lock(payment_id)

    async def process(self, payment_id: UUID) -> Outcome:
        payment = await self._read(payment_id)
        if payment.webhook_sent_at is not None:
            return Outcome.ALREADY_DONE
        outcome = Outcome.WEBHOOK_ONLY
        if payment.status == PaymentStatus.PENDING:
            payment = await self._charge(payment)
            outcome = Outcome.PROCESSED
        await self._notify(payment)
        return outcome

    async def _read(self, payment_id: UUID) -> Payment:
        async with self.uow.begin() as repos:
            payment = await repos.payments.get(payment_id)
        if payment is None:
            raise PaymentNotFound(str(payment_id))
        return payment

    async def _charge(self, payment: Payment) -> Payment:
        reason = await self.gateway.charge(payment.id)
        # отказ шлюза: статус failed с причиной, не повтор (ADR-0005, ADR-0032)
        status = PaymentStatus.SUCCEEDED if reason is None else PaymentStatus.FAILED
        processed_at = datetime.now(UTC)
        async with self.uow.begin() as repos:
            await repos.payments.set_result(payment.id, status.value, processed_at, reason)
        payment.status, payment.processed_at, payment.failure_reason = status.value, processed_at, reason
        log.info("payment.status_set", payment_id=str(payment.id), status=status.value, failure_reason=reason)
        return payment

    async def _notify(self, payment: Payment) -> None:
        if payment.processed_at is None:
            raise RuntimeError("итоговый статус без processed_at")
        payload = WebhookPayload(
            payment_id=payment.id,
            status=PaymentStatus(payment.status),
            processed_at=payment.processed_at,
            failure_reason=payment.failure_reason,
        )
        await self.webhooks.send(payment.webhook_url, payload)
        async with self.uow.begin() as repos:
            await repos.payments.mark_webhook_sent(payment.id, datetime.now(UTC))
