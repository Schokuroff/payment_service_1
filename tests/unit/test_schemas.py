"""Валидация тела запроса и формат ответа (architecture.md, связи 1 и 3)."""

from datetime import UTC, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.schemas.payment import PaymentCreate, PaymentRead

VALID = {
    "amount": "100.50",
    "currency": "USD",
    "description": "  Заказ  ",
    "metadata": {"order": 1},
    "webhook_url": "https://shop.example/webhook",
}


def test_valid_body_is_normalized() -> None:
    data = PaymentCreate.model_validate(VALID)

    assert data.amount == Decimal("100.50")
    assert data.description == "Заказ"


@pytest.mark.parametrize(
    "changes",
    [
        {"amount": "0"},
        {"amount": "-1"},
        {"amount": "1.001"},
        {"amount": "10000000000000000.00"},
        {"currency": "GBP"},
        {"description": "   "},
        {"description": "x" * 501},
        {"metadata": {"blob": "x" * 17_000}},
        {"webhook_url": "not-a-url"},
        {"webhook_url": "ftp://shop.example/hook"},
    ],
)
def test_invalid_body_is_rejected(changes: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PaymentCreate.model_validate(VALID | changes)


def test_read_serializes_money_as_string_and_time_in_utc() -> None:
    read = PaymentRead(
        payment_id=uuid4(),
        amount=Decimal("100"),
        currency="RUB",
        description="Заказ",
        metadata=None,
        status="pending",
        idempotency_key="key",
        webhook_url="https://shop.example/webhook",
        created_at=datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC),
        processed_at=None,
        failure_reason=None,
    )

    dumped = read.model_dump(mode="json")

    assert dumped["amount"] == "100.00"
    assert dumped["created_at"] == "2026-01-02T03:04:05Z"
