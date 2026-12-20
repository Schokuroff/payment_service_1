"""Отправка webhook: подпись, коды ответа, SSRF (ADR-0019)."""

import hashlib
import hmac
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from uuid import uuid4

import httpx
import pytest
from pydantic import SecretStr

from app.consumer.webhook import HttpWebhookClient, WebhookError
from app.schemas.webhook import WebhookPayload

SECRET = "test-secret"


def client(handler: httpx.MockTransport, allow_private: bool = True) -> HttpWebhookClient:
    # клиенту нужны только эти два поля настроек
    settings = SimpleNamespace(webhook_secret=SecretStr(SECRET), webhook_allow_private_networks=allow_private)
    return HttpWebhookClient(httpx.AsyncClient(transport=handler), settings)  # type: ignore[arg-type]


def payload() -> WebhookPayload:
    return WebhookPayload(payment_id=uuid4(), status="succeeded", processed_at=datetime.now(UTC))


async def test_request_is_signed_with_timestamp_and_body() -> None:
    requests: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200)

    sent = payload()
    await client(httpx.MockTransport(answer)).send("https://shop.example/webhook", sent)

    [request] = requests
    timestamp = request.headers["X-Webhook-Timestamp"]
    expected = hmac.new(SECRET.encode(), timestamp.encode() + b"." + request.content, hashlib.sha256).hexdigest()
    assert request.headers["X-Webhook-Signature"] == f"sha256={expected}"
    assert request.headers["X-Webhook-Id"] == str(sent.payment_id)
    assert json.loads(request.content) == json.loads(sent.model_dump_json())


@pytest.mark.parametrize("code", [301, 302, 400, 500, 503])
async def test_non_2xx_answer_is_error(code: int) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(code, headers={"Location": "https://other.example"}))

    with pytest.raises(WebhookError):
        await client(transport).send("https://shop.example/webhook", payload())


@pytest.mark.parametrize("url", ["http://127.0.0.1/hook", "http://10.0.0.5/hook", "http://169.254.169.254/latest"])
async def test_private_address_is_refused(url: str) -> None:
    transport = httpx.MockTransport(lambda request: httpx.Response(200))

    with pytest.raises(WebhookError, match="запрещён"):
        await client(transport, allow_private=False).send(url, payload())
