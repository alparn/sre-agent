"""Obsidian-compatible vault primitives for agent memory."""

from src.vault.indexer import VaultIndexer
from src.vault.reader import VaultNote, VaultPathError, VaultReader, VaultReadError
from src.vault.search import SearchResult, VaultSearchIndex
from src.vault.writer import VaultWriter

__all__ = [
    "SearchResult",
    "VaultIndexer",
    "VaultNote",
    "VaultPathError",
    "VaultReadError",
    "VaultReader",
    "VaultSearchIndex",
    "VaultWriter",
]
