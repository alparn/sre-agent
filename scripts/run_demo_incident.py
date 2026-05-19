from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime
from typing import Any

import httpx


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the local SRE agent demo incident.")
    parser.add_argument(
        "--demo-url",
        default="http://localhost:8001",
        help="Demo service base URL.",
    )
    parser.add_argument(
        "--agent-url",
        default="http://localhost:8000",
        help="SRE agent base URL.",
    )
    parser.add_argument(
        "--requests",
        type=int,
        default=20,
        help="Number of failing requests to emit.",
    )
    parser.add_argument("--latency-ms", type=int, default=250, help="Injected checkout latency.")
    parser.add_argument(
        "--leave-failing",
        action="store_true",
        help="Do not reset the demo service after the incident run.",
    )
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    async with httpx.AsyncClient(timeout=180.0) as client:
        await reset_demo(client, args.demo_url)
        await enable_failure(client, args.demo_url, args.latency_ms)
        try:
            await generate_traffic(client, args.demo_url, args.requests)
            report = await trigger_agent(client, args.agent_url)
            print(json.dumps(report, indent=2, sort_keys=True))
        finally:
            if not args.leave_failing:
                await reset_demo(client, args.demo_url)


async def reset_demo(client: httpx.AsyncClient, demo_url: str) -> None:
    response = await client.post(f"{demo_url.rstrip('/')}/admin/reset")
    response.raise_for_status()


async def enable_failure(client: httpx.AsyncClient, demo_url: str, latency_ms: int) -> None:
    response = await client.post(
        f"{demo_url.rstrip('/')}/admin/failure-mode",
        json={
            "enabled": True,
            "error_status": 500,
            "latency_ms": latency_ms,
            "message": "token validation failed",
        },
    )
    response.raise_for_status()


async def generate_traffic(client: httpx.AsyncClient, demo_url: str, request_count: int) -> None:
    checkout_url = f"{demo_url.rstrip('/')}/checkout"
    for _ in range(request_count):
        response = await client.get(checkout_url)
        if response.status_code < 500:
            msg = f"Expected demo checkout failure, got {response.status_code}"
            raise RuntimeError(msg)


async def trigger_agent(client: httpx.AsyncClient, agent_url: str) -> Any:
    response = await client.post(
        f"{agent_url.rstrip('/')}/webhook/alertmanager",
        json=alertmanager_payload(),
    )
    response.raise_for_status()
    return response.json()


def alertmanager_payload() -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "receiver": "sre-agent",
        "status": "firing",
        "groupLabels": {"alertname": "DemoApiHighErrorRate", "service": "api"},
        "commonLabels": {
            "alertname": "DemoApiHighErrorRate",
            "service": "api",
            "severity": "P1",
        },
        "commonAnnotations": {
            "summary": "Demo API is returning 5xx responses",
            "description": "The demo checkout endpoint is failing with token validation errors.",
        },
        "alerts": [
            {
                "status": "firing",
                "labels": {
                    "alertname": "DemoApiHighErrorRate",
                    "service": "api",
                    "severity": "P1",
                    "fingerprint": "demo-api-high-error-rate",
                },
                "annotations": {
                    "summary": "Demo API is returning 5xx responses",
                    "description": (
                        "The demo checkout endpoint is failing with token validation errors."
                    ),
                },
                "startsAt": now,
                "generatorURL": "http://prometheus:9090/graph?g0.expr=demo_http_requests_total",
            },
        ],
    }


if __name__ == "__main__":
    asyncio.run(main())
