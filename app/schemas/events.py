"""Сообщение в payments.new: только ссылка на платёж (ADR-0015)."""

from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.schemas.types import UtcDatetime

PAYMENT_CREATED: Literal["payment.created"] = "payment.created"


class PaymentCreatedEvent(BaseModel):
    event_id: UUID
    event_type: Literal["payment.created"] = PAYMENT_CREATED
    payment_id: UUID
    occurred_at: UtcDatetime
