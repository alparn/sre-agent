"""Read-only tool for querying alerts."""

from __future__ import annotations

from typing import Any

from pydantic import Field, ValidationError

from src.adapters.interface import AlertStatus, ObservabilityBackend
from src.tools.observe.common import (
    ObserveToolParams,
    dump_adapter_models,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class GetAlertsParams(ObserveToolParams):
    """Arguments accepted by the get_alerts tool."""

    status: AlertStatus | None = Field(
        default=None,
        description="Optional alert status filter: firing or resolved.",
    )
    service: str | None = Field(default=None, min_length=1, description="Optional service filter.")


class GetAlertsTool(Tool):
    """Tool wrapper around ObservabilityBackend.get_alerts."""

    name = "get_alerts"
    description = "List active or resolved alerts, optionally filtered by service."
    parameters = GetAlertsParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch alerts from the configured backend."""

        try:
            params = GetAlertsParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            alerts = await self.backend.get_alerts(status=params.status, service=params.service)
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"count": len(alerts), "alerts": dump_adapter_models(alerts)})
