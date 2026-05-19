"""Shared helpers for read-only diagnostic tools."""

from __future__ import annotations

import math
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel, ConfigDict

from src.adapters.interface import MetricPoint, MetricSeries
from src.tools.observe.common import execution_error_result, invalid_args_result


class DiagnoseToolParams(BaseModel):
    """Base model for strict diagnostic tool argument validation."""

    model_config = ConfigDict(extra="forbid")


DEFAULT_SERVICE_METRIC_QUERIES: dict[str, str] = {
    "error_rate": (
        'sum(rate(http_requests_total{{service="{service}",status=~"5.."}}[5m])) '
        '/ clamp_min(sum(rate(http_requests_total{{service="{service}"}}[5m])), 1)'
    ),
    "latency_ms": (
        'histogram_quantile(0.95, '
        'sum(rate(http_request_duration_seconds_bucket{{service="{service}"}}[5m])) by (le)) '
        "* 1000"
    ),
    "rps": 'sum(rate(http_requests_total{{service="{service}"}}[5m]))',
}


def service_metric_queries(service: str) -> list[str]:
    """Return default PromQL-compatible diagnostics for a service."""

    escaped = escape_label_value(service)
    return [
        template.format(service=escaped)
        for template in DEFAULT_SERVICE_METRIC_QUERIES.values()
    ]


def escape_label_value(value: str) -> str:
    """Escape a string for use inside a Prometheus label matcher."""

    return value.replace("\\", "\\\\").replace('"', '\\"')


def flatten_metric_points(series: Iterable[MetricSeries]) -> list[MetricPoint]:
    """Return all finite points sorted by timestamp."""

    points = [
        point
        for item in series
        for point in item.points
        if math.isfinite(point.value)
    ]
    return sorted(points, key=lambda point: point.timestamp)


def summarize_metric_series(series: MetricSeries) -> dict[str, Any]:
    """Summarize one metric series for compact LLM consumption."""

    points = flatten_metric_points([series])
    values = [point.value for point in points]
    first = values[0] if values else None
    last = values[-1] if values else None
    delta = last - first if first is not None and last is not None else None
    average = sum(values) / len(values) if values else None
    return {
        "query": series.query,
        "metric": series.metric,
        "sample_count": len(values),
        "min": min(values) if values else None,
        "max": max(values) if values else None,
        "avg": average,
        "first": first,
        "last": last,
        "delta": delta,
        "percent_change": percent_change(first, last),
    }


def percent_change(before: float | None, after: float | None) -> float | None:
    """Return percentage change, keeping zero baselines explicit."""

    if before is None or after is None:
        return None
    if before == 0:
        return None if after == 0 else math.inf
    return ((after - before) / abs(before)) * 100


def mean(values: list[float]) -> float | None:
    """Return arithmetic mean for non-empty values."""

    return sum(values) / len(values) if values else None


__all__ = [
    "DEFAULT_SERVICE_METRIC_QUERIES",
    "DiagnoseToolParams",
    "escape_label_value",
    "execution_error_result",
    "flatten_metric_points",
    "invalid_args_result",
    "mean",
    "percent_change",
    "service_metric_queries",
    "summarize_metric_series",
]
