"""Shared helpers for read-only observability tools."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from src.tools.types import ToolResult


class ObserveToolParams(BaseModel):
    """Base model for strict tool argument validation."""

    model_config = ConfigDict(extra="forbid")


def dump_adapter_models(items: list[Any]) -> list[dict[str, Any]]:
    """Serialize adapter Pydantic models into JSON-safe dictionaries."""

    return [item.model_dump(mode="json") for item in items]


def invalid_args_result(tool_name: str, error: ValidationError) -> ToolResult:
    """Return a consistent validation failure for malformed LLM tool input."""

    return ToolResult.fail(f"Invalid {tool_name} arguments: {error}")


def execution_error_result(tool_name: str, error: Exception) -> ToolResult:
    """Return a consistent execution failure without leaking stack traces."""

    return ToolResult.fail(f"{tool_name} failed: {error}")
