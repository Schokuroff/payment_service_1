"""Нагрузка: ровный поток платежей с заданной частотой, проверка цели ADR-0009 (webhook не позже 15 сек).

Запуск: make app-load. Платёж идёт сценарием create имитатора: создать, дождаться статуса и webhook.
"""

import asyncio
import random
import time
from collections import Counter
from datetime import UTC, datetime

import httpx
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from scenarios import create
from session import ClientSession, Shared
from simulate import JOURNAL_DIR, SimulatorSettings, print_finals, progress_printer

from app.core.config import get_settings

# цель ТЗ в трактовке ADR-0009
WEBHOOK_TARGET_SECONDS = 15


class LoadSettings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="SIMULATOR_LOAD_", env_file=None, extra="ignore", frozen=True)

    rate_per_minute: int = Field(gt=0, description="Сколько платежей создавать в минуту")
    duration_seconds: int = Field(gt=0, description="Сколько секунд создавать платежи")


async def one_payment(
    shared: Shared, rng: random.Random, number: int, failures: list[str], progress: Counter[str]
) -> None:
    session = ClientSession(shared, rng, number, "load")
    try:
        await create(session)
    except httpx.HTTPError as error:
        session.failures.append(f"{type(error).__name__}: {error}")
    failures.extend(session.failures)
    progress["done"] += 1


async def steady_stream(
    shared: Shared, load: LoadSettings, total: int, seed: int, failures: list[str], progress: Counter[str]
) -> None:
    """Запускать платёж каждые 60 / rate сек, не дожидаясь предыдущих."""
    rng = random.Random(seed)
    interval = 60 / load.rate_per_minute
    started = time.monotonic()
    tasks = []
    for number in range(total):
        # по расписанию от старта: задержка одного запуска не сдвигает остальные
        await asyncio.sleep(max(0.0, started + number * interval - time.monotonic()))
        tasks.append(asyncio.create_task(one_payment(shared, rng, number, failures, progress)))
    await asyncio.gather(*tasks)


def verdict(shared: Shared, total: int, failures: list[str], elapsed: float) -> int:
    delays = [final.webhook_seconds for final in shared.finals if final.webhook_seconds is not None]
    on_time = sum(1 for seconds in delays if seconds <= WEBHOOK_TARGET_SECONDS)
    for failure in failures[:10]:
        print(f"✗ {failure}")
    passed = on_time == total and not failures
    mark = "✓" if passed else "✗"
    print(
        f"\n{mark} Вывод: платежей {total}, webhook не позже {WEBHOOK_TARGET_SECONDS} сек у {on_time} из {total}, "
        f"ошибок {len(failures)}, время {elapsed:.1f} сек."
    )
    return 0 if passed else 1


async def main() -> int:
    settings, sim, load = get_settings(), SimulatorSettings(), LoadSettings()  # type: ignore[call-arg]
    total = load.rate_per_minute * load.duration_seconds // 60
    stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H-%M-%SZ")
    journal_path = JOURNAL_DIR / f"load-{stamp}.jsonl"
    print(
        f"Нагрузка: {load.rate_per_minute} платежей в минуту, {load.duration_seconds} сек, всего {total}, "
        f"api {settings.api_base_url}"
    )

    failures: list[str] = []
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
            await steady_stream(shared, load, total, sim.seed, failures, progress)
    elapsed = time.monotonic() - started
    print(f"Журнал запросов: runs/app-load/{journal_path.name}, строк {len(shared.records)}")
    print_finals(shared.finals)
    return verdict(shared, total, failures, elapsed)


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
