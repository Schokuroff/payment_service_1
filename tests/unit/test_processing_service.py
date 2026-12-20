"""Ветки обработки сообщения: шлюз, статус, webhook (architecture.md, связи 8–11; ADR-0005, ADR-0006)."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest

from app.domain.enums import FailureReason
from app.domain.errors import PaymentNotFound
from app.models import Payment
from app.services.processing import Outcome, ProcessingService
from tests.fakes import FakeGateway, FakeUnitOfWork, FakeWebhooks

URL = "https://shop.example/webhook"


def payment(**changes: object) -> Payment:
    fields: dict[str, object] = {
        "id": uuid4(),
        "amount": Decimal("100.00"),
        "currency": "RUB",
        "description": "Заказ",
        "metadata_": None,
        "status": "pending",
        "idempotency_key": str(uuid4()),
        "webhook_url": URL,
        "created_at": datetime.now(UTC),
        "processed_at": None,
        "failure_reason": None,
        "webhook_sent_at": None,
    }
    return Payment(**(fields | changes))


@pytest.fixture
def uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


def processing(uow: FakeUnitOfWork, gateway: FakeGateway, webhooks: FakeWebhooks) -> ProcessingService:
    return ProcessingService(uow, gateway, webhooks)


@pytest.mark.parametrize(
    ("reason", "status"),
    [(None, "succeeded"), (FailureReason.INSUFFICIENT_FUNDS, "failed"), (FailureReason.CARD_DECLINED, "failed")],
)
async def test_pending_payment_is_charged_and_notified(
    uow: FakeUnitOfWork, reason: FailureReason | None, status: str
) -> None:
    stored = payment()
    uow.insert(stored)
    gateway, webhooks = FakeGateway(results=[reason]), FakeWebhooks()

    outcome = await processing(uow, gateway, webhooks).process(stored.id)

    assert outcome == Outcome.PROCESSED
    assert gateway.calls == [stored.id]
    assert (stored.status, stored.failure_reason) == (status, reason)
    assert stored.processed_at is not None
    [(url, sent)] = webhooks.sent
    assert url == URL
    assert (sent.payment_id, sent.status, sent.failure_reason) == (stored.id, status, reason)
    assert sent.processed_at == stored.processed_at
    assert stored.webhook_sent_at is not None


async def test_webhook_failure_keeps_status_and_raises(uow: FakeUnitOfWork) -> None:
    stored = payment()
    uow.insert(stored)
    service = processing(uow, FakeGateway(), FakeWebhooks(fail_times=1))

    with pytest.raises(ConnectionError):
        await service.process(stored.id)

    # статус записан до webhook: повтор не вызывает шлюз снова
    assert stored.status == "succeeded"
    assert stored.webhook_sent_at is None


async def test_retry_after_webhook_failure_sends_webhook_only(uow: FakeUnitOfWork) -> None:
    stored = payment(status="succeeded", processed_at=datetime.now(UTC))
    uow.insert(stored)
    gateway, webhooks = FakeGateway(), FakeWebhooks()

    outcome = await processing(uow, gateway, webhooks).process(stored.id)

    assert outcome == Outcome.WEBHOOK_ONLY
    assert gateway.calls == []
    assert len(webhooks.sent) == 1
    assert stored.webhook_sent_at is not None


async def test_duplicate_after_webhook_sent_does_nothing(uow: FakeUnitOfWork) -> None:
    now = datetime.now(UTC)
    stored = payment(status="failed", processed_at=now, webhook_sent_at=now)
    uow.insert(stored)
    gateway, webhooks = FakeGateway(), FakeWebhooks()

    outcome = await processing(uow, gateway, webhooks).process(stored.id)

    assert outcome == Outcome.ALREADY_DONE
    assert gateway.calls == []
    assert webhooks.sent == []


async def test_unknown_payment_raises(uow: FakeUnitOfWork) -> None:
    with pytest.raises(PaymentNotFound):
        await processing(uow, FakeGateway(), FakeWebhooks()).process(uuid4())


async def test_lock_uses_advisory_lock_of_payment(uow: FakeUnitOfWork) -> None:
    payment_id = uuid4()

    async with processing(uow, FakeGateway(), FakeWebhooks()).lock(payment_id):
        pass

    assert uow.locked == [payment_id]
