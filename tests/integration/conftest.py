"""Integration-тесты идут против поднятого compose (make app-up): api, consumer, брокер, получатель webhook."""

import asyncio
import json
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any
from uuid import uuid4

import aio_pika
import httpx
import pytest

from app.core.config import Settings, get_settings

# итог платежа: relay до 1 сек, шлюз до 5 сек, webhook и повторы; с запасом
WAIT_SECONDS = 30


@pytest.fixture(scope="session")
def settings() -> Settings:
    return get_settings()


@pytest.fixture
async def api(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    headers = {"X-API-Key": settings.api_key.get_secret_value()}
    async with httpx.AsyncClient(base_url=settings.api_base_url, headers=headers, timeout=5) as client:
        yield client


@pytest.fixture
async def receiver(settings: Settings) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(base_url=settings.receiver_base_url, timeout=5) as client:
        yield client


@pytest.fixture
async def channel(settings: Settings) -> AsyncIterator[aio_pika.abc.AbstractChannel]:
    async with await aio_pika.connect(settings.rabbitmq_url) as connection:
        yield await connection.channel(publisher_confirms=True)


async def wait_for[T](check: Callable[[], Awaitable[T | None]], what: str) -> T:
    """Повторять check, пока он не вернёт значение. Нет за WAIT_SECONDS: тест падает."""
    try:
        return await asyncio.wait_for(_poll(check), WAIT_SECONDS)
    except TimeoutError:
        raise AssertionError(f"не дождались за {WAIT_SECONDS} сек: {what}") from None


async def _poll[T](check: Callable[[], Awaitable[T | None]]) -> T:
    while (result := await check()) is None:
        await asyncio.sleep(0.3)
    return result


async def create_payment(api: httpx.AsyncClient, webhook_url: str) -> str:
    body = {"amount": "10.00", "currency": "RUB", "description": "integration", "webhook_url": webhook_url}
    response = await api.post("/api/v1/payments", json=body, headers={"Idempotency-Key": str(uuid4())})
    assert response.status_code == 202, response.text
    return str(response.json()["payment_id"])


async def publish(channel: aio_pika.abc.AbstractChannel, body: bytes, queue: str, **options: Any) -> None:
    exchange = await channel.get_exchange("payments", ensure=False)
    message = aio_pika.Message(body, delivery_mode=aio_pika.DeliveryMode.PERSISTENT, **options)
    await exchange.publish(message, routing_key=queue, mandatory=True)


async def take_from_dlq(
    channel: aio_pika.abc.AbstractChannel, marker: bytes
) -> aio_pika.abc.AbstractIncomingMessage | None:
    """Забрать из DLQ первое сообщение, в теле которого есть marker. Остальные вернуть в очередь."""
    queue = await channel.get_queue("payments.new.dlq", ensure=False)
    found = None
    others = []
    while (message := await queue.get(no_ack=False, fail=False)) is not None:
        if found is None and marker in message.body:
            found = message
        else:
            others.append(message)
    for message in others:
        await message.nack(requeue=True)
    if found is not None:
        await found.ack()
    return found


def event_body(payment_id: str) -> bytes:
    return json.dumps(
        {
            "event_id": str(uuid4()),
            "event_type": "payment.created",
            "payment_id": payment_id,
            "occurred_at": "2026-01-01T00:00:00Z",
        }
    ).encode()
