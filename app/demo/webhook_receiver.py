"""Демо-получатель webhook (ADR-0020): проверяет подпись, записывает доставки, по режиму отвечает 500.
На / демо-страница для ручной проверки (ADR-0031).

Запуск: python -m app.demo.webhook_receiver, сервис webhook-receiver в профиле compose demo.
Доставки хранятся в памяти процесса: после перезапуска список пуст.
"""

import hashlib
import hmac
import random
import time
from collections import defaultdict
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any

import structlog
import uvicorn
from fastapi import FastAPI, HTTPException, Request, Response, status

from app.core.config import get_settings
from app.core.logging import setup_logging
from app.demo import ui

settings = get_settings()
setup_logging("webhook-receiver", settings.log_level)
log = structlog.get_logger()

# подпись старше этого считается повтором чужого запроса
MAX_SIGNATURE_AGE_SECONDS = 300


@dataclass
class Delivery:
    received_at: str
    signature_valid: bool
    answered: int
    body: dict[str, Any]
    # заголовки X-Webhook-*: для примеров в README
    headers: dict[str, str]


@dataclass
class Deliveries:
    by_payment: dict[str, list[Delivery]] = field(default_factory=lambda: defaultdict(list))

    def add(self, payment_id: str, delivery: Delivery) -> int:
        self.by_payment[payment_id].append(delivery)
        return len(self.by_payment[payment_id])


deliveries = Deliveries()
app = FastAPI(title="Webhook receiver (demo)", lifespan=ui.lifespan)
app.include_router(ui.router)


def signature_valid(timestamp: str, signature: str, body: bytes) -> bool:
    if not timestamp.isdigit() or abs(time.time() - int(timestamp)) > MAX_SIGNATURE_AGE_SECONDS:
        return False
    secret = settings.webhook_secret.get_secret_value().encode()
    expected = "sha256=" + hmac.new(secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


def answer_code(number: int) -> int:
    mode = settings.receiver_fail_mode
    fail = (
        mode == "always"
        or (mode == "first" and number == 1)
        or (mode == "random" and random.random() < settings.receiver_fail_rate)
    )
    return status.HTTP_500_INTERNAL_SERVER_ERROR if fail else status.HTTP_200_OK


@app.post("/webhook")
async def receive(request: Request) -> Response:
    body = await request.body()
    payment_id = request.headers.get("X-Webhook-Id", "")
    valid = signature_valid(
        request.headers.get("X-Webhook-Timestamp", ""), request.headers.get("X-Webhook-Signature", ""), body
    )
    number = len(deliveries.by_payment.get(payment_id, [])) + 1
    code = answer_code(number) if valid else status.HTTP_401_UNAUTHORIZED
    parsed = await request.json() if body else {}
    received_at = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    headers = {name: value for name, value in request.headers.items() if name.lower().startswith("x-webhook-")}
    deliveries.add(payment_id, Delivery(received_at, valid, code, parsed, headers))
    log.info(
        "webhook.received",
        payment_id=payment_id,
        delivery=number,
        signature_valid=valid,
        status=parsed.get("status"),
        answered=code,
    )
    return Response(status_code=code)


@app.get("/webhooks/{payment_id}")
async def payment_deliveries(payment_id: str) -> dict[str, Any]:
    """Все доставки webhook одного платежа: для имитатора и ручной проверки."""
    items = deliveries.by_payment.get(payment_id)
    if not items:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Доставок нет")
    accepted = [item for item in items if item.answered == status.HTTP_200_OK]
    return {
        "payment_id": payment_id,
        "deliveries": len(items),
        "accepted": len(accepted),
        "status": accepted[0].body.get("status") if accepted else None,
        "signature_valid": all(item.signature_valid for item in items),
        "items": [asdict(item) for item in items],
    }


if __name__ == "__main__":
    uvicorn.run(app, host=settings.receiver_bind_host, port=settings.receiver_port, workers=1, log_config=None)
