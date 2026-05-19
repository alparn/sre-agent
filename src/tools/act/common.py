"""Shared helpers for action tools that execute operational commands."""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from typing import Protocol

from pydantic import BaseModel, ConfigDict, ValidationError

from src.tools.types import ToolResult


class ActToolParams(BaseModel):
    """Base model for strict action tool argument validation."""

    model_config = ConfigDict(extra="forbid")


class CommandResult(BaseModel):
    """Normalized subprocess execution result."""

    model_config = ConfigDict(extra="forbid")

    command: list[str]
    exit_code: int
    stdout: str
    stderr: str

    @property
    def successful(self) -> bool:
        """Return whether the command exited successfully."""

        return self.exit_code == 0

    def to_public_dict(self) -> dict[str, object]:
        """Return command output safe for ToolResult data."""

        return self.model_dump()


class CommandRunner(Protocol):
    """Boundary for running local operational commands."""

    async def run(
        self,
        command: Sequence[str],
        *,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Execute a command and return captured output."""


class AsyncSubprocessRunner:
    """Command runner backed by asyncio subprocess execution."""

    async def run(
        self,
        command: Sequence[str],
        *,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        """Execute a command without invoking a shell."""

        process = await asyncio.create_subprocess_exec(
            *command,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(),
                timeout=timeout_seconds,
            )
        except TimeoutError:
            process.kill()
            await process.wait()
            raise

        return CommandResult(
            command=list(command),
            exit_code=process.returncode or 0,
            stdout=stdout.decode("utf-8", errors="replace"),
            stderr=stderr.decode("utf-8", errors="replace"),
        )


def invalid_args_result(tool_name: str, error: ValidationError) -> ToolResult:
    """Return a consistent validation failure for malformed LLM tool input."""

    return ToolResult.fail(
        f"Invalid {tool_name} arguments: {error}",
        data={"errors": error.errors()},
    )


def execution_error_result(tool_name: str, error: Exception) -> ToolResult:
    """Return a consistent execution failure without leaking stack traces."""

    return ToolResult.fail(f"{tool_name} failed: {error}")


def command_tool_result(result: CommandResult) -> ToolResult:
    """Convert command output into a success or failure ToolResult."""

    data = result.to_public_dict()
    if result.successful:
        return ToolResult.ok(data)
    return ToolResult.fail(
        f"Command exited with status {result.exit_code}",
        data=data,
    )
