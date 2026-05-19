"""Filesystem watcher that keeps the vault semantic index fresh."""

from __future__ import annotations

import asyncio
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from watchfiles import Change, awatch

from src.vault.search import DEFAULT_INDEX_FILENAME, VaultSearchIndex


class VaultIndexer:
    """Re-index vault Markdown files once or continuously via watchfiles."""

    def __init__(
        self,
        search_index: VaultSearchIndex,
        *,
        debounce_seconds: float = 1.0,
    ) -> None:
        self.search_index = search_index
        self.debounce_seconds = debounce_seconds

    async def reindex_once(self) -> int:
        """Run a rebuild in a thread so callers do not block the event loop."""

        return await asyncio.to_thread(self.search_index.rebuild)

    async def watch(self, *, stop_event: Any | None = None, initial_rebuild: bool = True) -> None:
        """Watch the vault and rebuild the search index after Markdown changes."""

        if initial_rebuild:
            await self.reindex_once()

        async for changes in awatch(
            self.search_index.root,
            debounce=int(self.debounce_seconds * 1000),
            stop_event=stop_event,
        ):
            if self._should_reindex(changes):
                await self.reindex_once()

    @staticmethod
    def _should_reindex(changes: Iterable[tuple[Change, str]]) -> bool:
        for change, raw_path in changes:
            if change == Change.deleted:
                return True
            path = Path(raw_path)
            if path.name == DEFAULT_INDEX_FILENAME:
                continue
            if path.suffix == ".md":
                return True
        return False
