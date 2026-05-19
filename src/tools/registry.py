"""Tool registry with lookup, LLM export, and action-tier enforcement."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

from src.tools.types import (
    ALL_ACTION_TIERS,
    AUTO_APPROVED_TIERS,
    ActionTier,
    Tool,
    ToolDefinition,
    ToolResult,
)


class ToolRegistryError(Exception):
    """Base error for tool registry failures."""


class DuplicateToolError(ToolRegistryError):
    """Raised when a tool name is registered more than once."""


class ToolNotFoundError(ToolRegistryError):
    """Raised when a requested tool is not registered."""


class ToolTierDeniedError(ToolRegistryError):
    """Raised when a tool tier is not allowed for the current execution path."""


class InvalidToolError(ToolRegistryError):
    """Raised when a tool does not satisfy the registry contract."""


class ToolRegistry:
    """Central registry for all tools available to the agent."""

    def __init__(self, allowed_tiers: Iterable[ActionTier] | None = None) -> None:
        self._tools: dict[str, Tool] = {}
        self._allowed_tiers = frozenset(allowed_tiers or AUTO_APPROVED_TIERS)
        self._validate_allowed_tiers(self._allowed_tiers)

    @property
    def allowed_tiers(self) -> frozenset[ActionTier]:
        """Default tiers that may execute without extra approval."""

        return self._allowed_tiers

    def register(self, tool: Tool) -> None:
        """Register a tool instance by its unique name."""

        self._validate_tool(tool)
        if tool.name in self._tools:
            msg = f"Tool '{tool.name}' is already registered"
            raise DuplicateToolError(msg)

        self._tools[tool.name] = tool

    def register_many(self, tools: Iterable[Tool]) -> None:
        """Register multiple tools."""

        for tool in tools:
            self.register(tool)

    def get(self, name: str) -> Tool:
        """Return a registered tool by name."""

        try:
            return self._tools[name]
        except KeyError as error:
            msg = f"Tool '{name}' is not registered"
            raise ToolNotFoundError(msg) from error

    def list(self, tier: ActionTier | None = None) -> list[Tool]:
        """List registered tools, optionally filtered by action tier."""

        tools = self._tools.values()
        if tier is None:
            return list(tools)
        return [tool for tool in tools if tool.tier == tier]

    def definitions(self, tier: ActionTier | None = None) -> list[ToolDefinition]:
        """Return registered tools as Anthropic-compatible tool definitions."""

        return [tool.to_anthropic_definition() for tool in self.list(tier)]

    def anthropic_definitions(self, tier: ActionTier | None = None) -> list[dict[str, Any]]:
        """Return plain dictionaries for APIs expecting JSON-serializable tools."""

        return [definition.model_dump() for definition in self.definitions(tier)]

    async def execute(
        self,
        name: str,
        args: Mapping[str, Any] | None = None,
        *,
        allowed_tiers: Iterable[ActionTier] | None = None,
    ) -> ToolResult:
        """Execute a tool if its action tier is allowed."""

        tool = self.get(name)
        effective_allowed_tiers = frozenset(allowed_tiers or self._allowed_tiers)
        self._validate_allowed_tiers(effective_allowed_tiers)

        if tool.tier not in effective_allowed_tiers:
            msg = f"Tool '{name}' has tier '{tool.tier}', which is not allowed"
            raise ToolTierDeniedError(msg)

        return await tool.execute(**dict(args or {}))

    def require_tier_allowed(
        self,
        name: str,
        allowed_tiers: Iterable[ActionTier] | None = None,
    ) -> None:
        """Validate that a tool can execute under the given tier policy."""

        tool = self.get(name)
        effective_allowed_tiers = frozenset(allowed_tiers or self._allowed_tiers)
        self._validate_allowed_tiers(effective_allowed_tiers)
        if tool.tier not in effective_allowed_tiers:
            msg = f"Tool '{name}' has tier '{tool.tier}', which is not allowed"
            raise ToolTierDeniedError(msg)

    @staticmethod
    def _validate_tool(tool: Tool) -> None:
        if not tool.name:
            msg = "Tool name must not be empty"
            raise InvalidToolError(msg)
        if not tool.description:
            msg = f"Tool '{tool.name}' must have a description"
            raise InvalidToolError(msg)
        if tool.tier not in ALL_ACTION_TIERS:
            msg = f"Tool '{tool.name}' has invalid tier '{tool.tier}'"
            raise InvalidToolError(msg)
        if not isinstance(tool.parameters, dict):
            msg = f"Tool '{tool.name}' parameters must be a JSON Schema dictionary"
            raise InvalidToolError(msg)
        if tool.parameters.get("type") != "object":
            msg = f"Tool '{tool.name}' parameters must be a JSON Schema object"
            raise InvalidToolError(msg)

    @staticmethod
    def _validate_allowed_tiers(allowed_tiers: Iterable[ActionTier]) -> None:
        invalid_tiers = set(allowed_tiers) - ALL_ACTION_TIERS
        if invalid_tiers:
            joined = ", ".join(sorted(invalid_tiers))
            msg = f"Invalid allowed action tiers: {joined}"
            raise InvalidToolError(msg)
