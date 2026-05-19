"""Shared tool interface and result types."""

from abc import ABC, abstractmethod
from typing import Any, ClassVar, Literal

from pydantic import BaseModel, ConfigDict, Field

ActionTier = Literal["readonly", "safe", "reversible", "destructive"]

ALL_ACTION_TIERS: frozenset[ActionTier] = frozenset(
    {"readonly", "safe", "reversible", "destructive"},
)
AUTO_APPROVED_TIERS: frozenset[ActionTier] = frozenset({"readonly", "safe"})


class ToolResult(BaseModel):
    """Result returned by every tool execution."""

    model_config = ConfigDict(extra="forbid")

    success: bool
    data: Any = None
    error: str | None = None

    @classmethod
    def ok(cls, data: Any = None) -> "ToolResult":
        """Create a successful tool result."""

        return cls(success=True, data=data)

    @classmethod
    def fail(cls, error: str, data: Any = None) -> "ToolResult":
        """Create a failed tool result with an explanatory error."""

        return cls(success=False, data=data, error=error)


class ToolDefinition(BaseModel):
    """LLM-facing tool definition in Anthropic tool_use shape."""

    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]


class Tool(ABC):
    """Base class for all agent tools."""

    name: ClassVar[str]
    description: ClassVar[str]
    parameters: ClassVar[dict[str, Any]]
    tier: ClassVar[ActionTier]

    @abstractmethod
    async def execute(self, **kwargs: Any) -> ToolResult:
        """Run the tool with validated arguments from the agent loop."""

    def to_anthropic_definition(self) -> ToolDefinition:
        """Return the tool definition expected by Anthropic-compatible LLM APIs."""

        return ToolDefinition(
            name=self.name,
            description=self.description,
            input_schema=self.parameters,
        )
