"""Проверка схемы БД после миграций: версия, таблицы, колонки, индексы, ограничения.

Запуск: make app-check-schema. Пробные вставки идут в транзакции, которая откатывается: данные не остаются.
"""

import asyncio
from decimal import Decimal

import asyncpg
import sql
from common import Steps, postgres, rolled_back, table

from app.core.config import get_settings

EXPECTED_REVISION = "0002"
EXPECTED_TABLES = ["alembic_version", "outbox", "payments"]

# колонка: (тип, допускает NULL)
EXPECTED_COLUMNS = {
    "payments": {
        "id": ("uuid", False),
        "amount": ("numeric(18,2)", False),
        "currency": ("character varying(3)", False),
        "description": ("character varying(500)", False),
        "metadata": ("jsonb", True),
        "status": ("character varying(16)", False),
        "idempotency_key": ("character varying(255)", False),
        "webhook_url": ("text", False),
        "created_at": ("timestamp with time zone", False),
        "processed_at": ("timestamp with time zone", True),
        "failure_reason": ("character varying(32)", True),
        "webhook_sent_at": ("timestamp with time zone", True),
    },
    "outbox": {
        "id": ("uuid", False),
        "aggregate_id": ("uuid", False),
        "event_type": ("character varying(64)", False),
        "payload": ("jsonb", False),
        "created_at": ("timestamp with time zone", False),
        "published_at": ("timestamp with time zone", True),
    },
}

EXPECTED_INDEXES = {
    "payments": {"pk_payments", "uq_payments_idempotency_key"},
    "outbox": {"pk_outbox", "ix_outbox_unpublished_created_at"},
}

EXPECTED_CONSTRAINTS = {
    "payments": {
        "pk_payments",
        "uq_payments_idempotency_key",
        "ck_payments_amount_positive",
        "ck_payments_currency_known",
        "ck_payments_status_known",
        "ck_payments_failure_reason_known",
        "ck_payments_failure_reason_only_failed",
    },
    "outbox": {"pk_outbox"},
}


def name_of(error: type[Exception] | None) -> str:
    return error.__name__ if error else "вставка"


async def insert_error(connection: asyncpg.Connection, args: tuple[object, ...]) -> type[Exception] | None:
    """Пробная вставка в savepoint: ошибка не ломает внешнюю транзакцию."""
    try:
        async with connection.transaction():
            await connection.execute(sql.INSERT_PAYMENT, *args)
    except asyncpg.PostgresError as error:
        return type(error)
    return None


def column_type(row: asyncpg.Record) -> str:
    if row["data_type"] == "numeric":
        return f"numeric({row['numeric_precision']},{row['numeric_scale']})"
    if row["character_maximum_length"]:
        return f"{row['data_type']}({row['character_maximum_length']})"
    return str(row["data_type"])


async def check_revision() -> str:
    async with postgres(get_settings()) as connection:
        revision = await connection.fetchval(sql.ALEMBIC_VERSION)
    if revision != EXPECTED_REVISION:
        raise AssertionError(f"версия {revision}, ожидается {EXPECTED_REVISION}")
    return f"alembic_version = {revision}"


async def check_tables() -> str:
    async with postgres(get_settings()) as connection:
        tables = [row["tablename"] for row in await connection.fetch(sql.PUBLIC_TABLES)]
    if tables != EXPECTED_TABLES:
        raise AssertionError(f"таблицы {tables}, ожидаются {EXPECTED_TABLES}")
    return f"{len(tables)}: {', '.join(tables)}"


async def check_columns(name: str) -> str:
    async with postgres(get_settings()) as connection:
        rows = await connection.fetch(sql.COLUMNS, name)
    actual = {row["column_name"]: (column_type(row), row["is_nullable"] == "YES") for row in rows}
    print(
        table(
            ["колонка", "тип", "NULL", "по умолчанию"],
            [[row["column_name"], column_type(row), row["is_nullable"], row["column_default"] or ""] for row in rows],
        )
    )
    expected = EXPECTED_COLUMNS[name]
    wrong = {key: (actual.get(key), value) for key, value in expected.items() if actual.get(key) != value}
    extra = sorted(set(actual) - set(expected))
    if wrong or extra:
        raise AssertionError(f"не совпало (есть, ожидается): {wrong}; лишние: {extra}")
    return f"колонок {len(actual)}, все совпали"


