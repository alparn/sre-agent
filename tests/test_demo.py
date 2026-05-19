from __future__ import annotations

import httpx
import pytest

from demo import app as demo_app
from scripts.run_demo_incident import alertmanager_payload
from src.main import AlertmanagerWebhook, alertmanager_payload_to_triggers


def test_alertmanager_payload_converts_to_trigger() -> None:
    payload = AlertmanagerWebhook.model_validate(alertmanager_payload())

    triggers = alertmanager_payload_to_triggers(payload, "P3")

    assert len(triggers) == 1
    assert triggers[0].id == "demo-api-high-error-rate"
    assert triggers[0].source == "alertmanager"
    assert triggers[0].severity == "P1"
    assert triggers[0].service == "api"
    assert triggers[0].title == "Demo API is returning 5xx responses"


@pytest.mark.asyncio
async def test_demo_service_exposes_failures_and_metrics(monkeypatch: pytest.MonkeyPatch) -> None:
    async def noop_emit(*_args: object, **_kwargs: object) -> None:
        return None

    monkeypatch.setattr(demo_app, "emit_log", noop_emit)
    monkeypatch.setattr(demo_app, "emit_trace", noop_emit)

    transport = httpx.ASGITransport(app=demo_app.app)
    async with httpx.AsyncClient(transport=transport, base_url="http://demo") as client:
        reset_response = await client.post("/admin/reset")
        failure_response = await client.post(
            "/admin/failure-mode",
            json={
                "enabled": True,
                "error_status": 500,
                "latency_ms": 0,
                "message": "token validation failed",
            },
        )
        checkout_response = await client.get("/checkout")
        metrics_response = await client.get("/metrics")

    assert reset_response.status_code == 200
    assert failure_response.status_code == 200
    assert checkout_response.status_code == 500
    assert (
        'demo_http_requests_total{service="api",route="/checkout",status="500"} 1'
        in metrics_response.text
    )
