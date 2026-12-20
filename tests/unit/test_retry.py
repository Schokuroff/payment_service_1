"""Номер попытки и выбор очереди повтора (ADR-0004)."""

from dataclasses import dataclass, field
from typing import Any

import pytest

from app.consumer.retry import attempt_of, reschedule


@dataclass
class FakeMessage:
    headers: dict[str, Any]
    body: bytes = b"{}"
    message_id: str = "m-1"
    settled: list[str] = field(default_factory=list)

    async def ack(self) -> None:
        self.settled.append("ack")

    async def nack(self, requeue: bool) -> None:
        self.settled.append(f"nack requeue={requeue}")


@dataclass
class FakeBroker:
    fail: bool = False
    published: list[dict[str, Any]] = field(default_factory=list)

    async def publish(self, body: bytes, **options: Any) -> None:
        if self.fail:
            raise RuntimeError("брокер не подтвердил")
        self.published.append(options)


@pytest.mark.parametrize(
    ("headers", "attempt"),
    [({}, 1), ({"attempt": 2}, 2), ({"attempt": "3"}, 3), ({"attempt": "x"}, 1), ({"attempt": 0}, 1)],
)
def test_attempt_of(headers: dict[str, Any], attempt: int) -> None:
    assert attempt_of(FakeMessage(headers)) == attempt  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("attempt", "queue", "next_attempt"),
    [(1, "payments.new.retry.1s", 2), (2, "payments.new.retry.2s", 3), (3, "payments.new.dlq", 3)],
)
async def test_failed_attempt_goes_to_next_queue(attempt: int, queue: str, next_attempt: int) -> None:
    broker, message = FakeBroker(), FakeMessage({"attempt": attempt, "x-death": [{}], "trace": "t"})

    await reschedule(broker, message, attempt)  # type: ignore[arg-type]

    [options] = broker.published
    assert options["routing_key"] == queue
    # служебные x-* заголовки брокера не копируются
    assert options["headers"] == {"attempt": next_attempt, "trace": "t"}
    assert options["mandatory"] is True
    assert message.settled == ["ack"]


async def test_unconfirmed_publish_returns_message_to_queue() -> None:
    message = FakeMessage({"attempt": 1})

    await reschedule(FakeBroker(fail=True), message, 1)  # type: ignore[arg-type]

    assert message.settled == ["nack requeue=True"]