async def check_indexes(name: str) -> str:
    async with postgres(get_settings()) as connection:
        indexes = await connection.fetch(sql.INDEXES, name)
        constraints = await connection.fetch(sql.CONSTRAINTS, name)
    print(table(["индекс", "определение"], [[row["indexname"], row["indexdef"]] for row in indexes]))
    print(table(["ограничение", "определение"], [[row["conname"], row["pg_get_constraintdef"]] for row in constraints]))
    index_names = {row["indexname"] for row in indexes}
    constraint_names = {row["conname"] for row in constraints}
    if index_names != EXPECTED_INDEXES[name] or constraint_names != EXPECTED_CONSTRAINTS[name]:
        raise AssertionError(
            f"индексы {sorted(index_names)}, ожидаются {sorted(EXPECTED_INDEXES[name])}; "
            f"ограничения {sorted(constraint_names)}, ожидаются {sorted(EXPECTED_CONSTRAINTS[name])}"
        )
    return f"индексов {len(index_names)}, ограничений {len(constraint_names)}, все совпали"


async def check_partial_index() -> str:
    async with postgres(get_settings()) as connection:
        rows = await connection.fetch(sql.INDEXES, "outbox")
    definition = next(row["indexdef"] for row in rows if row["indexname"] == "ix_outbox_unpublished_created_at")
    if "WHERE (published_at IS NULL)" not in definition:
        raise AssertionError(f"нет условия published_at IS NULL: {definition}")
    return "условие WHERE (published_at IS NULL) на месте"


async def check_rules() -> str:
    """Пробные вставки: правильная проходит, неправильные отклоняет БД. Всё откатывается."""
    cases = [
        ("верный платёж", (Decimal("100.00"), "RUB", "pending", "check-ok"), None),
        ("amount = 0", (Decimal("0"), "RUB", "pending", "check-zero"), asyncpg.CheckViolationError),
        ("валюта GBP", (Decimal("1.00"), "GBP", "pending", "check-gbp"), asyncpg.CheckViolationError),
        ("статус unknown", (Decimal("1.00"), "RUB", "unknown", "check-status"), asyncpg.CheckViolationError),
        ("тот же idempotency_key", (Decimal("1.00"), "RUB", "pending", "check-ok"), asyncpg.UniqueViolationError),
    ]
    rows = []
    async with postgres(get_settings()) as connection, rolled_back(connection):
        for title, args, expected in cases:
            got = await insert_error(connection, args)
            rows.append([title, name_of(expected), name_of(got), "✓" if got is expected else "✗"])
        outbox = await connection.fetchrow(sql.INSERT_OUTBOX)
        ok = outbox["created_at"] is not None and outbox["published_at"] is None
        rows.append(["outbox: значения по умолчанию", "created_at задан", "задан" if ok else "нет", "✓" if ok else "✗"])
    print(table(["случай", "ожидается", "получено", ""], rows))
    failed = [row[0] for row in rows if row[3] != "✓"]
    if failed:
        raise AssertionError(f"не совпало: {failed}")
    return f"случаев {len(rows)}, все совпали, данные откачены"


async def main() -> int:
    steps = Steps("Проверка схемы БД")
    await steps.run("Версия миграций", check_revision)
    await steps.run("Таблицы", check_tables)
    for name in ("payments", "outbox"):
        await steps.run(f"{name}: колонки", lambda name=name: check_columns(name))
        await steps.run(f"{name}: индексы и ограничения", lambda name=name: check_indexes(name))
    await steps.run("outbox: частичный индекс", check_partial_index)
    await steps.run("Ограничения работают", check_rules)
    return steps.summary()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
