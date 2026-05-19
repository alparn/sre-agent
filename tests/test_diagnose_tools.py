from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.adapters.interface import (
    Alert,
    AlertStatus,
    Deployment,
    LogEntry,
    MetricPoint,
    MetricSeries,
    ServiceNode,
    Trace,
    TraceSpan,
)
from src.tools.diagnose import create_diagnose_tools
from src.tools.diagnose.correlate_events import CorrelateEventsTool
from src.tools.diagnose.diff_metrics import DiffMetricsTool
from src.tools.diagnose.find_anomalies import FindAnomaliesTool
from src.tools.diagnose.trace_bottleneck import TraceBottleneckTool


class FakeBackend:
    def __init__(self) -> None:
        self.metric_calls: list[tuple[str, datetime, datetime, str]] = []
        self.log_calls: list[tuple[str, datetime, datetime, str | None, int]] = []
        self.deployment_calls: list[tuple[datetime, str | None]] = []
        self.trace_calls: list[tuple[datetime, datetime, str | None, str | None]] = []

    async def get_logs(
        self,
        service: str,
        from_ts: datetime,
        to_ts: datetime,
        filter: str | None = None,
        limit: int = 100,
    ) -> list[LogEntry]:
        self.log_calls.append((service, from_ts, to_ts, filter, limit))
        return [
            LogEntry(
                timestamp=datetime(2026, 1, 1, 12, 10, tzinfo=UTC),
                service=service,
                message="database timeout",
                labels={"level": "error"},
            ),
        ]

    async def get_metrics(
        self,
        query: str,
        from_ts: datetime,
        to_ts: datetime,
        step: str = "60s",
    ) -> list[MetricSeries]:
        self.metric_calls.append((query, from_ts, to_ts, step))
        values = [1.0, 2.0, 3.0]
        if query == "spiky":
            values = [1.0, 1.0, 1.0, 10.0, 1.0]
        elif to_ts <= datetime(2026, 1, 1, 12, 0, tzinfo=UTC):
            values = [1.0, 1.0]
        elif from_ts >= datetime(2026, 1, 1, 12, 0, tzinfo=UTC):
            values = [3.0, 5.0]
        return [
            MetricSeries(
                query=query,
                metric={"service": "api"},
                points=[
                    MetricPoint(
                        timestamp=datetime(2026, 1, 1, 12, index, tzinfo=UTC),
                        value=value,
                    )
                    for index, value in enumerate(values)
                ],
            ),
        ]

    async def get_traces(
        self,
        from_ts: datetime,
        to_ts: datetime,
        service: str | None = None,
        trace_id: str | None = None,
        has_error: bool | None = None,
    ) -> list[Trace]:
        self.trace_calls.append((from_ts, to_ts, service, trace_id))
        return [
            Trace(
                trace_id=trace_id or "trace-1",
                service="api",
                duration_ms=250,
                has_error=True,
                spans=[
                    TraceSpan(span_id="fast", name="cache", service="api", duration_ms=20),
                    TraceSpan(
                        span_id="slow",
                        parent_span_id="fast",
                        name="database query",
                        service="db",
                        duration_ms=180,
                        status="error",
                    ),
                ],
            ),
        ]

    async def get_alerts(
        self,
        status: AlertStatus | None = None,
        service: str | None = None,
    ) -> list[Alert]:
        return []

    async def get_topology(self) -> list[ServiceNode]:
        return []

    async def get_deployments(
        self,
        since: datetime,
        service: str | None = None,
    ) -> list[Deployment]:
        self.deployment_calls.append((since, service))
        return [
            Deployment(
                service=service or "api",
                deployed_at=datetime(2026, 1, 1, 12, 5, tzinfo=UTC),
                version="v2",
                source="ci",
            ),
        ]


@pytest.mark.asyncio
async def test_correlate_events_combines_logs_metrics_and_deployments() -> None:
    backend = FakeBackend()
    tool = CorrelateEventsTool(backend)

    result = await tool.execute(
        service="api",
        from_ts="2026-01-01T12:00:00Z",
        to_ts="2026-01-01T13:00:00Z",
        metric_queries=["rps"],
        log_filter="error",
    )

    assert result.success is True
    assert result.data["counts"] == {
        "logs": 1,
        "metric_series": 1,
        "deployments": 1,
        "timeline_events": 2,
    }
    assert [event["type"] for event in result.data["timeline"]] == ["deployment", "log"]
    assert backend.log_calls[0][0] == "api"
    assert backend.deployment_calls == [(datetime(2026, 1, 1, 12, 0, tzinfo=UTC), "api")]


@pytest.mark.asyncio
async def test_diff_metrics_compares_before_and_after_windows() -> None:
    backend = FakeBackend()
    tool = DiffMetricsTool(backend)

    result = await tool.execute(
        timestamp="2026-01-01T12:00:00Z",
        window_minutes=15,
        metric_queries=["rps"],
    )

    assert result.success is True
    comparison = result.data["comparisons"][0]
    assert comparison["before"]["avg"] == 1.0
    assert comparison["after"]["avg"] == 4.0
    assert comparison["delta_avg"] == 3.0
    assert comparison["percent_change_avg"] == 300.0


@pytest.mark.asyncio
async def test_find_anomalies_flags_sudden_metric_changes() -> None:
    backend = FakeBackend()
    tool = FindAnomaliesTool(backend)

    result = await tool.execute(
        service="api",
        from_ts="2026-01-01T12:00:00Z",
        to_ts="2026-01-01T13:00:00Z",
        metric_queries=["spiky"],
        change_percent_threshold=100,
    )

    assert result.success is True
    assert result.data["anomaly_count"] >= 1
    assert result.data["anomalies"][0]["reason"] == "sudden_change"
    assert result.data["anomalies"][0]["value"] == 10.0


@pytest.mark.asyncio
async def test_trace_bottleneck_returns_slowest_and_error_spans() -> None:
    backend = FakeBackend()
    tool = TraceBottleneckTool(backend)

    result = await tool.execute(
        trace_id="trace-1",
        from_ts="2026-01-01T12:00:00Z",
        to_ts="2026-01-01T13:00:00Z",
    )

    assert result.success is True
    assert result.data["bottleneck"]["span_id"] == "slow"
    assert result.data["bottleneck"]["trace_duration_percent"] == 72.0
    assert result.data["error_spans"][0]["span_id"] == "slow"


def test_create_diagnose_tools_registers_expected_tools() -> None:
    tools = create_diagnose_tools(FakeBackend())

    assert {tool.name for tool in tools} == {
        "correlate_events",
        "diff_metrics",
        "find_anomalies",
        "trace_bottleneck",
    }
    assert {tool.tier for tool in tools} == {"readonly"}
