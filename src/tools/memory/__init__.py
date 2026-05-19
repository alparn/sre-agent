"""Memory tool registration helpers."""

from __future__ import annotations

from pathlib import Path

from src.tools.memory.vault_read import RecallFromVaultTool, VaultListLinksTool, VaultReadTool
from src.tools.memory.vault_search import VaultSearchTool
from src.tools.memory.vault_write import VaultWriteTool
from src.tools.types import Tool
from src.vault.reader import VaultReader
from src.vault.search import VaultSearchIndex
from src.vault.writer import VaultWriter


def create_memory_tools(
    vault_path: str | Path,
    *,
    git_auto_commit: bool = False,
    embedding_model: str = "all-MiniLM-L6-v2",
) -> list[Tool]:
    """Create all vault-backed memory tools for the configured vault."""

    reader = VaultReader(vault_path)
    writer = VaultWriter(vault_path, git_auto_commit=git_auto_commit)
    search_index = VaultSearchIndex(vault_path, embedding_model=embedding_model)

    return [
        VaultReadTool(reader),
        VaultWriteTool(writer),
        VaultSearchTool(search_index),
        VaultListLinksTool(reader),
        RecallFromVaultTool(reader),
    ]


__all__ = [
    "RecallFromVaultTool",
    "VaultListLinksTool",
    "VaultReadTool",
    "VaultSearchTool",
    "VaultWriteTool",
    "create_memory_tools",
]
