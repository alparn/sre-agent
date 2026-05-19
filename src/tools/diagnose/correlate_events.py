"""Read-only tool for correlating logs, metrics, and deployments in a time window."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Self

from pydantic import Field, ValidationError, model_validator

from src.adapters.interface import ObservabilityBackend
from src.tools.diagnose.common import (
    DiagnoseToolParams,
    execution_error_result,
    invalid_args_result,
    service_metric_queries,
    summarize_metric_series,
)
from src.tools.observe.common import dump_adapter_models
from src.tools.types import Tool, ToolResult


class CorrelateEventsParams(DiagnoseToolParams):
    """Arguments accepted by the correlate_events tool."""

    service: str = Field(min_length=1, description="Service to investigate.")
    from_ts: datetime = Field(description="Inclusive start timestamp for the correlation window.")
    to_ts: datetime = Field(description="Exclusive end timestamp for the correlation window.")
    metric_queries: list[str] | None = Field(
        default=None,
        description="Optional metric queries. Defaults to standard service health queries.",
    )
    log_filter: str | None = Field(
        default=None,
        description="Optional backend-specific log filter, for example error or exception.",
    )
    log_limit: int = Field(default=100, gt=0, le=1000, description="Maximum logs to inspect.")
    metric_step: str = Field(default="60s", min_length=1, description="Metric query resolution.")

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        """Require a non-empty time window."""

        if self.from_ts >= self.to_ts:
            msg = "from_ts must be before to_ts"
            raise ValueError(msg)
        return self


class CorrelateEventsTool(Tool):
    """Tool wrapper that builds a compact incident timeline from observability signals."""

    name = "correlate_events"
    description = "Cross-correlate logs, metrics, and deployments for a service in a time window."
    parameters = CorrelateEventsParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch correlated observability signals."""

        try:
            params = CorrelateEventsParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        queries = params.metric_queries or service_metric_queries(params.service)
        try:
            logs = await self.backend.get_logs(
                service=params.service,
                from_ts=params.from_ts,
                to_ts=params.to_ts,
                filter=params.log_filter,
                limit=params.log_limit,
            )
            metric_series = [
                series
                for query in queries
                for series in await self.backend.get_metrics(
                    query=query,
                    from_ts=params.from_ts,
                    to_ts=params.to_ts,
                    step=params.metric_step,
                )
            ]
            deployments = await self.backend.get_deployments(
                since=params.from_ts,
                service=params.service,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        deployments_in_window = [
            deployment for deployment in deployments if deployment.deployed_at < params.to_ts
        ]
        timeline = self._timeline(logs, deployments_in_window)
        return ToolResult.ok(
            {
                "service": params.service,
                "window": {
                    "from": params.from_ts.isoformat(),
                    "to": params.to_ts.isoformat(),
                },
                "counts": {
                    "logs": len(logs),
                    "metric_series": len(metric_series),
                    "deployments": len(deployments_in_window),
                    "timeline_events": len(timeline),
                },
                "timeline": timeline,
                "metrics": [summarize_metric_series(series) for series in metric_series],
                "logs": dump_adapter_models(logs),
                "deployments": dump_adapter_models(deployments_in_window),
            },
        )

    @staticmethod
    def _timeline(logs: list[Any], deployments: list[Any]) -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        for deployment in deployments:
            events.append(
                {
                    "timestamp": deployment.deployed_at,
                    "type": "deployment",
                    "service": deployment.service,
                    "summary": deployment.version or deployment.source or "deployment",
                    "data": deployment.model_dump(mode="json"),
                },
            )
        for log in logs:
            events.append(
                {
                    "timestamp": log.timestamp,
                    "type": "log",
                    "service": log.service,
                    "summary": log.message,
                    "data": log.model_dump(mode="json"),
                },
            )
        return [
            event | {"timestamp": event["timestamp"].isoformat()}
            for event in sorted(events, key=lambda item: item["timestamp"])
        ]


__all__ = ["CorrelateEventsParams", "CorrelateEventsTool"]
