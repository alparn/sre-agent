"""Read-only tool for semantic search across vault notes."""

from __future__ import annotations

from typing import Any

from pydantic import Field, ValidationError

from src.tools.memory.vault_read import (
    MemoryToolParams,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult
from src.vault.search import VaultSearchIndex


class VaultSearchParams(MemoryToolParams):
    """Arguments accepted by the vault_search tool."""

    query: str = Field(
        min_length=1,
        description="Natural-language search query for relevant vault notes.",
    )
    limit: int = Field(
        default=5,
        gt=0,
        le=20,
        description="Maximum number of search hits to return.",
    )
    rebuild_if_empty: bool = Field(
        default=True,
        description="Rebuild the semantic index automatically when it is missing or empty.",
    )


class VaultSearchTool(Tool):
    """Tool wrapper around VaultSearchIndex.search."""

    name = "vault_search"
    description = "Search semantically across Markdown notes in the Obsidian vault."
    parameters = VaultSearchParams.model_json_schema()
    tier = "readonly"

    def __init__(self, index: VaultSearchIndex) -> None:
        self.index = index

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and return semantic vault search results."""

        try:
            params = VaultSearchParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            results = self.index.search(
                params.query,
                limit=params.limit,
                rebuild_if_empty=params.rebuild_if_empty,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        return ToolResult.ok(
            {
                "count": len(results),
                "results": [result.model_dump() for result in results],
            },
        )
