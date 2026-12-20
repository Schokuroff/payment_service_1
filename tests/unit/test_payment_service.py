"""Создание и чтение платежа: идемпотентность и outbox (ADR-0007, ADR-0012)."""

from decimal import Decimal

import pytest

from app.domain.errors import IdempotencyConflict, PaymentNotFound
from app.schemas.payment import PaymentCreate
from app.services.payment import PaymentService
from tests.fakes import FakeUnitOfWork


def body(**changes: object) -> PaymentCreate:
    data: dict[str, object] = {
        "amount": "100.00",
        "currency": "RUB",
        "description": "Заказ 1",
        "metadata": {"order": 1, "tags": ["a"]},
        "webhook_url": "https://shop.example/webhook",
    }
    return PaymentCreate.model_validate(data | changes)


@pytest.fixture
def uow() -> FakeUnitOfWork:
    return FakeUnitOfWork()


@pytest.fixture
def service(uow: FakeUnitOfWork) -> PaymentService:
    return PaymentService(uow)


async def test_create_writes_payment_and_outbox_event(service: PaymentService, uow: FakeUnitOfWork) -> None:
    accepted = await service.create(body(), "key-1")

    assert accepted.status == "pending"
    assert list(uow.db.payments) == [accepted.payment_id]
    [event] = uow.db.outbox.values()
    assert event.aggregate_id == accepted.payment_id
    assert event.payload["event_type"] == "payment.created"
    assert event.payload["payment_id"] == str(accepted.payment_id)
    assert event.published_at is None


async def test_replay_with_same_fields_returns_same_payment(service: PaymentService, uow: FakeUnitOfWork) -> None:
    first = await service.create(body(), "key-1")
    # 100 == 100.0, порядок ключей metadata не важен
    second = await service.create(body(amount="100.0", metadata={"tags": ["a"], "order": 1}), "key-1")

    assert second == first
    assert len(uow.db.payments) == 1
    assert len(uow.db.outbox) == 1


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "100.01"},
        {"currency": "USD"},
        {"description": "Заказ 2"},
        {"metadata": {"order": 2, "tags": ["a"]}},
        {"metadata": None},
        {"webhook_url": "https://shop.example/other"},
    ],
)
async def test_replay_with_other_fields_is_conflict(service: PaymentService, changes: dict[str, object]) -> None:
    await service.create(body(), "key-1")

    with pytest.raises(IdempotencyConflict):
        await service.create(body(**changes), "key-1")


async def test_race_on_same_key_returns_winner(service: PaymentService, uow: FakeUnitOfWork) -> None:
    other = FakeUnitOfWork()
    winner = await PaymentService(other).create(body(), "key-1")
    # параллельный запрос коммитит между нашей проверкой ключа и нашим commit
    uow.before_commit = lambda: uow.insert(other.db.payments[winner.payment_id])

    accepted = await service.create(body(), "key-1")

    assert accepted == winner
    assert len(uow.db.outbox) == 0


async def test_get_returns_payment(service: PaymentService) -> None:
    accepted = await service.create(body(), "key-1")

    payment = await service.get(str(accepted.payment_id))

    assert payment.payment_id == accepted.payment_id
    assert payment.amount == Decimal("100.00")
    assert payment.processed_at is None


@pytest.mark.parametrize("payment_id", ["not-a-uuid", "00000000-0000-0000-0000-000000000000"])
async def test_get_unknown_or_malformed_id_is_not_found(service: PaymentService, payment_id: str) -> None:
    with pytest.raises(PaymentNotFound):
        await service.get(payment_id)
