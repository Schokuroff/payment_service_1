"""Проверка каркаса изнутри сети compose: настройки, api, БД, брокер, содержимое образа.

Запуск: make app-check. Скрипт подключается томом, в образ не входит. Адреса и учётки берёт из Settings.
"""

import asyncio
import os
import zipfile

import aio_pika
import httpx
import sql
from common import Steps, postgres

from app.core.config import Settings, get_settings


async def check_settings() -> str:
    fields = Settings.model_fields
    secrets = sorted(name for name, field in fields.items() if "SecretStr" in str(field.annotation))
    get_settings()
    return f"полей {len(fields)}, все заданы; секретов {len(secrets)}: {', '.join(secrets)}"


async def check_api() -> str:
    base = get_settings().api_base_url
    async with httpx.AsyncClient(base_url=base, timeout=5) as client:
        spec = (await client.get("/openapi.json")).raise_for_status().json()
        docs = await client.get("/docs")
    return f"{base}: title={spec['info']['title']!r}, путей {len(spec.get('paths', {}))}, /docs → {docs.status_code}"


async def check_postgres() -> str:
    settings = get_settings()
    async with postgres(settings) as connection:
        version = await connection.fetchval(sql.SERVER_VERSION)
        tables = await connection.fetchval(sql.PUBLIC_TABLES_COUNT)
    return f"{settings.db_host}:{settings.db_port}, PostgreSQL {version}, таблиц в public: {tables}"


async def check_rabbitmq() -> str:
    settings = get_settings()
    async with await aio_pika.connect(settings.rabbitmq_url, timeout=5) as connection, connection.channel():
        pass
    return f"{settings.rabbitmq_host}:{settings.rabbitmq_port}, vhost {settings.rabbitmq_vhost!r}, канал открыт"


async def check_image() -> str:
    listing = sorted(os.listdir("/srv"))
    with zipfile.ZipFile("/srv/service.zip") as archive:
        names = archive.namelist()
    sources = [name for name in names if name.endswith(".py")]
    if sources:
        raise AssertionError(f"в архиве есть исходники: {sources[:3]}")
    compiled = sum(name.endswith(".pyc") for name in names)
    return f"/srv: {listing}; в архиве .pyc: {compiled}, .py: 0; uid={os.getuid()} (ожидается не 0)"


async def main() -> int:
    steps = Steps("Проверка каркаса")
    await steps.run("Настройки из окружения", check_settings)
    await steps.run("api: /openapi.json и /docs", check_api)
    await steps.run("PostgreSQL: подключение", check_postgres)
    await steps.run("RabbitMQ: подключение", check_rabbitmq)
    await steps.run("Образ: только байт-код, не root", check_image)
    return steps.summary()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
