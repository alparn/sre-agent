"""Runbook execution tool for Markdown notes stored in the vault."""

from __future__ import annotations

import re
from typing import Any

from pydantic import Field, ValidationError

from src.tools.act.common import (
    ActToolParams,
    AsyncSubprocessRunner,
    CommandResult,
    CommandRunner,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult
from src.vault.reader import VaultReader

RUNNABLE_LANGUAGES = {"bash", "sh", "shell"}
FENCED_CODE_BLOCK_PATTERN = re.compile(
    r"```(?P<language>[^\n`]*)\n(?P<body>.*?)```",
    re.DOTALL,
)
ROLLBACK_SECTION_PATTERN = re.compile(r"^##\s+Rollback\b", re.IGNORECASE | re.MULTILINE)


class RunRunbookParams(ActToolParams):
    """Arguments accepted by the run_runbook tool."""

    reference: str = Field(
        min_length=1,
        description="Vault note reference, usually under runbooks/.",
    )
    dry_run: bool = Field(
        default=False,
        description="Return runnable steps without executing them.",
    )
    include_rollback: bool = Field(
        default=False,
        description="Include commands in the rollback section.",
    )
    timeout_seconds: int = Field(default=300, gt=0, le=3600)
    max_steps: int = Field(default=20, gt=0, le=100)


class RunbookStep(ActToolParams):
    """A shell code block extracted from a runbook."""

    index: int
    language: str
    command: str


def executable_content(content: str, *, include_rollback: bool) -> str:
    """Return the portion of a runbook eligible for execution."""

    if include_rollback:
        return content
    rollback_match = ROLLBACK_SECTION_PATTERN.search(content)
    if rollback_match is None:
        return content
    return content[: rollback_match.start()]


def extract_runbook_steps(
    content: str,
    *,
    include_rollback: bool = False,
    max_steps: int = 20,
) -> list[RunbookStep]:
    """Extract runnable shell code blocks from Markdown runbook content."""

    steps: list[RunbookStep] = []
    scoped_content = executable_content(content, include_rollback=include_rollback)
    for match in FENCED_CODE_BLOCK_PATTERN.finditer(scoped_content):
        language = match.group("language").strip().split(maxsplit=1)[0].lower()
        if language not in RUNNABLE_LANGUAGES:
            continue
        command = match.group("body").strip()
        if not command:
            continue
        steps.append(RunbookStep(index=len(steps) + 1, language=language, command=command))
        if len(steps) >= max_steps:
            break
    return steps


class RunRunbookTool(Tool):
    """Execute shell code blocks from an Obsidian-compatible runbook note."""

    name = "run_runbook"
    description = "Execute runnable shell code blocks from a Markdown runbook in the vault."
    parameters = RunRunbookParams.model_json_schema()
    tier = "reversible"

    def __init__(self, reader: VaultReader, runner: CommandRunner | None = None) -> None:
        self.reader = reader
        self.runner = runner or AsyncSubprocessRunner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments, load the runbook, and execute its shell steps."""

        try:
            params = RunRunbookParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            note = self.reader.read_note(params.reference)
            steps = extract_runbook_steps(
                note.content,
                include_rollback=params.include_rollback,
                max_steps=params.max_steps,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        if not steps:
            return ToolResult.fail(
                "Runbook contains no runnable shell code blocks",
                data={"source": note.path, "title": note.title},
            )

        public_steps = [step.model_dump() for step in steps]
        if params.dry_run:
            return ToolResult.ok(
                {
                    "source": note.path,
                    "title": note.title,
                    "dry_run": True,
                    "steps": public_steps,
                },
            )

        results: list[dict[str, Any]] = []
        for step in steps:
            result = await self._run_step(step, timeout_seconds=params.timeout_seconds)
            results.append({"step": step.model_dump(), "result": result.model_dump()})
            if not result.successful:
                return ToolResult.fail(
                    f"Runbook step {step.index} failed with status {result.exit_code}",
                    data={
                        "source": note.path,
                        "title": note.title,
                        "completed": len(results) - 1,
                        "results": results,
                    },
                )

        return ToolResult.ok(
            {
                "source": note.path,
                "title": note.title,
                "completed": len(results),
                "results": results,
            },
        )

    async def _run_step(self, step: RunbookStep, *, timeout_seconds: int) -> CommandResult:
        return await self.runner.run(
            ["/bin/sh", "-c", step.command],
            timeout_seconds=timeout_seconds,
        )
