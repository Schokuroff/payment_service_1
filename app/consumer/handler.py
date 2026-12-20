"""Подписчик payments.new: разбор, блокировка, обработка, ack или повтор (architecture.md, связи 7–13)."""

import asyncio
from typing import Any

import structlog
from faststream import AckPolicy
from faststream.rabbit import RabbitBroker, RabbitMessage
from pydantic import ValidationError

from app.consumer.retry import attempt_of, reschedule
from app.core.broker import QUEUES
from app.schemas.events import PaymentCreatedEvent
from app.services.processing import ProcessingService

log = structlog.get_logger()


def parse(message: RabbitMessage) -> PaymentCreatedEvent | None:
    try:
        return PaymentCreatedEvent.model_validate_json(message.body)
    except ValidationError as error:
        log.error("message.unparseable", message_id=message.message_id, errors=error.error_count())
        return None


def register_handler(broker: RabbitBroker, processing: ProcessingService, timeout_seconds: float) -> None:
    async def process_and_settle(message: RabbitMessage, event: PaymentCreatedEvent, attempt: int) -> None:
        try:
            async with asyncio.timeout(timeout_seconds):
                outcome = await processing.process(event.payment_id)
        except Exception as error:  # noqa: BLE001
            # таймаут, БД, webhook: технический сбой, на повтор (ADR-0005, ADR-0016)
            log.warning("payment.processing_failed", error=f"{type(error).__name__}: {error}")
            await reschedule(broker, message, attempt)
            return
        log.info("payment.processed", outcome=outcome.value)
        await message.ack()

    # очередь payments.new: тот же объект, что в топологии, аргументы совпадают
    @broker.subscriber(QUEUES[0], ack_policy=AckPolicy.MANUAL)
    async def handle(body: Any, message: RabbitMessage) -> None:  # noqa: ARG001
        # body не используем: разбираем сырые байты сами, чтобы отклонить неразобранное
        event = parse(message)
        if event is None:
            # в DLQ через DLX очереди, без повторов (ADR-0008)
            await message.reject(requeue=False)
            return
        attempt = attempt_of(message)
        with structlog.contextvars.bound_contextvars(payment_id=str(event.payment_id), attempt=attempt):
            log.info("message.received", message_id=message.message_id)
            # блокировка снимается последней, после ack или nack (ADR-0006)
            async with processing.lock(event.payment_id):
                await process_and_settle(message, event, attempt)
