"""Сценарии клиентов. Каждый сценарий делает запросы и сверяет ответы с ожидаемыми."""

import asyncio
import time
import uuid
from collections.abc import Awaitable, Callable

from session import PAYMENTS, ClientSession


async def create(session: ClientSession) -> None:
    """Обычный платёж: создать, дождаться итогового статуса и webhook с тем же статусом."""
    started = time.monotonic()
    created = await session.post(session.new_body(), str(uuid.uuid4()), expected=202)
    session.check(created.get("status") == "pending", f"статус при создании {created.get('status')}")
    final = await session.wait_final(str(created.get("payment_id")), started)
    if final is not None:
        await session.wait_webhook(final, started)


async def replay(session: ClientSession) -> None:
    """Повтор с тем же ключом и телом: тот же платёж."""
    body, key = session.new_body(), str(uuid.uuid4())
    first = await session.post(body, key, expected=202)
    second = await session.post(body, key, expected=202)
    session.check(first.get("payment_id") == second.get("payment_id"), "повтор вернул другой payment_id")


async def conflict(session: ClientSession) -> None:
    """Тот же ключ, другая сумма: 409."""
    body, key = session.new_body(), str(uuid.uuid4())
    await session.post(body, key, expected=202)
    await session.post({**body, "amount": "0.01"}, key, expected=409)


async def race(session: ClientSession) -> None:
    """Два одновременных запроса с одним ключом: один платёж."""
    body, key = session.new_body(), str(uuid.uuid4())
    first, second = await asyncio.gather(session.post(body, key, expected=202), session.post(body, key, expected=202))
    session.check(first.get("payment_id") == second.get("payment_id"), "гонка создала два платежа")


async def invalid(session: ClientSession) -> None:
    """Невалидная сумма: 422."""
    await session.post({**session.new_body(), "amount": "-1"}, str(uuid.uuid4()), expected=422)


async def unauthorized(session: ClientSession) -> None:
    """Без X-API-Key: 401."""
    await session.post(session.new_body(), str(uuid.uuid4()), expected=401, with_api_key=False)


async def not_found(session: ClientSession) -> None:
    """Чужой и неверный payment_id: 404."""
    await session.get(f"{PAYMENTS}/{uuid.uuid4()}", expected=404)
    await session.get(f"{PAYMENTS}/not-a-uuid", expected=404)


# сценарий: вес в смеси
SCENARIOS: dict[str, tuple[Callable[[ClientSession], Awaitable[None]], int]] = {
    "create": (create, 50),
    "replay": (replay, 10),
    "conflict": (conflict, 10),
    "race": (race, 10),
    "invalid": (invalid, 10),
    "unauthorized": (unauthorized, 5),
    "not_found": (not_found, 5),
}
