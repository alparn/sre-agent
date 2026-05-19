"""Model routing rules for SRE agent LLM calls."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.config.schema import LLMConfig, Settings, Severity
from src.llm.client import LiteLLMClient, LLMResponse, Message, ToolSpec

TaskType = Literal["compression", "discovery_bulk", "reasoning", "critical_incident", "on_prem"]


class UnknownTaskTypeError(ValueError):
    """Raised when a caller requests an unsupported LLM task type."""


class ModelRoute(BaseModel):
    """Resolved model routing decision for a single LLM call."""

    model_config = ConfigDict(extra="forbid")

    task_type: TaskType
    model: str = Field(min_length=1)
    max_tokens: int = Field(gt=0)
    reason: str = Field(min_length=1)


class RouteTemplate(BaseModel):
    """Static route data before config-driven overrides are applied."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    model: str
    max_tokens: int = Field(gt=0)
    reason: str


TASK_ROUTES: dict[TaskType, RouteTemplate] = {
    "compression": RouteTemplate(model="sre-fast", max_tokens=500, reason="cheap_fast"),
    "discovery_bulk": RouteTemplate(model="sre-fast", max_tokens=2000, reason="high_volume"),
    "reasoning": RouteTemplate(model="sre-standard", max_tokens=4000, reason="balanced"),
    "critical_incident": RouteTemplate(
        model="sre-powerful",
        max_tokens=8000,
        reason="best_reasoning",
    ),
    "on_prem": RouteTemplate(model="sre-local", max_tokens=4000, reason="no_data_leaves_network"),
}


class ModelRouter:
    """Selects models by task type and delegates completion to LiteLLM."""

    def __init__(
        self,
        config: LLMConfig,
        *,
        client: LiteLLMClient | None = None,
    ) -> None:
        self.config = config
        self.client = client or LiteLLMClient(api_base=str(config.proxy_url))

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        client: LiteLLMClient | None = None,
    ) -> ModelRouter:
        """Build a router from the application's validated settings."""

        return cls(settings.llm, client=client)

    def select_route(self, task_type: TaskType, *, severity: Severity | None = None) -> ModelRoute:
        """Resolve the LiteLLM model alias and token limit for a task."""

        try:
            route = TASK_ROUTES[task_type]
        except KeyError as error:
            msg = f"Unsupported LLM task type: {task_type}"
            raise UnknownTaskTypeError(msg) from error

        model = self.config.default_model if task_type == "reasoning" else route.model
        reason = route.reason
        if severity in self.config.severity_override:
            model = self.config.severity_override[severity]
            reason = "severity_override"

        return ModelRoute(
            task_type=task_type,
            model=model,
            max_tokens=route.max_tokens,
            reason=reason,
        )

    async def complete(
        self,
        task_type: TaskType,
        messages: Sequence[Message],
        *,
        severity: Severity | None = None,
        tools: Sequence[ToolSpec] | None = None,
        max_tokens: int | None = None,
        temperature: float = 0.2,
        **kwargs: Any,
    ) -> LLMResponse:
        """Route and execute a LiteLLM completion request."""

        route = self.select_route(task_type, severity=severity)
        return await self.client.complete(
            model=route.model,
            messages=messages,
            max_tokens=max_tokens or route.max_tokens,
            tools=tools,
            temperature=temperature,
            **kwargs,
        )
