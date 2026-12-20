"""Примеры для README: настоящие запросы к поднятому сервису, ответы и доставленный webhook.

Запуск: make app-examples. Скрипт подключается томом, в образ не входит. Ключ API в выводе заменён на <API_KEY>.
"""

import asyncio
import json
import time
import uuid
from typing import Any

import httpx

from app.core.config import get_settings

FINAL_WAIT_SECONDS = 30


def show(title: str, request: str, response: httpx.Response) -> Any:
    body = response.json() if response.content else None
    print(f"### {title}\n\n{request}\n\nHTTP {response.status_code}\n")
    print(json.dumps(body, ensure_ascii=False, indent=2), "\n", flush=True)
    return body


async def wait_webhook(receiver: httpx.AsyncClient, payment_id: str) -> httpx.Response:
    deadline = time.monotonic() + FINAL_WAIT_SECONDS
    while time.monotonic() < deadline:
        response = await receiver.get(f"/webhooks/{payment_id}")
        if response.status_code == 200 and response.json()["accepted"]:
            return response
        await asyncio.sleep(0.5)
    raise SystemExit(f"✗ webhook для {payment_id} не пришёл за {FINAL_WAIT_SECONDS} сек")


async def main() -> None:
    settings = get_settings()
    headers = {"X-API-Key": settings.api_key.get_secret_value()}
    key = f"order-{uuid.uuid4().hex[:8]}"
    body = {
        "amount": "1500.00",
        "currency": "RUB",
        "description": "Заказ 42",
        "metadata": {"order_id": 42},
        "webhook_url": f"{settings.receiver_base_url}/webhook",
    }
    post = f"POST /api/v1/payments, Idempotency-Key: {key}\n{json.dumps(body, ensure_ascii=False)}"
    async with (
        httpx.AsyncClient(base_url=settings.api_base_url, headers=headers, timeout=5) as api,
        httpx.AsyncClient(base_url=settings.receiver_base_url, timeout=5) as receiver,
    ):
        idem = {"Idempotency-Key": key}
        created = show("Создание: 202", post, await api.post("/api/v1/payments", json=body, headers=idem))
        payment_id = created["payment_id"]
        show("Повтор с тем же ключом и телом: 202", post, await api.post("/api/v1/payments", json=body, headers=idem))
        other = body | {"amount": "2000.00"}
        conflict = await api.post("/api/v1/payments", json=other, headers=idem)
        show("Тот же ключ, другая сумма: 409", "amount 2000.00", conflict)
        invalid = body | {"amount": "0", "currency": "GBP"}
        show(
            "Невалидное тело: 422",
            "amount 0, currency GBP",
            await api.post("/api/v1/payments", json=invalid, headers={"Idempotency-Key": f"{key}-bad"}),
        )
        show(
            "Без X-API-Key: 401",
            "без заголовка",
            await api.post("/api/v1/payments", json=body, headers={"X-API-Key": "", **idem}),
        )
        missing = uuid.uuid4()
        show("Неизвестный платёж: 404", f"GET /api/v1/payments/{missing}", await api.get(f"/api/v1/payments/{missing}"))
        webhook = await wait_webhook(receiver, payment_id)
        read = await api.get(f"/api/v1/payments/{payment_id}")
        show("Платёж после обработки: 200", f"GET /api/v1/payments/{payment_id}", read)
        show("Webhook, принятый демо-получателем", f"GET /webhooks/{payment_id}", webhook)
    print(f"Вывод: примеры собраны, платёж {payment_id}.")


if __name__ == "__main__":
    asyncio.run(main())
