"""Тело webhook: architecture.md, связь 11."""

from uuid import UUID

from pydantic import BaseModel

from app.domain.enums import FailureReason, PaymentStatus
from app.schemas.types import UtcDatetime


class WebhookPayload(BaseModel):
    payment_id: UUID
    status: PaymentStatus
    processed_at: UtcDatetime
    # только у failed (ADR-0032)
    failure_reason: FailureReason | None = None
