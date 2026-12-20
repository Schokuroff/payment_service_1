"""Демо-страница (ADR-0031). Вкладка «Клиент»: форма платежа и список со статусом через прокси к api.
Вкладка «Админ»: все платежи и outbox, чтение из БД напрямую: в API списка нет (ADR-0009).

Ключ API добавляет прокси из Settings: в браузер он не попадает, CORS в api не нужен.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.resources import files
from typing import Any

import httpx
from fastapi import APIRouter, FastAPI, Header, Request, Response
from fastapi.responses import HTMLResponse

from app.core.config import get_settings
from app.core.db import database_engine, session_factory, transaction
from app.demo import admin_sql

settings = get_settings()
router = APIRouter()
PAGE = files("app.demo").joinpath("index.html").read_text(encoding="utf-8")
ADMIN_LIMIT = 50


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    async with database_engine(settings, pool_size=2) as engine:
        app.state.sessions = session_factory(engine)
        yield


@router.get("/", response_class=HTMLResponse, include_in_schema=False)
async def page() -> str:
    return PAGE


@router.get("/ui/config")
async def config() -> dict[str, Any]:
    """Адрес webhook по умолчанию: этот же получатель внутри сети compose."""
    return {"webhook_url": f"{settings.receiver_base_url}/webhook", "fail_mode": settings.receiver_fail_mode}


@router.post("/ui/api/payments")
async def create_payment(request: Request, idempotency_key: str = Header(alias="Idempotency-Key")) -> Response:
    headers = {"Idempotency-Key": idempotency_key, "Content-Type": "application/json"}
    return await forward("POST", "/api/v1/payments", headers, await request.body())


@router.get("/ui/api/payments/{payment_id}")
async def get_payment(payment_id: str) -> Response:
    return await forward("GET", f"/api/v1/payments/{payment_id}", {}, None)


async def forward(method: str, path: str, headers: dict[str, str], body: bytes | None) -> Response:
    """Код и тело ответа api без изменений: страница показывает их как есть."""
    headers = headers | {"X-API-Key": settings.api_key.get_secret_value()}
    async with httpx.AsyncClient(base_url=settings.api_base_url, timeout=5) as api:
        answer = await api.request(method, path, headers=headers, content=body)
    return Response(answer.content, answer.status_code, media_type=answer.headers.get("content-type"))


@router.get("/ui/admin")
async def admin(request: Request) -> dict[str, Any]:
    """Сводка для вкладки «Админ»: платежи по статусам, очередь webhook и outbox, последние платежи."""
    async with transaction(request.app.state.sessions) as session:
        by_status = (await session.execute(admin_sql.PAYMENTS_BY_STATUS)).mappings().all()
        webhook_pending = (await session.execute(admin_sql.WEBHOOK_PENDING)).scalar_one()
        outbox_unpublished = (await session.execute(admin_sql.OUTBOX_UNPUBLISHED)).scalar_one()
        latest = (await session.execute(admin_sql.LATEST_PAYMENTS, {"limit": ADMIN_LIMIT})).mappings().all()
    return {
        "by_status": {row["status"]: row["count"] for row in by_status},
        "webhook_pending": webhook_pending,
        "outbox_unpublished": outbox_unpublished,
        "payments": [{**row, "amount": f"{row['amount']:.2f}"} for row in latest],
    }
