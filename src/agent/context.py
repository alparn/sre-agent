"""Context building and state management for the SRE agent loop."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.agent.types import AgentStep, Decision, IncidentReport, IncidentStatus, Trigger
from src.tools.types import ToolResult

SYSTEM_PROMPT = """You are an autonomous SRE incident investigator.
Work in a tight OBSERVE -> REASON -> ACT -> LEARN loop.

Use tools for facts before making claims. Prefer read-only tools unless a higher tier is clearly
needed. Return either a tool call or a compact JSON decision:
{"type":"done","summary":"...","report":{"root_cause":"...","resolution":"..."}}
{"type":"needs_approval","action":"...","rationale":"..."}

Do not repeat the same tool call when it already returned useful data. Once you have enough
evidence to explain the alert, return a done decision instead of continuing to gather facts.
For demo incidents, alert labels, logs, and metrics are sufficient to produce a concise report.
"""


class AgentContext(BaseModel):
    """Mutable incident context converted into LLM chat messages each step."""

    model_config = ConfigDict(extra="forbid")

    trigger: Trigger
    started_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    current_hypothesis: str | None = None
    status: IncidentStatus = "active"
    steps: list[AgentStep] = Field(default_factory=list)
    observations: list[ToolResult] = Field(default_factory=list)
    decision_log: list[Decision] = Field(default_factory=list)
    final_summary: str | None = None
    root_cause: str | None = None
    resolution: str | None = None
    error: str | None = None

    @classmethod
    async def build(cls, trigger: Trigger) -> AgentContext:
        """Build initial context for a trigger.

        Phase 2 will enrich this with vault notes and baselines. Keeping this async now preserves
        the agent-core contract from the scope while the backing systems are added later.
        """

        return cls(trigger=trigger)

    def add_step(self, step: AgentStep) -> None:
        """Record a completed agent step and index its decision/observation."""

        self.steps.append(step)
        if step.decision is not None:
            self.decision_log.append(step.decision)
        if step.observation is not None:
            self.observations.append(step.observation)
        if step.error is not None:
            self.error = step.error

    def add_observation(self, observation: ToolResult) -> None:
        """Add an observation outside of a full step, mainly for approval outcomes."""

        self.observations.append(observation)

    def apply_done(self, decision: Decision) -> None:
        """Apply a terminal LLM decision to the context."""

        self.status = "resolved"
        self.final_summary = decision.summary or self.final_summary
        self.root_cause = (
            self._string_report_value(decision.report, "root_cause") or self.root_cause
        )
        self.resolution = (
            self._string_report_value(decision.report, "resolution") or self.resolution
        )

    def fail(self, error: str) -> None:
        """Mark the incident run as failed while keeping accumulated context."""

        self.status = "failed"
        self.error = error

    def exceed_max_steps(self) -> None:
        """Mark the run as stopped because it exhausted the step budget."""

        self.status = "max_steps_exceeded"
        self.error = f"Agent stopped after {len(self.steps)} steps without a done decision"

    def to_messages(self) -> list[dict[str, Any]]:
        """Convert the current incident state into LiteLLM-compatible chat messages."""

        payload = {
            "trigger": self.trigger.model_dump(mode="json"),
            "status": self.status,
            "current_hypothesis": self.current_hypothesis,
            "decision_log": [decision.model_dump(mode="json") for decision in self.decision_log],
            "observations": [
                observation.model_dump(mode="json") for observation in self.observations[-20:]
            ],
            "recent_steps": [step.model_dump(mode="json") for step in self.steps[-10:]],
        }
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Current incident context:\n"
                f"{json.dumps(payload, indent=2, sort_keys=True)}",
            },
        ]

    def to_report(self, completed_at: datetime | None = None) -> IncidentReport:
        """Create the public incident report for the current context."""

        completed = completed_at or datetime.now(UTC)
        affected_services = [self.trigger.service] if self.trigger.service else []
        summary = self.final_summary or self._fallback_summary()
        return IncidentReport(
            incident_id=self.trigger.id,
            status=self.status,
            severity=self.trigger.severity,
            title=self.trigger.title,
            affected_services=affected_services,
            summary=summary,
            root_cause=self.root_cause,
            resolution=self.resolution,
            error=self.error,
            started_at=self.started_at,
            completed_at=completed,
            duration_seconds=(completed - self.started_at).total_seconds(),
            steps=self.steps,
        )

    def to_markdown_log_entry(self, step: AgentStep) -> str:
        """Render a compact markdown entry suitable for daily vault agent notes."""

        payload = step.model_dump(mode="json")
        return (
            f"\n## Step {step.step_number} - {step.started_at.isoformat()}\n\n"
            f"Incident: `{self.trigger.id}` - {self.trigger.title}\n\n"
            "```json\n"
            f"{json.dumps(payload, indent=2, sort_keys=True)}\n"
            "```\n"
        )

    def _fallback_summary(self) -> str:
        if self.status == "resolved":
            return "Incident resolved by the agent."
        if self.error:
            return f"Incident investigation stopped: {self.error}"
        return "Incident investigation ended without a final diagnosis."

    @staticmethod
    def _string_report_value(report: dict[str, Any], key: str) -> str | None:
        value = report.get(key)
        return value if isinstance(value, str) and value else None
