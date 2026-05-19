"""Fault-injectable demo service used by the local SRE agent environment."""

from __future__ import annotations

import asyncio
import json
import os
import time
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import httpx
from fastapi import FastAPI, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, ConfigDict, Field

SERVICE_NAME = "api"
DEFAULT_LOKI_URL = "http://loki:3100"
DEFAULT_OTLP_HTTP_URL = "http://otel-collector:4318"


class FailureMode(BaseModel):
    """Runtime fault-injection settings for the demo service."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    error_status: int = Field(default=500, ge=400, le=599)
    latency_ms: int = Field(default=0, ge=0, le=30_000)
    message: str = Field(default="token validation failed", min_length=1)


@dataclass
class MetricsState:
    requests: dict[tuple[str, str], int] = field(default_factory=dict)
    duration_sum: float = 0.0
    duration_count: int = 0

    def observe(self, route: str, status: int, duration_seconds: float) -> None:
        key = (route, str(status))
        self.requests[key] = self.requests.get(key, 0) + 1
        self.duration_sum += duration_seconds
        self.duration_count += 1

    def reset(self) -> None:
        self.requests.clear()
        self.duration_sum = 0.0
        self.duration_count = 0


failure_mode = FailureMode()
metrics = MetricsState()
app = FastAPI(
    title="SRE Agent Demo Service",
    description="Small service that can emit metrics, logs, and traces for agent demos.",
    version="0.1.0",
)


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok", "service": SERVICE_NAME}


@app.post("/admin/failure-mode")
async def set_failure_mode(mode: FailureMode) -> FailureMode:
    global failure_mode

    failure_mode = mode
    await emit_log(
        "info",
        "demo failure mode updated",
        {"failure_mode": failure_mode.model_dump()},
    )
    return failure_mode


@app.post("/admin/reset")
async def reset_demo() -> dict[str, str]:
    global failure_mode

    failure_mode = FailureMode()
    metrics.reset()
    await emit_log("info", "demo state reset")
    return {"status": "reset"}


@app.get("/checkout")
async def checkout() -> dict[str, Any]:
    started = time.perf_counter()
    if failure_mode.latency_ms:
        await asyncio.sleep(failure_mode.latency_ms / 1000)

    if failure_mode.enabled:
        duration = time.perf_counter() - started
        metrics.observe("/checkout", failure_mode.error_status, duration)
        await emit_log(
            "error",
            failure_mode.message,
            {
                "route": "/checkout",
                "status": failure_mode.error_status,
                "duration_ms": round(duration * 1000, 2),
            },
        )
        await emit_trace("/checkout", failure_mode.error_status, duration)
        raise HTTPException(status_code=failure_mode.error_status, detail=failure_mode.message)

    duration = time.perf_counter() - started
    metrics.observe("/checkout", 200, duration)
    await emit_log(
        "info",
        "checkout completed",
        {"route": "/checkout", "status": 200, "duration_ms": round(duration * 1000, 2)},
    )
    await emit_trace("/checkout", 200, duration)
    return {"status": "ok", "order_id": uuid4().hex}


@app.get("/metrics", response_class=PlainTextResponse)
async def prometheus_metrics() -> str:
    lines = [
        "# HELP demo_http_requests_total Total demo HTTP requests.",
        "# TYPE demo_http_requests_total counter",
    ]
    for (route, status), count in sorted(metrics.requests.items()):
        lines.append(
            "demo_http_requests_total"
            f'{{service="{SERVICE_NAME}",route="{route}",status="{status}"}} {count}',
        )

    lines.extend(
        [
            "# HELP demo_http_request_duration_seconds Request duration in seconds.",
            "# TYPE demo_http_request_duration_seconds summary",
            "demo_http_request_duration_seconds"
            f'{{service="{SERVICE_NAME}",quantile="sum"}} {metrics.duration_sum}',
            "demo_http_request_duration_seconds"
            f'{{service="{SERVICE_NAME}",quantile="count"}} {metrics.duration_count}',
        ],
    )
    return "\n".join(lines) + "\n"


async def emit_log(level: str, message: str, fields: dict[str, Any] | None = None) -> None:
    loki_url = os.getenv("DEMO_LOKI_URL", DEFAULT_LOKI_URL).rstrip("/")
    timestamp_nanos = str(time.time_ns())
    line = json.dumps(
        {
            "level": level,
            "service": SERVICE_NAME,
            "message": message,
            **(fields or {}),
        },
        sort_keys=True,
    )
    payload = {
        "streams": [
            {
                "stream": {"service": SERVICE_NAME, "level": level},
                "values": [[timestamp_nanos, line]],
            },
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            await client.post(f"{loki_url}/loki/api/v1/push", json=payload)
    except httpx.HTTPError:
        return


async def emit_trace(route: str, status: int, duration_seconds: float) -> None:
    otlp_url = os.getenv("DEMO_OTLP_HTTP_URL", DEFAULT_OTLP_HTTP_URL).rstrip("/")
    end_time = time.time_ns()
    start_time = end_time - int(duration_seconds * 1_000_000_000)
    trace_id = uuid4().hex
    span_id = uuid4().hex[:16]
    status_code = "STATUS_CODE_ERROR" if status >= 500 else "STATUS_CODE_OK"
    payload = {
        "resourceSpans": [
            {
                "resource": {
                    "attributes": [
                        {"key": "service.name", "value": {"stringValue": SERVICE_NAME}},
                    ],
                },
                "scopeSpans": [
                    {
                        "scope": {"name": "sre-agent-demo"},
                        "spans": [
                            {
                                "traceId": trace_id,
                                "spanId": span_id,
                                "name": route,
                                "kind": "SPAN_KIND_SERVER",
                                "startTimeUnixNano": str(start_time),
                                "endTimeUnixNano": str(end_time),
                                "attributes": [
                                    {"key": "http.route", "value": {"stringValue": route}},
                                    {"key": "http.status_code", "value": {"intValue": status}},
                                    {
                                        "key": "service.name",
                                        "value": {"stringValue": SERVICE_NAME},
                                    },
                                ],
                                "status": {"code": status_code},
                            },
                        ],
                    },
                ],
            },
        ],
    }
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            await client.post(f"{otlp_url}/v1/traces", json=payload)
    except httpx.HTTPError:
        return
