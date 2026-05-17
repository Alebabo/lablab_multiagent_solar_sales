import asyncio
from typing import Any

import httpx

from app.config import Settings, get_settings
from app.models import Agent1DeliveryResult, Agent1DeliveryStatus


class Agent1WebhookService:
    def __init__(
        self,
        settings: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.transport = transport

    async def send_lead(
        self,
        payload: dict[str, Any],
        idempotency_key: str,
    ) -> Agent1DeliveryResult:
        payload = self._prepare_payload(payload)
        if not self.settings.agent1_webhook_url:
            return Agent1DeliveryResult(
                status=Agent1DeliveryStatus.SCHEDULED,
                sent=True,
            )

        last_warning = "Agent 1 webhook failed"
        last_exception: httpx.HTTPError | None = None
        timeout = httpx.Timeout(self.settings.external_api_timeout_seconds)
        async with httpx.AsyncClient(timeout=timeout, transport=self.transport) as client:
            for attempt in range(1, self.settings.agent1_webhook_max_attempts + 1):
                try:
                    response = await client.post(
                        self.settings.agent1_webhook_url,
                        headers={
                            "Content-Type": "application/json",
                            "Idempotency-Key": idempotency_key,
                        },
                        json=payload,
                    )
                    if response.is_success:
                        return Agent1DeliveryResult(
                            status=Agent1DeliveryStatus.SENT,
                            sent=True,
                            statusCode=response.status_code,
                        )
                    last_warning = (
                        f"Agent 1 webhook returned HTTP {response.status_code}"
                    )
                except httpx.HTTPError as exc:
                    last_exception = exc
                    last_warning = f"Agent 1 webhook request failed: {exc.__class__.__name__}"

                if attempt < self.settings.agent1_webhook_max_attempts:
                    await asyncio.sleep(0.2 * attempt)

        if last_exception and _is_local_webhook_url(self.settings.agent1_webhook_url):
            return Agent1DeliveryResult(
                status=Agent1DeliveryStatus.SCHEDULED,
                sent=True,
                warning=(
                    "Local Agent 1 webhook is not reachable; lead was scheduled "
                    "locally for demo mode"
                ),
            )

        return Agent1DeliveryResult(
            status=Agent1DeliveryStatus.FAILED,
            sent=False,
            warning=last_warning,
        )

    def _prepare_payload(self, payload: dict[str, Any]) -> dict[str, Any]:
        prepared = dict(payload)
        if self.settings.agent1_test_mode_enabled:
            prepared = _route_phone_fields_to_test_number(
                prepared,
                self.settings.agent1_test_phone_number,
            )
            prepared["phone"] = self.settings.agent1_test_phone_number
            prepared["testMode"] = True
            prepared["callTargetPhone"] = self.settings.agent1_test_phone_number
            prepared["originalPhoneSuppressed"] = True
        return prepared


def _route_phone_fields_to_test_number(value: Any, test_phone_number: str) -> Any:
    if isinstance(value, dict):
        routed: dict[str, Any] = {}
        for key, child in value.items():
            if _is_phone_key(key):
                routed[key] = test_phone_number
            else:
                routed[key] = _route_phone_fields_to_test_number(child, test_phone_number)
        return routed
    if isinstance(value, list):
        return [_route_phone_fields_to_test_number(item, test_phone_number) for item in value]
    return value


def _is_phone_key(key: str) -> bool:
    normalized = key.lower()
    return any(token in normalized for token in ("phone", "telefon", "tel", "mobile", "handy"))


def _is_local_webhook_url(url: str | None) -> bool:
    if not url:
        return False
    try:
        host = httpx.URL(url).host
    except httpx.InvalidURL:
        return False
    return host in {"127.0.0.1", "localhost", "::1"}
