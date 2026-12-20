"""Тело запроса и ответы API платежей. Правила полей: architecture.md, связи 1 и 3."""

import json
from decimal import Decimal
from typing import Annotated, Any
from uuid import UUID

from pydantic import BaseModel, Field, HttpUrl, StringConstraints, field_validator

from app.domain.enums import Currency, FailureReason, PaymentStatus
from app.schemas.types import MoneyOut, UtcDatetime

METADATA_MAX_BYTES = 16 * 1024


class PaymentCreate(BaseModel):
    amount: Annotated[Decimal, Field(gt=0, max_digits=18, decimal_places=2, examples=["100.00"])]
    currency: Currency
    description: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    metadata: dict[str, Any] | None = None
    webhook_url: HttpUrl

    @field_validator("metadata")
    @classmethod
    def metadata_size(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            size = len(json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode())
            if size > METADATA_MAX_BYTES:
                raise ValueError(f"metadata больше {METADATA_MAX_BYTES} байт: {size}")
        return value


class PaymentAccepted(BaseModel):
    payment_id: UUID
    status: PaymentStatus
    created_at: UtcDatetime


class PaymentRead(BaseModel):
    payment_id: UUID
    amount: MoneyOut
    currency: Currency
    description: str
    metadata: dict[str, Any] | None
    status: PaymentStatus
    idempotency_key: str
    webhook_url: str
    created_at: UtcDatetime
    processed_at: UtcDatetime | None
    failure_reason: FailureReason | None
