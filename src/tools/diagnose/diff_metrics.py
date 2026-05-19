"""Read-only tool for before/after metric comparison around a timestamp."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, Self

from pydantic import Field, ValidationError, model_validator

from src.adapters.interface import ObservabilityBackend
from src.tools.diagnose.common import (
    DiagnoseToolParams,
    execution_error_result,
    flatten_metric_points,
    invalid_args_result,
    mean,
    percent_change,
    service_metric_queries,
)
from src.tools.types import Tool, ToolResult


class DiffMetricsParams(DiagnoseToolParams):
    """Arguments accepted by the diff_metrics tool."""

    timestamp: datetime = Field(description="Center timestamp, often an alert or deploy time.")
    window_minutes: int = Field(
        default=30,
        gt=0,
        le=1440,
        description="Minutes to compare before and after the timestamp.",
    )
    metric_queries: list[str] | None = Field(
        default=None,
        description="Metric queries to compare. Required unless service is provided.",
    )
    service: str | None = Field(
        default=None,
        min_length=1,
        description="Optional service name used to build default health queries.",
    )
    metric_step: str = Field(default="60s", min_length=1, description="Metric query resolution.")

    @model_validator(mode="after")
    def validate_query_source(self) -> Self:
        """Require explicit queries or a service for default queries."""

        if not self.metric_queries and self.service is None:
            msg = "metric_queries or service is required"
            raise ValueError(msg)
        return self


class DiffMetricsTool(Tool):
    """Tool wrapper that compares metric behavior before and after an event."""

    name = "diff_metrics"
    description = "Compare metric values before and after a timestamp."
    parameters = DiffMetricsParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and compute before/after metric deltas."""

        try:
            params = DiffMetricsParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        queries = params.metric_queries or service_metric_queries(params.service or "")
        delta = timedelta(minutes=params.window_minutes)
        before_from = params.timestamp - delta
        after_to = params.timestamp + delta
        comparisons: list[dict[str, Any]] = []

        try:
            for query in queries:
                before_series = await self.backend.get_metrics(
                    query=query,
                    from_ts=before_from,
                    to_ts=params.timestamp,
                    step=params.metric_step,
                )
                after_series = await self.backend.get_metrics(
                    query=query,
                    from_ts=params.timestamp,
                    to_ts=after_to,
                    step=params.metric_step,
                )
                comparisons.append(
                    self._comparison(
                        query=query,
                        before_values=[
                            point.value for point in flatten_metric_points(before_series)
                        ],
                        after_values=[
                            point.value for point in flatten_metric_points(after_series)
                        ],
                    ),
                )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok(
            {
                "timestamp": params.timestamp.isoformat(),
                "window_minutes": params.window_minutes,
                "before_window": {
                    "from": before_from.isoformat(),
                    "to": params.timestamp.isoformat(),
                },
                "after_window": {
                    "from": params.timestamp.isoformat(),
                    "to": after_to.isoformat(),
                },
                "comparisons": comparisons,
            },
        )

    @staticmethod
    def _comparison(
        *,
        query: str,
        before_values: list[float],
        after_values: list[float],
    ) -> dict[str, Any]:
        before_avg = mean(before_values)
        after_avg = mean(after_values)
        return {
            "query": query,
            "before": {
                "sample_count": len(before_values),
                "avg": before_avg,
                "min": min(before_values) if before_values else None,
                "max": max(before_values) if before_values else None,
            },
            "after": {
                "sample_count": len(after_values),
                "avg": after_avg,
                "min": min(after_values) if after_values else None,
                "max": max(after_values) if after_values else None,
            },
            "delta_avg": after_avg - before_avg
            if before_avg is not None and after_avg is not None
            else None,
            "percent_change_avg": percent_change(before_avg, after_avg),
        }


__all__ = ["DiffMetricsParams", "DiffMetricsTool"]
