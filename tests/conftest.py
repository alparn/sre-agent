from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

import pytest

from src.agent.types import Trigger
from src.llm.client import LLMResponse
from src.tools.types import ActionTier, Tool, ToolResult


@pytest.fixture
def sample_trigger() -> Trigger:
    return Trigger(
        id="incident-1",
        source="alertmanager",
        title="API error rate high",
        severity="P1",
        service="api",
        description="5xx rate exceeded the SLO burn threshold.",
        labels={"alertname": "HighErrorRate", "service": "api"},
    )


class RecordingTool(Tool):
    name = "get_logs"
    description = "Return test logs."
    parameters = {
        "type": "object",
        "properties": {"service": {"type": "string"}},
        "required": ["service"],
    }
    tier: ActionTier = "readonly"

    def __init__(self, result: ToolResult | None = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self.result = result or ToolResult.ok({"logs": [{"message": "db timeout"}]})

    async def execute(self, **kwargs: Any) -> ToolResult:
        self.calls.append(dict(kwargs))
        return self.result


class RecordingDestructiveTool(RecordingTool):
    name = "rollback_deployment"
    description = "Roll back a deployment."
    parameters = {
        "type": "object",
        "properties": {"deployment": {"type": "string"}},
        "required": ["deployment"],
    }
    tier: ActionTier = "destructive"


@dataclass
class FakeModelRouter:
    responses: list[LLMResponse]
    calls: list[dict[str, Any]] = field(default_factory=list)

    async def complete(
        self,
        task_type: str,
        messages: list[Mapping[str, Any]],
        **kwargs: Any,
    ) -> LLMResponse:
        self.calls.append({"task_type": task_type, "messages": messages, **kwargs})
        if not self.responses:
            raise AssertionError("FakeModelRouter has no queued responses")
        return self.responses.pop(0)


class FailingModelRouter:
    def __init__(self, error: Exception) -> None:
        self.error = error

    async def complete(self, *_args: Any, **_kwargs: Any) -> LLMResponse:
        raise self.error


class RecordingApprovalGate:
    def __init__(self, approved: bool = True) -> None:
        self.approved = approved
        self.requests: list[dict[str, Any]] = []

    async def request(
        self,
        action: str,
        *,
        tier: ActionTier = "destructive",
        tool: str | None = None,
        args: Mapping[str, Any] | None = None,
    ) -> bool:
        self.requests.append(
            {
                "action": action,
                "tier": tier,
                "tool": tool,
                "args": dict(args or {}),
            },
        )
        return self.approved


class RecordingIncidentWriter:
    def __init__(self) -> None:
        self.contexts: list[Any] = []

    async def write_incident_note(self, context: Any) -> None:
        self.contexts.append(context)


class RecordingStepLogger:
    def __init__(self) -> None:
        self.steps: list[Any] = []

    async def log_step(self, _context: Any, step: Any) -> None:
        self.steps.append(step)
