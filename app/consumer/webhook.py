"""Отправка webhook: подпись, без редиректов, проверка SSRF (ADR-0019)."""

import asyncio
import hashlib
import hmac
import ipaddress
import time

import httpx
import structlog

from app.core.config import Settings
from app.schemas.webhook import WebhookPayload

log = structlog.get_logger()


class WebhookError(Exception):
    """Webhook не доставлен: уходит на повтор."""


class HttpWebhookClient:
    def __init__(self, http: httpx.AsyncClient, settings: Settings) -> None:
        self.http = http
        self.secret = settings.webhook_secret.get_secret_value().encode()
        self.allow_private = settings.webhook_allow_private_networks

    async def send(self, url: str, payload: WebhookPayload) -> None:
        await self._check_address(url)
        body = payload.model_dump_json().encode()
        timestamp = str(int(time.time()))
        signature = hmac.new(self.secret, timestamp.encode() + b"." + body, hashlib.sha256).hexdigest()
        headers = {
            "Content-Type": "application/json",
            "X-Webhook-Id": str(payload.payment_id),
            "X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": f"sha256={signature}",
        }
        response = await self.http.post(url, content=body, headers=headers, follow_redirects=False)
        if not response.is_success:
            # 3xx тоже ошибка: редиректам не следуем
            raise WebhookError(f"ответ {response.status_code}")
        log.info("webhook.sent", payment_id=str(payload.payment_id), status_code=response.status_code)

    async def _check_address(self, url: str) -> None:
        if self.allow_private:
            return
        target = httpx.URL(url)
        port = target.port or (443 if target.scheme == "https" else 80)
        infos = await asyncio.get_running_loop().getaddrinfo(target.host, port)
        for address in {info[4][0] for info in infos}:
            ip = ipaddress.ip_address(address)
            if (
                ip.is_private
                or ip.is_loopback
                or ip.is_link_local
                or ip.is_reserved
                or ip.is_multicast
                or ip.is_unspecified
            ):
                raise WebhookError(f"адрес {target.host} запрещён: {ip}")
