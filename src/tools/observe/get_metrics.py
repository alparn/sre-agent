"""Read-only tool for querying metric series."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import Field, ValidationError

from src.adapters.interface import ObservabilityBackend
from src.tools.observe.common import (
    ObserveToolParams,
    dump_adapter_models,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class GetMetricsParams(ObserveToolParams):
    """Arguments accepted by the get_metrics tool."""

    query: str = Field(min_length=1, description="PromQL-compatible metric query.")
    from_ts: datetime = Field(description="Inclusive start timestamp for the query range.")
    to_ts: datetime = Field(description="Exclusive end timestamp for the query range.")
    step: str = Field(default="60s", min_length=1, description="Query resolution, e.g. 60s.")


class GetMetricsTool(Tool):
    """Tool wrapper around ObservabilityBackend.get_metrics."""

    name = "get_metrics"
    description = "Query metrics with a PromQL-compatible query language."
    parameters = GetMetricsParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch metrics from the configured backend."""

        try:
            params = GetMetricsParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            series = await self.backend.get_metrics(
                query=params.query,
                from_ts=params.from_ts,
                to_ts=params.to_ts,
                step=params.step,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"count": len(series), "series": dump_adapter_models(series)})
