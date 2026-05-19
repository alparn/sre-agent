"""Read-only tool for fetching service topology."""

from __future__ import annotations

from typing import Any

from pydantic import ValidationError

from src.adapters.interface import ObservabilityBackend
from src.tools.observe.common import (
    ObserveToolParams,
    dump_adapter_models,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class GetTopologyParams(ObserveToolParams):
    """Arguments accepted by the get_topology tool."""


class GetTopologyTool(Tool):
    """Tool wrapper around ObservabilityBackend.get_topology."""

    name = "get_topology"
    description = "Return the known service dependency graph."
    parameters = GetTopologyParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and fetch topology from the configured backend."""

        try:
            GetTopologyParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            services = await self.backend.get_topology()
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"count": len(services), "services": dump_adapter_models(services)})
