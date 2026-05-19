"""Platform-neutral observability adapter interface and shared result types."""

from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

AlertStatus = Literal["firing", "resolved"]


class StrictAdapterModel(BaseModel):
    """Base model for normalized observability data."""

    model_config = ConfigDict(extra="forbid")


class LogEntry(StrictAdapterModel):
    """A normalized log line returned by any observability backend."""

    timestamp: datetime
    message: str
    service: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


class MetricPoint(StrictAdapterModel):
    """A single metric sample."""

    timestamp: datetime
    value: float


class MetricSeries(StrictAdapterModel):
    """A normalized time series."""

    query: str
    metric: dict[str, str] = Field(default_factory=dict)
    points: list[MetricPoint] = Field(default_factory=list)


class TraceSpan(StrictAdapterModel):
    """A span within a distributed trace."""

    span_id: str
    parent_span_id: str | None = None
    name: str
    service: str | None = None
    start_time: datetime | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    status: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)


class Trace(StrictAdapterModel):
    """A normalized trace summary with optional spans."""

    trace_id: str
    service: str | None = None
    name: str | None = None
    start_time: datetime | None = None
    duration_ms: float | None = Field(default=None, ge=0)
    has_error: bool = False
    spans: list[TraceSpan] = Field(default_factory=list)
    raw: dict[str, Any] = Field(default_factory=dict)


class Alert(StrictAdapterModel):
    """A normalized alert from the configured alerting backend."""

    status: AlertStatus
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    service: str | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class ServiceNode(StrictAdapterModel):
    """A service and its known dependency edges."""

    service: str
    dependencies: list[str] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class Deployment(StrictAdapterModel):
    """A normalized deployment event."""

    service: str
    deployed_at: datetime
    version: str | None = None
    environment: str | None = None
    source: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class ObservabilityBackend(ABC):
    """Unified contract used by tools instead of vendor-specific APIs."""

    @abstractmethod
    async def get_logs(
        self,
        service: str,
        from_ts: datetime,
        to_ts: datetime,
        filter: str | None = None,
        limit: int = 100,
    ) -> list[LogEntry]:
        """Return logs for a service in a time window."""

    @abstractmethod
    async def get_metrics(
        self,
        query: str,
        from_ts: datetime,
        to_ts: datetime,
        step: str = "60s",
    ) -> list[MetricSeries]:
        """Return PromQL-compatible metric series."""

    @abstractmethod
    async def get_traces(
        self,
        from_ts: datetime,
        to_ts: datetime,
        service: str | None = None,
        trace_id: str | None = None,
        has_error: bool | None = None,
    ) -> list[Trace]:
        """Return trace summaries or a specific trace."""

    @abstractmethod
    async def get_alerts(
        self,
        status: AlertStatus | None = None,
        service: str | None = None,
    ) -> list[Alert]:
        """Return alerts filtered by status or service."""

    @abstractmethod
    async def get_topology(self) -> list[ServiceNode]:
        """Return the known service dependency graph."""

    @abstractmethod
    async def get_deployments(
        self,
        since: datetime,
        service: str | None = None,
    ) -> list[Deployment]:
        """Return deployment events since the given timestamp."""
