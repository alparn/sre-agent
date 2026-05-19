"""Read-only tool for querying distributed traces."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Self

from pydantic import Field, ValidationError, model_validator

from src.adapters.interface import ObservabilityBackend
from src.tools.observe.common import (
    ObserveToolParams,
    dump_adapter_models,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class GetTracesParams(ObserveToolParams):
    """Arguments accepted by the get_traces tool."""

    from_ts: datetime = Field(description="Inclusive start timestamp for trace search.")
    to_ts: datetime = Field(description="Exclusive end timestamp for trace search.")
    service: str | None = Field(default=None, min_length=1, description="Optional service name.")
    trace_id: str | None = Field(default=None, min_length=1, description="Specific trace ID.")
    has_error: bool | None = Field(default=None, description="Whether to filter for error traces.")

    @model_validator(mode="after")
    def validate_search_filter(self) -> Self:
        """Require at least one narrowing trace selector."""

        if self.service is None and self.trace_id is None and self.has_error is None:
            msg = "At least one of service, trace_id, or has_error is required"
            raise ValueError(msg)
        return self


class GetTracesTool(Tool):
    """Tool wrapper around ObservabilityBackend.get_traces."""

    name = "get_traces"
    description = "Query traces by service, trace ID, time window, or error flag."
    parameters = GetTracesParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch traces from the configured backend."""

        try:
            params = GetTracesParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            traces = await self.backend.get_traces(
                from_ts=params.from_ts,
                to_ts=params.to_ts,
                service=params.service,
                trace_id=params.trace_id,
                has_error=params.has_error,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"count": len(traces), "traces": dump_adapter_models(traces)})
