"""Эмулятор платёжного шлюза: задержка и доля успехов из настроек (architecture.md, связь 9)."""

import asyncio
import random
from uuid import UUID

import structlog

from app.core.config import Settings
from app.domain.enums import FailureReason

log = structlog.get_logger()


class GatewayEmulator:
    def __init__(self, settings: Settings) -> None:
        self.min_delay = settings.gateway_min_delay_seconds
        self.max_delay = settings.gateway_max_delay_seconds
        self.success_rate = settings.gateway_success_rate

    async def charge(self, payment_id: UUID) -> FailureReason | None:
        delay = random.uniform(self.min_delay, self.max_delay)
        await asyncio.sleep(delay)
        reason = None if random.random() < self.success_rate else random.choice(list(FailureReason))
        log.info(
            "gateway.charged",
            payment_id=str(payment_id),
            success=reason is None,
            failure_reason=reason,
            delay_seconds=round(delay, 2),
        )
        return reason
