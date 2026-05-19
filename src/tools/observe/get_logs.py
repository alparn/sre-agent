"""Read-only tool for querying service logs."""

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


class GetLogsParams(ObserveToolParams):
    """Arguments accepted by the get_logs tool."""

    service: str = Field(min_length=1, description="Service name to query logs for.")
    from_ts: datetime = Field(description="Inclusive start timestamp for the log window.")
    to_ts: datetime = Field(description="Exclusive end timestamp for the log window.")
    filter: str | None = Field(default=None, description="Optional backend-specific log filter.")
    limit: int = Field(default=100, gt=0, le=1000, description="Maximum number of log entries.")


class GetLogsTool(Tool):
    """Tool wrapper around ObservabilityBackend.get_logs."""

    name = "get_logs"
    description = "Query logs by service, time window, and optional filter."
    parameters = GetLogsParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch logs from the configured observability backend."""

        try:
            params = GetLogsParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            logs = await self.backend.get_logs(
                service=params.service,
                from_ts=params.from_ts,
                to_ts=params.to_ts,
                filter=params.filter,
                limit=params.limit,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"count": len(logs), "logs": dump_adapter_models(logs)})
