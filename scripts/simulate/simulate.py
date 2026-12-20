"""Имитатор клиентов: N клиентов параллельно гоняют сценарии против api, каждый запрос пишется в журнал.

Запуск: make app-simulate. Скрипт подключается томом, в образ не входит. Параметры: SIMULATOR_* в .env.example.
"""

import asyncio
import random
import statistics
import time
from collections import Counter
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from scenarios import SCENARIOS
from session import ClientSession, Final, Record, Shared

from app.core.config import get_settings

# runs/app-simulate с хоста, монтирует make app-simulate
JOURNAL_DIR = Path("/journal")


class SimulatorSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIMULATOR_", env_file=None, extra="ignore", frozen=True)

    clients: int = Field(gt=0, description="Сколько клиентов работают параллельно")
    scenarios_per_client: int = Field(gt=0, description="Сколько сценариев выполняет каждый клиент")
    seed: int = Field(description="Зерно случайных чисел: одинаковое зерно даёт одинаковую смесь сценариев")
    http_timeout_seconds: float = Field(gt=0, description="Таймаут одного HTTP-запроса")
    final_status_timeout_seconds: float = Field(gt=0, description="Сколько ждать итогового статуса платежа")
    poll_interval_seconds: float = Field(gt=0, description="Пауза между запросами статуса")


def pick_scenarios(rng: random.Random, count: int) -> list[str]:
    names = list(SCENARIOS)
    weights = [SCENARIOS[name][1] for name in names]
    return rng.choices(names, weights=weights, k=count)


@dataclass
class Simulation:
    """Общее для всех клиентов одного прогона."""

    shared: Shared
    sim: SimulatorSettings
    outcomes: list[tuple[str, list[str]]] = field(default_factory=list)
    progress: Counter[str] = field(default_factory=Counter)

    async def run_client(self, client: int, plan: list[str]) -> None:
        rng = random.Random(self.sim.seed * 1000 + client)
        for name in plan:
            session = ClientSession(self.shared, rng, client, name)
            try:
                await SCENARIOS[name][0](session)
            except httpx.HTTPError as error:
                session.failures.append(f"{type(error).__name__}: {error}")
            self.outcomes.append((name, session.failures))
            self.progress["done"] += 1


@asynccontextmanager
async def progress_printer(progress: Counter[str], total: int) -> AsyncIterator[None]:
    started = time.monotonic()

    async def report() -> None:
        while True:
            await asyncio.sleep(1)
            print(
                f"  … готово {progress['done']} из {total} сценариев, {time.monotonic() - started:.0f} сек", flush=True
            )

    task = asyncio.create_task(report())
    yield
    task.cancel()


def percentile(values: list[float], share: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * share))]


def print_table(headers: list[str], rows: list[list[str]]) -> None:
    widths = [max(len(str(cell)) for cell in column) for column in zip(headers, *rows, strict=False)]
    for row in [headers, ["-" * width for width in widths], *rows]:
        print("  ".join(str(cell).ljust(width) for cell, width in zip(row, widths, strict=True)))
    print()


def print_finals(finals: list[Final]) -> None:
    if not finals:
        return
    print("Итоговые статусы (сценарий create)")
    statuses = Counter(final.status for final in finals)
    print_table(
        ["статус", "платежей", "доля"],
        [[status, str(count), f"{count / len(finals):.0%}"] for status, count in sorted(statuses.items())],
    )
    print("Время от создания платежа, сек (цель ТЗ для webhook: не позже 15)")
    rows = [
        timing_row("итоговый статус", [final.seconds for final in finals]),
        timing_row("webhook принят", [final.webhook_seconds for final in finals if final.webhook_seconds is not None]),
    ]
    print_table(["событие", "платежей", "min", "p50", "p95", "max"], [row for row in rows if row])
    attempts = Counter(final.webhook_deliveries for final in finals if final.webhook_seconds is not None)
    print("Доставок webhook до успеха")
    print_table(["доставок", "платежей"], [[str(number), str(count)] for number, count in sorted(attempts.items())])


