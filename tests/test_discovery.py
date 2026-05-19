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
)
from src.discovery.baselines import BaselineDiscovery
from src.discovery.topology import TopologyDiscovery
from src.vault.writer import VaultWriter


class FakeBackend:
    async def get_logs(
        self,
        service: str,
        from_ts: datetime,
        to_ts: datetime,
        filter: str | None = None,
        limit: int = 100,
    ) -> list[LogEntry]:
        return []

    async def get_metrics(
        self,
        query: str,
        from_ts: datetime,
        to_ts: datetime,
        step: str = "60s",
    ) -> list[MetricSeries]:
        points = [
            MetricPoint(timestamp=datetime(2026, 1, 1, hour, tzinfo=UTC), value=float(hour + 1))
            for hour in range(4)
        ]
        return [MetricSeries(query=query, metric={"service": "api"}, points=points)]

    async def get_traces(
        self,
        from_ts: datetime,
        to_ts: datetime,
        service: str | None = None,
        trace_id: str | None = None,
        has_error: bool | None = None,
    ) -> list[Trace]:
        return []

    async def get_alerts(
        self,
        status: AlertStatus | None = None,
        service: str | None = None,
    ) -> list[Alert]:
        return [
            Alert(
                status="firing",
                labels={"alertname": "HighErrorRate", "service": "api"},
                annotations={"summary": "API errors are elevated"},
                starts_at=datetime(2026, 1, 1, tzinfo=UTC),
                service="api",
            ),
        ]

    async def get_topology(self) -> list[ServiceNode]:
        return [
            ServiceNode(
                service="api",
                dependencies=["db"],
                metadata={"language": "python", "criticality": "high"},
            ),
            ServiceNode(service="db"),
        ]

    async def get_deployments(
        self,
        since: datetime,
        service: str | None = None,
    ) -> list[Deployment]:
        return [
            Deployment(
                service="api",
                deployed_at=datetime(2026, 1, 2, tzinfo=UTC),
                version="v1",
                source="ci",
            ),
        ]


@pytest.mark.asyncio
async def test_topology_discovery_writes_service_and_topology_notes(tmp_path) -> None:
    writer = VaultWriter(tmp_path)
    discovery = TopologyDiscovery(FakeBackend(), writer)

    result = await discovery.run_once()

    assert result.services_seen == 2
    assert (tmp_path / "services/api.md").exists()
    topology = (tmp_path / "infrastructure/topology.md").read_text(encoding="utf-8")
    assert "[[services/api|api]]" in topology
    assert "HighErrorRate" in topology


@pytest.mark.asyncio
async def test_baseline_discovery_calculates_percentiles_and_writes_notes(tmp_path) -> None:
    writer = VaultWriter(tmp_path)
    discovery = BaselineDiscovery(FakeBackend(), writer, lookback_days=1)

    baselines = await discovery.recalculate(["api"])

    assert baselines[0].metrics[0].p50 == pytest.approx(2.5)
    content = (tmp_path / "infrastructure/baselines.md").read_text(encoding="utf-8")
    assert "Metric Baselines" in content
    assert "api" in content
