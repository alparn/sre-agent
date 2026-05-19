"""Composio client setup and async execution boundary."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.config.schema import ComposioConfig


class ComposioClientConfig(BaseModel):
    """Runtime options for the Composio SDK wrapper."""

    model_config = ConfigDict(extra="forbid")

    api_key: str = Field(min_length=1)
    entity_id: str = Field(default="default", min_length=1)
    max_retries: int = Field(default=3, ge=1)


class ComposioClient:
    """Async wrapper around Composio's synchronous Python SDK."""

    def __init__(self, config: ComposioClientConfig) -> None:
        # The SDK writes its cache directory during import, so keep the import
        # inside the concrete runtime client instead of pure type/tool modules.
        from composio import ComposioToolSet

        self.config = config
        self._toolset = ComposioToolSet(
            api_key=config.api_key,
            entity_id=config.entity_id,
            max_retries=config.max_retries,
            lock=False,
        )

    async def execute_action(
        self,
        action: str,
        params: Mapping[str, Any],
        *,
        entity_id: str | None = None,
        connected_account_id: str | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        """Execute a Composio action without blocking the event loop."""

        return await asyncio.to_thread(
            self._execute_action_sync,
            action,
            dict(params),
            entity_id,
            connected_account_id,
            text,
        )

    def _execute_action_sync(
        self,
        action: str,
        params: dict[str, Any],
        entity_id: str | None,
        connected_account_id: str | None,
        text: str | None,
    ) -> dict[str, Any]:
        response = self._toolset.execute_action(
            action=action,
            params=params,
            entity_id=entity_id,
            connected_account_id=connected_account_id,
            text=text,
        )
        if isinstance(response, dict):
            return response
        return {"data": response}


def create_composio_client(config: ComposioConfig) -> ComposioClient:
    """Create the Composio client from validated application config."""

    return ComposioClient(ComposioClientConfig(api_key=config.api_key))
