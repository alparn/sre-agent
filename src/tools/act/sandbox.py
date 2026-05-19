"""Composio-backed code sandbox action tool."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar, Literal

from pydantic import Field, ValidationError

from src.integrations.types import ComposioActionExecutor
from src.tools.act.common import ActToolParams, invalid_args_result
from src.tools.types import Tool, ToolResult

SandboxLanguage = Literal["python", "bash", "javascript", "typescript"]


class RunCodeSandboxParams(ActToolParams):
    """Arguments accepted by the run_code_sandbox tool."""

    code: str = Field(min_length=1, description="Code to execute in the sandbox.")
    language: SandboxLanguage = Field(default="python")
    timeout_seconds: int = Field(default=60, gt=0, le=600)
    stdin: str | None = Field(default=None)
    files: dict[str, str] = Field(
        default_factory=dict,
        description="Optional filename-to-content map to make available to the sandbox.",
    )
    metadata: dict[str, Any] = Field(default_factory=dict)


class RunCodeSandboxTool(Tool):
    """Execute code through Composio's sandbox-compatible action boundary."""

    name = "run_code_sandbox"
    description = "Run code in a Composio-backed sandbox for high-risk diagnostics."
    parameters = RunCodeSandboxParams.model_json_schema()
    tier = "destructive"
    action: ClassVar[str] = "CODEINTERPRETER_EXECUTE_CODE"

    def __init__(
        self,
        client: ComposioActionExecutor,
        *,
        action: str | None = None,
    ) -> None:
        self.client = client
        if action is not None:
            self.action = action

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments, call Composio, and normalize the response."""

        try:
            params = RunCodeSandboxParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            response = await self.client.execute_action(
                self.action,
                self.to_composio_params(params),
            )
        except Exception as error:
            return ToolResult.fail(f"{self.name} failed via Composio: {error}")

        if response.get("error"):
            return ToolResult.fail(str(response["error"]), data=response)
        if response.get("successful") is False or response.get("successfull") is False:
            return ToolResult.fail(f"{self.name} was not successful", data=response)
        return ToolResult.ok(response)

    def to_composio_params(self, params: RunCodeSandboxParams) -> Mapping[str, Any]:
        """Convert public tool params into a generic Composio sandbox payload."""

        return params.model_dump(exclude_none=True)
