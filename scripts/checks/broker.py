"""Проверка брокера, relay и consumer: топология, outbox опубликован, очереди разобраны, платежи обработаны.

Запуск: make app-check-broker, лучше после make app-simulate. Ожидания взяты из architecture.md, раздел «Брокер»,
а не из кода сервиса: так проверка ловит расхождение кода с документом.
"""

import asyncio
from typing import Any
from urllib.parse import quote

import aio_pika
import httpx
import sql
from common import Steps, postgres, table
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from app.core.config import get_settings

EXCHANGE = "payments"
# x-queue-type: FastStream явно объявляет тип очереди classic
DLX = {"x-dead-letter-exchange": EXCHANGE, "x-queue-type": "classic"}
EXPECTED_QUEUES: dict[str, dict[str, Any]] = {
    "payments.new": {**DLX, "x-dead-letter-routing-key": "payments.new.dlq"},
    "payments.new.retry.1s": {**DLX, "x-dead-letter-routing-key": "payments.new", "x-message-ttl": 1000},
    "payments.new.retry.2s": {**DLX, "x-dead-letter-routing-key": "payments.new", "x-message-ttl": 2000},
    "payments.new.dlq": {"x-queue-type": "classic"},
}
# relay публикует раз в OUTBOX_POLL_INTERVAL_SECONDS: подождать, пока outbox опустеет
PENDING_WAIT_SECONDS = 10
# consumer: до 10 платежей по 2-5 сек одновременно, плюс повторы 1 и 2 сек
DRAIN_WAIT_SECONDS = 120


class CheckSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="RABBITMQ_", env_file=None, extra="ignore", frozen=True)

    management_port: int = Field(gt=0, lt=65536, description="Порт HTTP API management внутри сети compose")


def management() -> httpx.AsyncClient:
    settings = get_settings()
    port = CheckSettings().management_port  # type: ignore[call-arg]
    return httpx.AsyncClient(
        base_url=f"http://{settings.rabbitmq_host}:{port}/api",
        auth=(settings.rabbitmq_user, settings.rabbitmq_password.get_secret_value()),
        timeout=5,
    )


def vhost() -> str:
    return quote(get_settings().rabbitmq_vhost, safe="")


async def fetch(path: str) -> Any:
    async with management() as client:
        return (await client.get(path)).raise_for_status().json()


async def check_exchange() -> str:
    exchange = await fetch(f"/exchanges/{vhost()}/{EXCHANGE}")
    actual = (exchange["type"], exchange["durable"])
    if actual != ("direct", True):
        raise AssertionError(f"тип и durable {actual}, ожидается ('direct', True)")
    return f"{EXCHANGE}: direct, durable"


async def check_queues() -> str:
    queues = {queue["name"]: queue for queue in await fetch(f"/queues/{vhost()}")}
    rows, wrong = [], []
    for name, arguments in EXPECTED_QUEUES.items():
        queue = queues.get(name)
        ok = queue is not None and queue["durable"] and queue["arguments"] == arguments
        rows.append(
            [
                name,
                "да" if queue else "нет",
                str(queue["arguments"] if queue else ""),
                str(queue.get("messages", 0) if queue else ""),
                "✓" if ok else "✗",
            ]
        )
        if not ok:
            wrong.append(name)
    print(table(["очередь", "есть", "аргументы", "сообщений (HTTP API, с задержкой)", ""], rows))
    if wrong:
        raise AssertionError(f"не совпали: {wrong}")
    return f"очередей {len(EXPECTED_QUEUES)}, все durable, аргументы совпали"


async def check_bindings() -> str:
    bindings = await fetch(f"/exchanges/{vhost()}/{EXCHANGE}/bindings/source")
    actual = {(binding["destination"], binding["routing_key"]) for binding in bindings}
    expected = {(name, name) for name in EXPECTED_QUEUES}
    if actual != expected:
        raise AssertionError(f"лишние {sorted(actual - expected)}, нет {sorted(expected - actual)}")
    return f"привязок {len(actual)}: routing key равен имени очереди"


async def outbox_stats() -> Any:
    async with postgres(get_settings()) as connection:
        return await connection.fetchrow(sql.OUTBOX_STATS)


async def check_outbox() -> str:
    stats = await outbox_stats()
    for _ in range(PENDING_WAIT_SECONDS):
        if stats["pending"] == 0:
            break
        await asyncio.sleep(1)
        stats = await outbox_stats()
    if stats["pending"]:
        raise AssertionError(f"не опубликовано {stats['pending']} из {stats['total']} за {PENDING_WAIT_SECONDS} сек")
    if not stats["total"]:
        return "outbox пуст: запустите make app-simulate перед проверкой"
    return (
        f"записей {stats['total']}, опубликовано {stats['published']}, ждут 0; задержка публикации, сек: "
        f"min {stats['delay_min']:.2f}, p50 {stats['delay_p50']:.2f}, max {stats['delay_max']:.2f}"
    )


async def message_count(channel: aio_pika.abc.AbstractChannel, queue: str) -> int:
    # счётчик из AMQP точный; в HTTP API он обновляется раз в несколько секунд
    declared = await channel.declare_queue(queue, passive=True)
    return declared.declaration_result.message_count or 0


async def queue_counts() -> dict[str, int]:
    async with (
        await aio_pika.connect(get_settings().rabbitmq_url, timeout=5) as connection,
        connection.channel() as channel,
    ):
        return {name: await message_count(channel, name) for name in EXPECTED_QUEUES}


async def check_queues_drained() -> str:
    """payments.new и retry-очереди пустеют: consumer разобрал всё, повторы закончились."""
    in_work = ["payments.new", "payments.new.retry.1s", "payments.new.retry.2s"]
    counts = await queue_counts()
    for _ in range(DRAIN_WAIT_SECONDS):
        if not any(counts[name] for name in in_work):
            break
        await asyncio.sleep(1)
        counts = await queue_counts()
    print(table(["очередь", "сообщений"], [[name, str(count)] for name, count in counts.items()]))
    left = {name: counts[name] for name in in_work if counts[name]}
    if left:
        raise AssertionError(f"не разобрано за {DRAIN_WAIT_SECONDS} сек: {left}")
    return f"payments.new и retry пусты; в DLQ {counts['payments.new.dlq']}"


async def check_payments() -> str:
    async with postgres(get_settings()) as connection:
        rows = await connection.fetch(sql.PAYMENT_STATS)
    print(
        table(
            ["статус", "платежей", "webhook доставлен", "обработка p50, сек", "обработка max, сек"],
            [
                [
                    row["status"],
                    str(row["payments"]),
                    str(row["webhook_sent"]),
                    f"{row['processing_p50'] or 0:.1f}",
                    f"{row['processing_max'] or 0:.1f}",
                ]
                for row in rows
            ],
        )
    )
    by_status = {row["status"]: row["payments"] for row in rows}
    if by_status.get("pending"):
        raise AssertionError(f"остались pending: {by_status['pending']}")
    return f"платежей {sum(by_status.values())}: " + ", ".join(
        f"{status} {count}" for status, count in by_status.items()
    )


async def main() -> int:
    steps = Steps("Проверка брокера, relay и consumer")
    await steps.run("Exchange", check_exchange)
    await steps.run("Очереди и аргументы", check_queues)
    await steps.run("Привязки", check_bindings)
    await steps.run("Outbox опубликован", check_outbox)
    await steps.run("Очереди разобраны", check_queues_drained)
    await steps.run("Платежи обработаны", check_payments)
    return steps.summary()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
