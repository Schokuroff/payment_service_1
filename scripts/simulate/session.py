"""Один прогон сценария: HTTP-запросы с записью каждого в журнал и сверкой с ожидаемым."""

import asyncio
import json
import random
import time
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import IO, Any

import httpx

PAYMENTS = "/api/v1/payments"
FINAL_STATUSES = {"succeeded", "failed"}


@dataclass
class Record:
    client: int
    scenario: str
    run: str
    method: str
    path: str
    expected: int
    status: int
    latency_ms: float
    ok: bool
    payment_id: str | None
    note: str
    ts: str = field(default_factory=lambda: datetime.now(UTC).isoformat().replace("+00:00", "Z"))


@dataclass
class Final:
    """Итог платежа: статус и время от создания до итогового статуса."""

    payment_id: str
    status: str
    seconds: float
    webhook_seconds: float | None = None
    webhook_deliveries: int = 0


@dataclass
class Shared:
    """Общее для всех клиентов: HTTP-клиент, журнал, собранные результаты, параметры."""

    http: httpx.AsyncClient
    journal: IO[str]
    api_key: str
    receiver_url: str
    final_timeout: float
    poll_interval: float
    records: list[Record] = field(default_factory=list)
    finals: list[Final] = field(default_factory=list)


@dataclass
class ClientSession:
    shared: Shared
    rng: random.Random
    client: int
    scenario: str
    run: str = field(default_factory=lambda: str(uuid.uuid4()))
    failures: list[str] = field(default_factory=list)

    def new_body(self) -> dict[str, Any]:
        return {
            "amount": f"{self.rng.randint(1, 100_000)}.{self.rng.randint(0, 99):02d}",
            "currency": self.rng.choice(["RUB", "USD", "EUR"]),
            "description": f"Заказ {self.rng.randint(1000, 9999)}",
            "metadata": {"order_id": str(uuid.uuid4()), "source": "simulator"},
            "webhook_url": f"{self.shared.receiver_url}/webhook",
        }

    async def post(self, body: dict[str, Any], key: str, expected: int, with_api_key: bool = True) -> dict[str, Any]:
        headers = {"Idempotency-Key": key}
        if with_api_key:
            headers["X-API-Key"] = self.shared.api_key
        return await self._send("POST", PAYMENTS, expected, json=body, headers=headers)

    async def get(self, path: str, expected: int) -> dict[str, Any]:
        return await self._send("GET", path, expected, headers={"X-API-Key": self.shared.api_key})

    async def wait_final(self, payment_id: str, started: float) -> Final | None:
        """Опрашивать платёж, пока статус не итоговый. None: не дождались."""
        while time.monotonic() - started < self.shared.final_timeout:
            status = (await self.get(f"{PAYMENTS}/{payment_id}", expected=200)).get("status")
            if status in FINAL_STATUSES:
                final = Final(payment_id, str(status), time.monotonic() - started)
                self.shared.finals.append(final)
                return final
            await asyncio.sleep(self.shared.poll_interval)
        self.failures.append(f"нет итогового статуса за {self.shared.final_timeout:.0f} сек")
        return None

    async def wait_webhook(self, final: Final, started: float) -> None:
        """Опрашивать получателя, пока он не примет webhook; сверить статус и подпись."""
        url = f"{self.shared.receiver_url}/webhooks/{final.payment_id}"
        while time.monotonic() - started < self.shared.final_timeout:
            received = await self._send("GET", url, expected=0)
            if received.get("accepted"):
                final.webhook_seconds = time.monotonic() - started
                final.webhook_deliveries = int(received.get("deliveries", 0))
                self.check(
                    received.get("status") == final.status, f"webhook {received.get('status')}, статус {final.status}"
                )
                self.check(bool(received.get("signature_valid")), "подпись webhook неверна")
                return
            await asyncio.sleep(self.shared.poll_interval)
        self.failures.append(f"webhook не принят за {self.shared.final_timeout:.0f} сек")

    def check(self, condition: bool, note: str) -> None:
        if not condition:
            self.failures.append(note)

    async def _send(self, method: str, path: str, expected: int, **kwargs: Any) -> dict[str, Any]:
        started = time.perf_counter()
        response = await self.shared.http.request(method, path, **kwargs)
        latency_ms = round((time.perf_counter() - started) * 1000, 2)
        body = response.json() if response.content else {}
        body = body if isinstance(body, dict) else {}
        # expected=0: опрос, код не сверяется
        ok = expected == 0 or response.status_code == expected
        if not ok:
            self.failures.append(f"{method} {path}: {response.status_code}, ожидался {expected}")
        note = "" if ok else json.dumps(body, ensure_ascii=False)[:300]
        record = Record(
            self.client,
            self.scenario,
            self.run,
            method,
            path,
            expected,
            response.status_code,
            latency_ms,
            ok,
            body.get("payment_id"),
            note,
        )
        self.shared.records.append(record)
        self.shared.journal.write(json.dumps(asdict(record), ensure_ascii=False) + "\n")
        return body
