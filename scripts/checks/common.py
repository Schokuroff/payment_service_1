"""Общее для проверок: шаги с итогом и временем, подключение к PostgreSQL."""

import time
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import asyncpg

from app.core.config import Settings


@asynccontextmanager
async def postgres(settings: Settings) -> AsyncIterator[asyncpg.Connection]:
    pool = asyncpg.create_pool(
        host=settings.db_host,
        port=settings.db_port,
        user=settings.db_user,
        password=settings.db_password.get_secret_value(),
        database=settings.db_name,
        min_size=1,
        max_size=1,
        timeout=5,
    )
    async with pool, pool.acquire() as connection:
        yield connection


@asynccontextmanager
async def rolled_back(connection: asyncpg.Connection) -> AsyncIterator[None]:
    """Транзакция, которая всегда откатывается: пробные данные не остаются."""
    transaction = connection.transaction()
    await transaction.start()
    try:
        yield
    finally:
        await transaction.rollback()


class Steps:
    def __init__(self, title: str) -> None:
        self.title = title
        self.results: list[tuple[str, bool]] = []
        print(title, flush=True)

    async def run(self, name: str, check: Callable[[], Awaitable[str]]) -> None:
        print(f"→ {name}", flush=True)
        started = time.monotonic()
        try:
            detail, ok = await check(), True
        except Exception as error:  # noqa: BLE001
            detail, ok = f"{type(error).__name__}: {error}", False
        print(f"{'✓' if ok else '✗'} {name} ({time.monotonic() - started:.2f} сек): {detail}", flush=True)
        self.results.append((name, ok))

    def summary(self) -> int:
        passed = sum(ok for _, ok in self.results)
        width = max(len(name) for name, _ in self.results) + 2
        print()
        print(f"{'Проверка':<{width}} Итог")
        for name, ok in self.results:
            print(f"{name:<{width}} {'✓' if ok else '✗'}")
        print()
        print(f"Вывод: {self.title.lower()}, пройдено {passed} из {len(self.results)}.")
        return 0 if passed == len(self.results) else 1


def table(headers: list[str], rows: list[list[str]]) -> str:
    widths = [max(len(str(cell)) for cell in column) for column in zip(headers, *rows, strict=False)]
    lines = [
        " | ".join(str(cell).ljust(width) for cell, width in zip(row, widths, strict=True)) for row in [headers, *rows]
    ]
    lines.insert(1, "-+-".join("-" * width for width in widths))
    return "\n".join(lines)
