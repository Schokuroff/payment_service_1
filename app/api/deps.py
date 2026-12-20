"""Зависимости FastAPI: проверка X-API-Key, сервис платежей."""

import hmac
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import APIKeyHeader

from app.services.payment import PaymentService

# auto_error=False: без ключа 401, а не 403
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def require_api_key(request: Request, key: Annotated[str | None, Security(api_key_header)]) -> None:
    expected = request.app.state.settings.api_key.get_secret_value().encode()
    # постоянное время сравнения (ADR-0013)
    if key is None or not hmac.compare_digest(key.encode(), expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Нет ключа API или ключ неверный")


def get_payment_service(request: Request) -> PaymentService:
    service: PaymentService = request.app.state.payment_service
    return service


PaymentServiceDep = Annotated[PaymentService, Depends(get_payment_service)]