def timing_row(name: str, values: list[float]) -> list[str]:
    if not values:
        return []
    return [
        name,
        str(len(values)),
        f"{min(values):.1f}",
        f"{statistics.median(values):.1f}",
        f"{percentile(values, 0.95):.1f}",
        f"{max(values):.1f}",
    ]


def print_summary(records: list[Record], outcomes: list[tuple[str, list[str]]], elapsed: float) -> int:
    print("\nСценарии")
    rows = []
    for name in SCENARIOS:
        runs = [failures for scenario, failures in outcomes if scenario == name]
        rows.append(
            [name, str(len(runs)), str(sum(not failures for failures in runs)), str(sum(bool(f) for f in runs))]
        )
    print_table(["сценарий", "всего", "совпало", "не совпало"], rows)

    print("Коды ответов: ожидался → получен")
    codes = Counter((record.method, record.expected, record.status) for record in records)
    print_table(
        ["метод", "ожидался", "получен", "запросов"],
        [[method, str(exp), str(got), str(count)] for (method, exp, got), count in sorted(codes.items())],
    )

    print("Задержка, мс")
    rows = []
    for method in ("POST", "GET"):
        values = [record.latency_ms for record in records if record.method == method]
        if values:
            rows.append(
                [
                    method,
                    str(len(values)),
                    f"{min(values):.1f}",
                    f"{statistics.median(values):.1f}",
                    f"{percentile(values, 0.95):.1f}",
                    f"{max(values):.1f}",
                ]
            )
    print_table(["метод", "запросов", "min", "p50", "p95", "max"], rows)

    failed = [(name, failures) for name, failures in outcomes if failures]
    for name, failures in failed[:10]:
        print(f"✗ {name}: {'; '.join(failures)}")
    payments = len({record.payment_id for record in records if record.payment_id and record.status == 202})
    rps = len(records) / elapsed if elapsed else 0
    print(
        f"\nВывод: сценариев {len(outcomes)}, совпало {len(outcomes) - len(failed)}, не совпало {len(failed)}; "
        f"запросов {len(records)} ({rps:.0f} в сек), платежей {payments}, время {elapsed:.1f} сек."
    )
    return 1 if failed else 0


async def main() -> int:
    settings, sim = get_settings(), SimulatorSettings()  # type: ignore[call-arg]
    rng = random.Random(sim.seed)
    plans = [pick_scenarios(rng, sim.scenarios_per_client) for _ in range(sim.clients)]
    total = sim.clients * sim.scenarios_per_client
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    journal_path = JOURNAL_DIR / f"requests-{stamp}.jsonl"
    print(
        f"Имитация клиентов: {sim.clients} клиентов × {sim.scenarios_per_client} сценариев = {total}, "
        f"api {settings.api_base_url}, seed {sim.seed}"
    )
    print(f"Смесь: {dict(Counter(name for plan in plans for name in plan))}")

    progress: Counter[str] = Counter()
    started = time.monotonic()
    async with (
        httpx.AsyncClient(base_url=settings.api_base_url, timeout=sim.http_timeout_seconds) as http,
        progress_printer(progress, total),
    ):
        with journal_path.open("w", encoding="utf-8") as journal:
            shared = Shared(
                http,
                journal,
                settings.api_key.get_secret_value(),
                settings.receiver_base_url,
                sim.final_status_timeout_seconds,
                sim.poll_interval_seconds,
            )
            run = Simulation(shared, sim, progress=progress)
            await asyncio.gather(*(run.run_client(client, plan) for client, plan in enumerate(plans, start=1)))
    elapsed = time.monotonic() - started
    print(f"Журнал запросов: runs/app-simulate/{journal_path.name}, строк {len(shared.records)}")
    print_finals(shared.finals)
    return print_summary(shared.records, run.outcomes, elapsed)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
