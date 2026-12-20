"""Риск 1: mandatory. Публикация в exchange без очереди. Нужно исключение, иначе потеря молча."""

import asyncio
import faulthandler
import inspect
import os
import time
from dataclasses import dataclass
from importlib.metadata import version

import aio_pika
from faststream.rabbit import Channel, RabbitBroker
from rich.console import Console
from rich.table import Table

URL = os.environ.get("RABBIT_URL", "amqp://guest:guest@rabbitmq:5672/")
EXCHANGE = "probe.mandatory"
BOUND_QUEUE = "probe.mandatory.bound"
UNROUTABLE_KEY = "nowhere"
BOUND_KEY = "bound"
CASE_TIMEOUT = 10
HANG_DUMP_SECONDS = 120

console = Console(record=True)  # record: вывод в $RUN_RESULT
spinner = Console()  # индикатор отдельно, иначе его кадры попадают в лог


@dataclass
class Case:
    name: str
    routed: bool
    outcome: str
    raised: bool


def params(fn) -> dict[str, inspect.Parameter]:
    try:
        return dict(inspect.signature(fn).parameters)
    except (TypeError, ValueError):
        return {}


async def run_step(title: str, coro):
    started = time.monotonic()
    with spinner.status(f"{title}..."):
        result = await coro
    console.print(f"[green]✓[/green] {title} [dim]({time.monotonic() - started:.1f} сек)[/dim]")
    return result


async def run_case(title: str, coro) -> tuple[str, bool]:
    console.print(f"→ {title}")
    started = time.monotonic()
    try:
        with spinner.status(f"{title}..."):
            outcome = await asyncio.wait_for(coro, CASE_TIMEOUT)
    except TimeoutError:
        console.print(f"[red]✗[/red] {title} [dim](завис, прервано через {CASE_TIMEOUT} сек)[/dim]")
        return f"завис, прервано через {CASE_TIMEOUT} сек", False
    console.print(f"[green]✓[/green] {title} [dim]({time.monotonic() - started:.1f} сек)[/dim]")
    return outcome


async def setup() -> None:
    connection = await aio_pika.connect(URL)
    channel = await connection.channel()
    exchange = await channel.declare_exchange(EXCHANGE, aio_pika.ExchangeType.DIRECT)
    queue = await channel.declare_queue(BOUND_QUEUE)
    await queue.bind(exchange, routing_key=BOUND_KEY)
    await queue.purge()
    await connection.close()


async def cleanup() -> None:
    connection = await aio_pika.connect(URL)
    channel = await connection.channel()
    await channel.queue_delete(BOUND_QUEUE)
    await channel.exchange_delete(EXCHANGE)
    await connection.close()


async def bound_queue_size() -> int:
    connection = await aio_pika.connect(URL)
    channel = await connection.channel()
    queue = await channel.declare_queue(BOUND_QUEUE, passive=True)
    size = queue.declaration_result.message_count
    await connection.close()
    return size


async def publish_faststream(broker_kwargs: dict, publish_kwargs: dict, routing_key: str) -> tuple[str, bool]:
    broker = RabbitBroker(URL, **broker_kwargs)
    try:
        async with broker:
            await broker.publish("probe", exchange=EXCHANGE, routing_key=routing_key, **publish_kwargs)
        return "без исключения", False
    except Exception as error:  # noqa: BLE001
        return f"{type(error).__name__}: {error}", True


async def publish_aio_pika(on_return_raises: bool, routing_key: str, robust: bool = False) -> tuple[str, bool]:
    # FastStream использует connect_robust, проверяем оба вида соединения
    connection = await (aio_pika.connect_robust(URL) if robust else aio_pika.connect(URL))
    try:
        channel = await connection.channel(publisher_confirms=True, on_return_raises=on_return_raises)
        exchange = await channel.get_exchange(EXCHANGE)
        await exchange.publish(aio_pika.Message(b"probe"), routing_key=routing_key, mandatory=True)
        return "без исключения", False
    except Exception as error:  # noqa: BLE001
        return f"{type(error).__name__}: {error}", True
    finally:
        await connection.close()


