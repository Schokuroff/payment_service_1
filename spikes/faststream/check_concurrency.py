"""Риск 2: параллельность подписчика. 10 сообщений по 2 сек: ~2 сек параллельно, ~20 сек последовательно.

Запуск: python check_concurrency.py [--manual-ack]
"""

import asyncio
import os
import sys
import time
import uuid
from importlib.metadata import version

import aio_pika
from faststream import AckPolicy
from faststream.rabbit import Channel, RabbitBroker, RabbitMessage, RabbitQueue
from rich.console import Console
from rich.table import Table

URL = os.environ.get("RABBIT_URL", "amqp://guest:guest@rabbitmq:5672/")
MESSAGES = 10
PREFETCH = 10
SLEEP_SECONDS = 2.0

console = Console(record=True)  # record: вывод в $RUN_RESULT
spinner = Console()  # индикатор отдельно, иначе его кадры попадают в лог


def max_overlap(intervals: list[tuple[float, float]]) -> int:
    points = [(start, 1) for start, _ in intervals] + [(end, -1) for _, end in intervals]
    current = best = 0
    for _, delta in sorted(points, key=lambda point: (point[0], point[1])):
        current += delta
        best = max(best, current)
    return best


async def leftover_messages(queue_name: str) -> int:
    connection = await aio_pika.connect(URL)
    channel = await connection.channel()
    queue = await channel.declare_queue(queue_name, passive=True)
    count = queue.declaration_result.message_count
    await queue.delete(if_unused=False, if_empty=False)
    await connection.close()
    return count


async def main() -> None:
    manual_ack = "--manual-ack" in sys.argv
    mode = "ручной ack (AckPolicy.MANUAL)" if manual_ack else "ack по умолчанию (AckPolicy.REJECT_ON_ERROR)"

    console.rule(f"Проверка 2: параллельная обработка, {mode}")
    console.print(f"Версии: faststream [bold]{version('faststream')}[/bold], aio-pika [bold]{version('aio-pika')}[/bold]")
    console.print(f"Prefetch: default_channel=Channel(prefetch_count={PREFETCH})")
    broker = RabbitBroker(URL, default_channel=Channel(prefetch_count=PREFETCH))

    queue_name = f"probe.concurrency.{uuid.uuid4().hex[:8]}"
    finished: list[tuple[int, float, float]] = []
    in_progress = 0
    started_at = 0.0
    subscriber_kwargs = {"ack_policy": AckPolicy.MANUAL} if manual_ack else {}

    @broker.subscriber(RabbitQueue(queue_name), **subscriber_kwargs)
    async def handle(body: int, message: RabbitMessage) -> None:
        nonlocal in_progress
        in_progress += 1
        start = time.monotonic() - started_at
        await asyncio.sleep(SLEEP_SECONDS)
        if manual_ack:
            await message.ack()
        in_progress -= 1
        finished.append((body, start, time.monotonic() - started_at))

    console.print(f"Очередь: {queue_name}, сообщений: {MESSAGES}, handler ждёт {SLEEP_SECONDS:.0f} сек")
    async with broker:
        with spinner.status("Подключаюсь и запускаю подписчика..."):
            await broker.start()
        console.print("[green]✓[/green] Подписчик запущен")

        started_at = time.monotonic()
        with spinner.status("Публикую сообщения..."):
            for number in range(MESSAGES):
                await broker.publish(number, queue=queue_name)
        console.print(f"[green]✓[/green] Опубликовано {MESSAGES} сообщений")

        deadline = started_at + MESSAGES * SLEEP_SECONDS + 10
        with spinner.status("") as status:
            while len(finished) < MESSAGES and time.monotonic() < deadline:
                status.update(
                    f"Обработка: готово {len(finished)}/{MESSAGES}, сейчас в работе {in_progress}, "
                    f"прошло {time.monotonic() - started_at:.1f} сек"
                )
                await asyncio.sleep(0.2)
        total = time.monotonic() - started_at
        if len(finished) < MESSAGES:
            console.print(f"[red]✗ Не дождались: готово {len(finished)}/{MESSAGES}[/red]")
        else:
            console.print(f"[green]✓[/green] Обработано {MESSAGES}/{MESSAGES} за {total:.1f} сек")
        with spinner.status("Жду отправки последних подтверждений..."):
            await asyncio.sleep(1)

    # неподтверждённые возвращаются в очередь только после остановки подписчика
    with spinner.status("Считаю неподтверждённые сообщения и удаляю очередь..."):
        left = await leftover_messages(queue_name)

    table = Table(title="Обработка по сообщениям")
    table.add_column("Сообщение", justify="right")
    table.add_column("Начало, сек", justify="right")
    table.add_column("Конец, сек", justify="right")
    table.add_column("Длительность, сек", justify="right")
    for body, start, end in sorted(finished, key=lambda item: item[1]):
        table.add_row(str(body), f"{start:.2f}", f"{end:.2f}", f"{end - start:.2f}")
    console.print(table)

    starts = [start for _, start, _ in finished]
    overlap = max_overlap([(start, end) for _, start, end in finished])
    stats = Table(title="Статистика", show_header=False)
    stats.add_row("Режим подтверждения", mode)
    stats.add_row("Обработано", f"{len(finished)} из {MESSAGES}")
    stats.add_row("Общее время", f"{total:.1f} сек")
    stats.add_row("Разброс начала обработки", f"{(max(starts) - min(starts)) if starts else 0:.2f} сек")
    stats.add_row("Максимум одновременно в работе", f"{overlap} (prefetch {PREFETCH})")
    stats.add_row("Не подтверждено после остановки", f"{left} (ожидается 0)")
    console.print(stats)

    if overlap >= PREFETCH * 0.8:
        verdict = "[green]параллельная[/green]"
    elif overlap <= 1:
        verdict = "[red]последовательная[/red]"
    else:
        verdict = f"[yellow]частично параллельная, максимум {overlap}[/yellow]"
    acked = "[green]все подтверждены[/green]" if left == 0 else f"[red]не подтверждено {left}[/red]"
    console.print(f"Вывод: {mode}, обработка {verdict}, {acked}.")


if __name__ == "__main__":
    exit_code = 0
    try:
        asyncio.run(main())
    except Exception:  # noqa: BLE001
        console.print_exception()
        exit_code = 1
    finally:
        if result_path := os.environ.get("RUN_RESULT"):
            console.save_text(result_path)
    raise SystemExit(exit_code)
