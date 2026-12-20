"""RabbitBroker, топология брокера и публикация событий. Топология: architecture.md, раздел «Брокер»."""

from typing import Any

import structlog
from faststream.rabbit import Channel, ExchangeType, RabbitBroker, RabbitExchange, RabbitQueue

from app.core.config import Settings

log = structlog.get_logger()

EXCHANGE = RabbitExchange("payments", type=ExchangeType.DIRECT, durable=True)
PAYMENTS_NEW = "payments.new"
RETRY_1S = "payments.new.retry.1s"
RETRY_2S = "payments.new.retry.2s"
DLQ = "payments.new.dlq"


def _retry_queue(name: str, ttl_ms: int) -> RabbitQueue:
    # нет подписчиков: по истечении TTL брокер возвращает сообщение в payments.new (ADR-0004)
    return RabbitQueue(
        name,
        durable=True,
        arguments={
            "x-message-ttl": ttl_ms,
            "x-dead-letter-exchange": EXCHANGE.name,
            "x-dead-letter-routing-key": PAYMENTS_NEW,
        },
    )


# у каждой очереди routing key совпадает с именем
QUEUES = [
    RabbitQueue(
        PAYMENTS_NEW,
        durable=True,
        arguments={"x-dead-letter-exchange": EXCHANGE.name, "x-dead-letter-routing-key": DLQ},
    ),
    _retry_queue(RETRY_1S, 1000),
    _retry_queue(RETRY_2S, 2000),
    RabbitQueue(DLQ, durable=True),
]


def create_broker(settings: Settings) -> RabbitBroker:
    # on_return_raises: без него возврат по mandatory теряется молча (ADR-0023)
    channel = Channel(
        publisher_confirms=True,
        on_return_raises=True,
        prefetch_count=settings.consumer_prefetch,
    )
    # graceful_timeout: при остановке дождаться сообщений в обработке (ADR-0021)
    return RabbitBroker(
        settings.rabbitmq_url, default_channel=channel, graceful_timeout=settings.processing_timeout_seconds
    )


async def declare_topology(broker: RabbitBroker) -> None:
    """Exchange, очереди и привязки. Повторное объявление с теми же аргументами ничего не меняет."""
    exchange = await broker.declare_exchange(EXCHANGE)
    for queue in QUEUES:
        declared = await broker.declare_queue(queue)
        await declared.bind(exchange, routing_key=queue.name)
    log.info("broker.topology_declared", exchange=EXCHANGE.name, queues=[queue.name for queue in QUEUES])


class RabbitEventPublisher:
    """Реализация EventPublisher: публикация в payments.new с подтверждением брокера."""

    def __init__(self, broker: RabbitBroker) -> None:
        self.broker = broker

    async def publish(self, payload: dict[str, Any], message_id: str) -> None:
        # mandatory: нет очереди для routing key - ошибка, а не потеря (ADR-0023)
        await self.broker.publish(
            payload,
            exchange=EXCHANGE,
            routing_key=PAYMENTS_NEW,
            mandatory=True,
            persist=True,
            message_id=message_id,
            content_type="application/json",
        )
