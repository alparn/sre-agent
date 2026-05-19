"""Shared integration protocols without SDK import side effects."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol


class ComposioActionExecutor(Protocol):
    """Minimal boundary used by tools that execute Composio actions."""

    async def execute_action(
        self,
        action: str,
        params: Mapping[str, Any],
        *,
        entity_id: str | None = None,
        connected_account_id: str | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        """Execute a Composio action and return the raw SDK response."""
