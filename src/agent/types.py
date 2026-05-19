"""Shared types for the SRE agent runtime."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any, Literal, Self
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.config.schema import Severity
from src.tools.types import ToolResult

DecisionType = Literal["tool_call", "needs_approval", "done"]
IncidentStatus = Literal["active", "resolved", "failed", "max_steps_exceeded"]


class Trigger(BaseModel):
    """Incoming incident trigger from alerts, webhooks, or manual invocations."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1)
    source: str = Field(min_length=1)
    title: str = Field(min_length=1)
    severity: Severity = "P3"
    service: str | None = None
    description: str | None = None
    starts_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    raw: dict[str, Any] = Field(default_factory=dict)


class Decision(BaseModel):
    """Normalized LLM decision consumed by the agent loop."""

    model_config = ConfigDict(extra="forbid")

    type: DecisionType
    tool: str | None = None
    args: dict[str, Any] = Field(default_factory=dict)
    action: str | None = None
    summary: str | None = None
    rationale: str | None = None
    confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    report: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="after")
    def validate_decision_shape(self) -> Self:
        """Ensure required fields are present for actionable decisions."""

        if self.type == "tool_call" and not self.tool:
            msg = "tool_call decisions require a tool name"
            raise ValueError(msg)
        if self.type == "needs_approval" and not self.action:
            msg = "needs_approval decisions require an action description"
            raise ValueError(msg)
        return self


class AgentStep(BaseModel):
    """A single OBSERVE/REASON/ACT iteration in an incident investigation."""

    model_config = ConfigDict(extra="forbid")

    step_number: int = Field(ge=1)
    started_at: datetime
    completed_at: datetime | None = None
    decision: Decision | None = None
    observation: ToolResult | None = None
    error: str | None = None


class IncidentReport(BaseModel):
    """Final report returned by the agent run."""

    model_config = ConfigDict(extra="forbid")

    incident_id: str
    status: IncidentStatus
    severity: Severity
    title: str
    affected_services: list[str] = Field(default_factory=list)
    summary: str
    root_cause: str | None = None
    resolution: str | None = None
    error: str | None = None
    started_at: datetime
    completed_at: datetime
    duration_seconds: float = Field(ge=0.0)
    steps: list[AgentStep] = Field(default_factory=list)
