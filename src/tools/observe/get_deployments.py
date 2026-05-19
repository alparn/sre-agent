"""Read-only tool for querying deployment events."""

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


class GetDeploymentsParams(ObserveToolParams):
    """Arguments accepted by the get_deployments tool."""

    since: datetime = Field(description="Return deployments at or after this timestamp.")
    service: str | None = Field(default=None, min_length=1, description="Optional service filter.")


class GetDeploymentsTool(Tool):
    """Tool wrapper around ObservabilityBackend.get_deployments."""

    name = "get_deployments"
    description = "Return recent deployments with timestamps, optionally filtered by service."
    parameters = GetDeploymentsParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch deployments from the configured backend."""

        try:
            params = GetDeploymentsParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            deployments = await self.backend.get_deployments(
                since=params.since,
                service=params.service,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok(
            {"count": len(deployments), "deployments": dump_adapter_models(deployments)},
        )
