from __future__ import annotations

from datetime import UTC, datetime

import httpx
import pytest
import respx

from src.adapters.grafana import GrafanaAdapter, GrafanaAdapterError


@pytest.mark.asyncio
@respx.mock
async def test_grafana_get_logs_maps_loki_streams() -> None:
    route = respx.get("http://loki/loki/api/v1/query_range").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {
                            "stream": {"service": "api", "level": "error"},
                            "values": [
                                ["1767225601000000000", "second"],
                                ["1767225600000000000", "first"],
                            ],
                        },
                    ],
                },
            },
        ),
    )
    adapter = GrafanaAdapter(
        loki_url="http://loki/",
        prometheus_url="http://prometheus",
        tempo_url="http://tempo",
        alertmanager_url="http://alertmanager",
    )

    logs = await adapter.get_logs(
        "api",
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 1, 0, 5, tzinfo=UTC),
        filter="error",
        limit=50,
    )
    await adapter.aclose()

    assert route.called
    assert route.calls.last.request.url.params["query"] == '{service="api"} |= "error"'
    assert logs[0].message == "first"
    assert logs[1].message == "second"
    assert logs[0].service == "api"
    assert logs[0].labels["level"] == "error"


@pytest.mark.asyncio
@respx.mock
async def test_grafana_get_metrics_maps_prometheus_range_result() -> None:
    respx.get("http://prometheus/api/v1/query_range").mock(
        return_value=httpx.Response(
            200,
            json={
                "status": "success",
                "data": {
                    "result": [
                        {
                            "metric": {"service": "api", "__name__": "http_requests_total"},
                            "values": [[1767225600, "12.5"], [1767225660, "14"]],
                        },
                    ],
                },
            },
        ),
    )
    adapter = GrafanaAdapter(
        loki_url="http://loki",
        prometheus_url="http://prometheus/",
        tempo_url="http://tempo",
        alertmanager_url="http://alertmanager",
    )

    series = await adapter.get_metrics(
        "sum(rate(http_requests_total[5m]))",
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 1, 0, 5, tzinfo=UTC),
        step="60s",
    )
    await adapter.aclose()

    assert len(series) == 1
    assert series[0].metric["service"] == "api"
    assert [point.value for point in series[0].points] == [12.5, 14.0]


@pytest.mark.asyncio
@respx.mock
async def test_grafana_get_trace_by_id_maps_resource_spans() -> None:
    respx.get("http://tempo/api/traces/trace-1").mock(
        return_value=httpx.Response(
            200,
            json={
                "batches": [
                    {
                        "resource": {
                            "attributes": [
                                {"key": "service.name", "value": {"stringValue": "api"}},
                            ],
                        },
                        "scopeSpans": [
                            {
                                "spans": [
                                    {
                                        "spanId": "span-1",
                                        "name": "GET /checkout",
                                        "startTimeUnixNano": "1767225600000000000",
                                        "endTimeUnixNano": "1767225600250000000",
                                        "status": {"code": "ERROR"},
                                    },
                                ],
                            },
                        ],
                    },
                ],
            },
        ),
    )
    adapter = GrafanaAdapter(
        loki_url="http://loki",
        prometheus_url="http://prometheus",
        tempo_url="http://tempo/",
        alertmanager_url="http://alertmanager",
    )

    traces = await adapter.get_traces(
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 1, 1, 0, 5, tzinfo=UTC),
        trace_id="trace-1",
    )
    await adapter.aclose()

    assert len(traces) == 1
    assert traces[0].trace_id == "trace-1"
    assert traces[0].service == "api"
    assert traces[0].duration_ms == 250.0
    assert traces[0].has_error is True
    assert traces[0].spans[0].status == "error"


@pytest.mark.asyncio
@respx.mock
async def test_grafana_get_alerts_filters_alertmanager_payload() -> None:
    route = respx.get("http://alertmanager/api/v2/alerts").mock(
        return_value=httpx.Response(
            200,
            json=[
                {
                    "labels": {"service": "api", "alertname": "HighErrorRate"},
                    "annotations": {"summary": "API errors"},
                    "status": {"state": "active"},
                    "startsAt": "2026-01-01T00:00:00Z",
                },
                {
                    "labels": {"service": "worker", "alertname": "QueueBacklog"},
                    "status": {"state": "active"},
                },
            ],
        ),
    )
    adapter = GrafanaAdapter(
        loki_url="http://loki",
        prometheus_url="http://prometheus",
        tempo_url="http://tempo",
        alertmanager_url="http://alertmanager/",
    )

    alerts = await adapter.get_alerts(status="firing", service="api")
    await adapter.aclose()

    assert route.called
    assert alerts[0].service == "api"
    assert alerts[0].labels["alertname"] == "HighErrorRate"
    assert alerts[0].annotations["summary"] == "API errors"
    assert len(alerts) == 1


@pytest.mark.asyncio
@respx.mock
async def test_grafana_raises_backend_error_for_unsuccessful_payload() -> None:
    respx.get("http://prometheus/api/v1/query_range").mock(
        return_value=httpx.Response(200, json={"status": "error", "error": "bad query"}),
    )
    adapter = GrafanaAdapter(
        loki_url="http://loki",
        prometheus_url="http://prometheus",
        tempo_url="http://tempo",
        alertmanager_url="http://alertmanager",
    )

    with pytest.raises(GrafanaAdapterError, match="Prometheus query failed: bad query"):
        await adapter.get_metrics(
            "bad",
            datetime(2026, 1, 1, tzinfo=UTC),
            datetime(2026, 1, 1, 0, 5, tzinfo=UTC),
        )
    await adapter.aclose()
