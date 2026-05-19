"""Safe tool for writing and updating Obsidian vault notes."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import Field, ValidationError, model_validator

from src.tools.memory.vault_read import (
    MemoryToolParams,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult
from src.vault.writer import NoteType, VaultWriter


class VaultWriteParams(MemoryToolParams):
    """Arguments accepted by the vault_write tool."""

    path: str | None = Field(
        default=None,
        min_length=1,
        description="Relative vault note path for raw writes or section appends.",
    )
    content: str | None = Field(
        default=None,
        min_length=1,
        description="Markdown content to write or append.",
    )
    overwrite: bool = Field(
        default=True,
        description="Whether raw writes and template writes may replace an existing note.",
    )
    section_heading: str | None = Field(
        default=None,
        min_length=1,
        description="Optional Markdown heading to append content under.",
    )
    note_type: NoteType | None = Field(
        default=None,
        description="Optional built-in template type: service, incident, pattern, or runbook.",
    )
    name: str | None = Field(
        default=None,
        min_length=1,
        description="Human-readable note name used for template writes.",
    )
    template_values: dict[str, Any] = Field(
        default_factory=dict,
        description="Template placeholders used when note_type and name are provided.",
    )
    commit_message: str | None = Field(
        default=None,
        min_length=1,
        description="Optional Git commit message when vault auto-commit is enabled.",
    )

    @model_validator(mode="after")
    def validate_write_mode(self) -> VaultWriteParams:
        """Ensure the provided fields describe exactly one supported write operation."""

        if self.note_type is not None or self.name is not None:
            if self.note_type is None or self.name is None:
                msg = "Template writes require both note_type and name"
                raise ValueError(msg)
            return self

        if self.path is None or self.content is None:
            msg = "Raw writes and section appends require both path and content"
            raise ValueError(msg)

        return self


class VaultWriteTool(Tool):
    """Tool wrapper around VaultWriter."""

    name = "vault_write"
    description = "Write, update, append to, or template-create a Markdown note in the vault."
    parameters = VaultWriteParams.model_json_schema()
    tier = "safe"

    def __init__(self, writer: VaultWriter) -> None:
        self.writer = writer

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and write to the configured vault."""

        try:
            params = VaultWriteParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            path = self._write(params)
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"path": self._relative_path(path), "written": True})

    def _write(self, params: VaultWriteParams) -> Path:
        if params.note_type is not None and params.name is not None:
            return self.writer.write_from_template(
                params.note_type,
                params.name,
                params.template_values,
                overwrite=params.overwrite,
                commit_message=params.commit_message,
            )

        if params.section_heading is not None:
            return self.writer.append_to_section(
                params.path or "",
                params.section_heading,
                params.content or "",
                commit_message=params.commit_message,
            )

        return self.writer.write_note(
            params.path or "",
            params.content or "",
            overwrite=params.overwrite,
            commit_message=params.commit_message,
        )

    def _relative_path(self, path: Path) -> str:
        return path.resolve().relative_to(self.writer.root).as_posix()
