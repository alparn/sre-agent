"""Read-only tool for detecting anomalous service metric patterns."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Self

from pydantic import Field, ValidationError, model_validator

from src.adapters.interface import MetricPoint, MetricSeries, ObservabilityBackend
from src.tools.diagnose.common import (
    DiagnoseToolParams,
    execution_error_result,
    flatten_metric_points,
    invalid_args_result,
    mean,
    percent_change,
    service_metric_queries,
    summarize_metric_series,
)
from src.tools.types import Tool, ToolResult


class FindAnomaliesParams(DiagnoseToolParams):
    """Arguments accepted by the find_anomalies tool."""

    service: str = Field(min_length=1, description="Service to inspect for anomalies.")
    from_ts: datetime = Field(description="Inclusive start timestamp for analysis.")
    to_ts: datetime = Field(description="Exclusive end timestamp for analysis.")
    metric_queries: list[str] | None = Field(
        default=None,
        description="Optional metric queries. Defaults to standard service health queries.",
    )
    metric_step: str = Field(default="60s", min_length=1, description="Metric query resolution.")
    zscore_threshold: float = Field(
        default=3.0,
        gt=0,
        description="Minimum absolute z-score to flag a point as anomalous.",
    )
    change_percent_threshold: float = Field(
        default=100.0,
        gt=0,
        description="Minimum point-to-point percent change to flag a sudden shift.",
    )
    min_samples: int = Field(default=5, ge=2, description="Minimum samples required per series.")
    max_anomalies: int = Field(default=50, gt=0, le=500, description="Maximum anomalies returned.")

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        """Require a non-empty time window."""

        if self.from_ts >= self.to_ts:
            msg = "from_ts must be before to_ts"
            raise ValueError(msg)
        return self


class FindAnomaliesTool(Tool):
    """Tool wrapper that identifies outliers and sudden metric changes."""

    name = "find_anomalies"
    description = "Detect anomalous metric patterns for a service."
    parameters = FindAnomaliesParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and find metric anomalies."""

        try:
            params = FindAnomaliesParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        queries = params.metric_queries or service_metric_queries(params.service)
        try:
            series = [
                item
                for query in queries
                for item in await self.backend.get_metrics(
                    query=query,
                    from_ts=params.from_ts,
                    to_ts=params.to_ts,
                    step=params.metric_step,
                )
            ]
        except Exception as error:
            return execution_error_result(self.name, error)

        anomalies = [
            anomaly
            for item in series
            for anomaly in self._series_anomalies(
                item,
                zscore_threshold=params.zscore_threshold,
                change_percent_threshold=params.change_percent_threshold,
                min_samples=params.min_samples,
            )
        ]
        anomalies = sorted(
            anomalies,
            key=lambda anomaly: (anomaly["timestamp"], anomaly["query"]),
        )[: params.max_anomalies]
        return ToolResult.ok(
            {
                "service": params.service,
                "window": {
                    "from": params.from_ts.isoformat(),
                    "to": params.to_ts.isoformat(),
                },
                "series_count": len(series),
                "anomaly_count": len(anomalies),
                "series_summaries": [summarize_metric_series(item) for item in series],
                "anomalies": anomalies,
            },
        )

    @staticmethod
    def _series_anomalies(
        series: MetricSeries,
        *,
        zscore_threshold: float,
        change_percent_threshold: float,
        min_samples: int,
    ) -> list[dict[str, Any]]:
        points = flatten_metric_points([series])
        if len(points) < min_samples:
            return []

        values = [point.value for point in points]
        average = mean(values)
        if average is None:
            return []
        stddev = math.sqrt(sum((value - average) ** 2 for value in values) / len(values))

        anomalies: list[dict[str, Any]] = []
        for index, point in enumerate(points):
            zscore = (point.value - average) / stddev if stddev > 0 else 0.0
            if abs(zscore) >= zscore_threshold:
                anomalies.append(
                    FindAnomaliesTool._anomaly(
                        series=series,
                        point=point,
                        reason="zscore",
                        zscore=zscore,
                        percent_change_from_previous=None,
                    ),
                )
            if index == 0:
                continue
            previous = points[index - 1].value
            change = percent_change(previous, point.value)
            if change is not None and math.isfinite(change):
                if abs(change) >= change_percent_threshold:
                    anomalies.append(
                        FindAnomaliesTool._anomaly(
                            series=series,
                            point=point,
                            reason="sudden_change",
                            zscore=zscore,
                            percent_change_from_previous=change,
                        ),
                    )
        return anomalies

    @staticmethod
    def _anomaly(
        *,
        series: MetricSeries,
        point: MetricPoint,
        reason: str,
        zscore: float,
        percent_change_from_previous: float | None,
    ) -> dict[str, Any]:
        return {
            "query": series.query,
            "metric": series.metric,
            "timestamp": point.timestamp.isoformat(),
            "value": point.value,
            "reason": reason,
            "zscore": zscore,
            "percent_change_from_previous": percent_change_from_previous,
        }


__all__ = ["FindAnomaliesParams", "FindAnomaliesTool"]
