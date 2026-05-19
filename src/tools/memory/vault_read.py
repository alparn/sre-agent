"""Read-only tools for loading Obsidian vault notes into agent context."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.tools.types import Tool, ToolResult
from src.vault.reader import VaultReader


class MemoryToolParams(BaseModel):
    """Base model for strict memory tool argument validation."""

    model_config = ConfigDict(extra="forbid")


def invalid_args_result(tool_name: str, error: ValidationError) -> ToolResult:
    """Return a consistent validation failure for malformed LLM tool input."""

    return ToolResult.fail(f"Invalid {tool_name} arguments: {error}")


def execution_error_result(tool_name: str, error: Exception) -> ToolResult:
    """Return a consistent execution failure without leaking stack traces."""

    return ToolResult.fail(f"{tool_name} failed: {error}")


class VaultReadParams(MemoryToolParams):
    """Arguments accepted by the vault_read tool."""

    reference: str = Field(
        min_length=1,
        description="Relative note path, filename stem, title, or Obsidian wikilink target.",
    )
    include_linked: bool = Field(
        default=False,
        description="Whether to include directly linked notes in the response.",
    )
    max_link_depth: int = Field(
        default=1,
        ge=0,
        le=3,
        description="Maximum recursive wikilink depth when include_linked is true.",
    )


class VaultListLinksParams(MemoryToolParams):
    """Arguments accepted by the vault_list_links tool."""

    reference: str = Field(
        min_length=1,
        description="Relative note path, filename stem, title, or Obsidian wikilink target.",
    )


class RecallFromVaultParams(VaultReadParams):
    """Arguments accepted by the recall_from_vault tool."""

    include_linked: bool = Field(
        default=True,
        description="Whether to include directly linked notes in the recalled context.",
    )


class VaultReadTool(Tool):
    """Tool wrapper around VaultReader.read_note."""

    name = "vault_read"
    description = "Read a Markdown note from the Obsidian vault."
    parameters = VaultReadParams.model_json_schema()
    tier = "readonly"

    def __init__(self, reader: VaultReader) -> None:
        self.reader = reader

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and return the requested vault note."""

        try:
            params = VaultReadParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            note = self.reader.read_note(
                params.reference,
                include_linked=params.include_linked,
                max_link_depth=params.max_link_depth,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok(note.model_dump())


class VaultListLinksTool(Tool):
    """Tool wrapper around VaultReader link extraction."""

    name = "vault_list_links"
    description = "List all Obsidian wikilinks referenced by a vault note."
    parameters = VaultListLinksParams.model_json_schema()
    tier = "readonly"

    def __init__(self, reader: VaultReader) -> None:
        self.reader = reader

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and return the note's wikilinks."""

        try:
            params = VaultListLinksParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            note = self.reader.read_note(params.reference)
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok({"path": note.path, "count": len(note.links), "links": note.links})


class RecallFromVaultTool(Tool):
    """Tool wrapper for loading previously evicted context back into memory."""

    name = "recall_from_vault"
    description = "Load a vault note, usually evicted context, back into working memory."
    parameters = RecallFromVaultParams.model_json_schema()
    tier = "readonly"

    def __init__(self, reader: VaultReader) -> None:
        self.reader = reader

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and return recall-friendly context data."""

        try:
            params = RecallFromVaultParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            note = self.reader.read_note(
                params.reference,
                include_linked=params.include_linked,
                max_link_depth=params.max_link_depth,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok(
            {
                "source": note.path,
                "title": note.title,
                "content": note.content,
                "links": note.links,
                "linked_notes": note.linked_notes,
            },
        )
