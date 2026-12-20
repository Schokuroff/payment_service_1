"""Повторы через retry-очереди и DLQ (ADR-0004): сначала публикация с подтверждением, затем ack исходного."""

import structlog
from faststream.rabbit import RabbitBroker, RabbitMessage

from app.core.broker import DLQ, EXCHANGE, RETRY_1S, RETRY_2S

log = structlog.get_logger()

ATTEMPT_HEADER = "attempt"
# попытка, которая не удалась: куда отправить сообщение
NEXT_QUEUE = {1: RETRY_1S, 2: RETRY_2S}


def attempt_of(message: RabbitMessage) -> int:
    """Номер текущей попытки, с 1. Нет заголовка или он неверный: первая."""
    try:
        return max(1, int(message.headers.get(ATTEMPT_HEADER, 1)))
    except (TypeError, ValueError):
        return 1


async def reschedule(broker: RabbitBroker, message: RabbitMessage, attempt: int) -> None:
    target = NEXT_QUEUE.get(attempt, DLQ)
    next_attempt = attempt + 1 if target != DLQ else attempt
    # x-death и другие служебные заголовки брокера не копируем
    headers = {key: value for key, value in message.headers.items() if not key.startswith("x-")}
    headers[ATTEMPT_HEADER] = next_attempt
    try:
        await broker.publish(
            message.body,
            exchange=EXCHANGE,
            routing_key=target,
            mandatory=True,
            persist=True,
            headers=headers,
            message_id=message.message_id,
            content_type="application/json",
        )
    except Exception as error:  # noqa: BLE001
        # брокер не подтвердил: вернуть исходное в очередь с тем же номером попытки
        log.error("retry.publish_failed", target=target, error=f"{type(error).__name__}: {error}")
        await message.nack(requeue=True)
        return
    log.warning("retry.scheduled" if target != DLQ else "retry.dead_lettered", target=target, next_attempt=next_attempt)
    await message.ack()
