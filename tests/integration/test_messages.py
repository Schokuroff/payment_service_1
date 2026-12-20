"""Сценарии брокера, которых нет в имитаторе: S14, S15, три попытки и перенос из DLQ (ADR-0004, ADR-0008, ADR-0018)."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import uuid4

import aio_pika
import httpx

from app.core.config import Settings
from tests.integration.conftest import create_payment, event_body, publish, take_from_dlq, wait_for

Incoming = aio_pika.abc.AbstractIncomingMessage


def dlq_lookup(channel: aio_pika.abc.AbstractChannel, marker: str) -> Callable[[], Awaitable[Incoming | None]]:
    async def check() -> Incoming | None:
        return await take_from_dlq(channel, marker.encode())

    return check


async def webhooks_of(receiver: httpx.AsyncClient, payment_id: str) -> dict[str, Any] | None:
    response = await receiver.get(f"/webhooks/{payment_id}")
    return response.json() if response.status_code == 200 else None


async def test_s15_unparseable_message_goes_to_dlq(channel: aio_pika.abc.AbstractChannel) -> None:
    body = f"not json {uuid4()}"

    await publish(channel, body.encode(), "payments.new", message_id=str(uuid4()))

    message = await wait_for(dlq_lookup(channel, body), "неразобранное сообщение в DLQ")
    assert "attempt" not in message.headers


async def test_s14_duplicate_message_does_not_process_again(
    api: httpx.AsyncClient, receiver: httpx.AsyncClient, channel: aio_pika.abc.AbstractChannel, settings: Settings
) -> None:
    payment_id = await create_payment(api, f"{settings.receiver_base_url}/webhook")
    await wait_for(lambda: webhooks_of(receiver, payment_id), "первый webhook")
    first = (await api.get(f"/api/v1/payments/{payment_id}")).json()

    # дубль события, как если бы relay опубликовал его повторно
    await publish(channel, event_body(payment_id), "payments.new", message_id=str(uuid4()))
    # повторная обработка заняла бы время шлюза: ждём дольше него
    await asyncio.sleep(settings.gateway_max_delay_seconds + 2)

    second = (await api.get(f"/api/v1/payments/{payment_id}")).json()
    assert (second["status"], second["processed_at"]) == (first["status"], first["processed_at"])
    webhooks = await webhooks_of(receiver, payment_id)
    assert webhooks is not None
    assert webhooks["deliveries"] == 1


async def test_three_failed_attempts_then_dlq_and_redrive_gets_one_attempt(
    api: httpx.AsyncClient, channel: aio_pika.abc.AbstractChannel, settings: Settings
) -> None:
    # у получателя нет такого пути: 404, webhook не доставлен ни разу
    payment_id = await create_payment(api, f"{settings.receiver_base_url}/missing")

    dead = await wait_for(dlq_lookup(channel, payment_id), "сообщение в DLQ после трёх попыток")
    assert dead.headers["attempt"] == 3
    payment = (await api.get(f"/api/v1/payments/{payment_id}")).json()
    # статус записан на первой попытке, повторы только отправляли webhook
    assert payment["status"] in {"succeeded", "failed"}

    # перенос вручную с теми же заголовками: одна попытка, снова DLQ
    await publish(channel, dead.body, "payments.new", message_id=dead.message_id, headers=dict(dead.headers))
    redriven = await wait_for(dlq_lookup(channel, payment_id), "перенесённое сообщение снова в DLQ")
    assert redriven.headers["attempt"] == 3
