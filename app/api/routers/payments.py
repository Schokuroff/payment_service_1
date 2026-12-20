"""Эндпоинты платежей: architecture.md, связи 1–4."""

from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, status

from app.api.deps import PaymentServiceDep, require_api_key
from app.domain.errors import IdempotencyConflict, PaymentNotFound
from app.schemas.payment import PaymentAccepted, PaymentCreate, PaymentRead

router = APIRouter(prefix="/api/v1/payments", tags=["payments"], dependencies=[Depends(require_api_key)])

# 1–255 печатных ASCII (ADR-0011)
IdempotencyKey = Annotated[str, Header(alias="Idempotency-Key", min_length=1, max_length=255, pattern=r"^[ -~]+$")]


@router.post("", status_code=status.HTTP_202_ACCEPTED)
async def create_payment(
    body: PaymentCreate, idempotency_key: IdempotencyKey, service: PaymentServiceDep
) -> PaymentAccepted:
    try:
        return await service.create(body, idempotency_key)
    except IdempotencyConflict as error:
        raise HTTPException(status.HTTP_409_CONFLICT, str(error)) from error


@router.get("/{payment_id}")
async def get_payment(payment_id: str, service: PaymentServiceDep) -> PaymentRead:
    try:
        return await service.get(payment_id)
    except PaymentNotFound as error:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Платёж не найден") from error