async def main() -> None:
    console.rule("Проверка 1: публикация с mandatory")
    console.print(
        f"Версии: faststream [bold]{version('faststream')}[/bold], "
        f"aio-pika [bold]{version('aio-pika')}[/bold], aiormq [bold]{version('aiormq')}[/bold]"
    )
    publish_params = params(RabbitBroker.publish)
    mandatory = publish_params.get("mandatory")
    console.print(
        "RabbitBroker.publish, параметр mandatory: "
        + (f"есть, по умолчанию {mandatory.default!r}" if mandatory else "[yellow]нет[/yellow]")
    )
    console.print(
        "Channel, параметр on_return_raises: "
        + ("есть" if "on_return_raises" in params(Channel) else "[yellow]нет[/yellow]")
    )

    await run_step(f"Создаю exchange {EXCHANGE} и очередь {BOUND_QUEUE}", setup())

    cases: list[Case] = []
    plan = [
        ("FastStream, mandatory по умолчанию", publish_faststream({}, {}, UNROUTABLE_KEY), False),
    ]
    if mandatory:
        plan.append(("FastStream, mandatory=True", publish_faststream({}, {"mandatory": True}, UNROUTABLE_KEY), False))
    plan.append((
        "FastStream, mandatory=True, default_channel=Channel(on_return_raises=True)",
        publish_faststream({"default_channel": Channel(on_return_raises=True)}, {"mandatory": True}, UNROUTABLE_KEY),
        False,
    ))
    plan.append(("aio-pika, mandatory=True, on_return_raises=False", publish_aio_pika(False, UNROUTABLE_KEY), False))
    plan.append(("aio-pika, mandatory=True, on_return_raises=True", publish_aio_pika(True, UNROUTABLE_KEY), False))
    plan.append((
        "aio-pika robust, mandatory=True, on_return_raises=True",
        publish_aio_pika(True, UNROUTABLE_KEY, robust=True),
        False,
    ))
    plan.append((
        "Контроль: FastStream, Channel(on_return_raises=True), очередь есть",
        publish_faststream({"default_channel": Channel(on_return_raises=True)}, {"mandatory": True}, BOUND_KEY),
        True,
    ))

    for number, (name, coro, routed) in enumerate(plan, start=1):
        outcome, raised = await run_case(f"Случай {number}/{len(plan)}: {name}", coro)
        cases.append(Case(name, routed, outcome, raised))

    size = await run_step("Считаю сообщения в контрольной очереди", bound_queue_size())
    await run_step("Удаляю exchange и очередь", cleanup())

    table = Table(title="Результаты", show_lines=True)
    table.add_column("№", justify="right")
    table.add_column("Случай")
    table.add_column("Очередь есть", justify="center")
    table.add_column("Результат публикации")
    table.add_column("Relay увидит потерю", justify="center")
    for number, case in enumerate(cases, start=1):
        if case.routed:
            verdict = "—"
        else:
            verdict = "[green]да[/green]" if case.raised else "[red]нет[/red]"
        table.add_row(str(number), case.name, "да" if case.routed else "нет", case.outcome, verdict)
    console.print(table)

    unroutable = [case for case in cases if not case.routed]
    detected = [case for case in unroutable if case.raised]
    control = next(case for case in cases if case.routed)
    console.print(f"Случаев без очереди: {len(unroutable)}, из них с исключением: {len(detected)}")
    console.print(
        f"Контроль: {'без исключения' if not control.raised else 'исключение'}, "
        f"сообщений в очереди {size} (ожидается 1) "
        + ("[green]OK[/green]" if not control.raised and size == 1 else "[red]не OK[/red]")
    )
    if detected:
        console.print("Вывод: потерю видно в случаях: " + ", ".join(case.name for case in detected))
    else:
        console.print("[red]Вывод: ни один вариант не дал исключения.[/red]")


if __name__ == "__main__":
    # если event loop заблокирован и wait_for не сработал: стек всех потоков в файл и выход
    result_path = os.environ.get("RUN_RESULT")
    hang_file = open(f"{result_path}.hang.txt" if result_path else "hang.txt", "w")  # noqa: SIM115
    faulthandler.dump_traceback_later(HANG_DUMP_SECONDS, exit=True, file=hang_file)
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
