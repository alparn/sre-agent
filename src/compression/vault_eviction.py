"""Persist cold incident context to the vault and return recall references."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, Field

from src.agent.context import AgentContext
from src.agent.types import AgentStep
from src.vault.writer import VaultWriter, slugify


class VaultReference(BaseModel):
    """Pointer to a cold context artifact stored in the vault."""

    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1)
    title: str = Field(min_length=1)
    step_numbers: list[int] = Field(default_factory=list)


class VaultEvictor:
    """Write full cold steps to the vault before replacing them in prompt context."""

    def __init__(self, writer: VaultWriter) -> None:
        self.writer = writer

    async def evict_steps(
        self,
        context: AgentContext,
        steps: Sequence[AgentStep],
        *,
        reason: str,
    ) -> VaultReference:
        """Persist steps as Markdown JSON and return a recallable reference."""

        if not steps:
            msg = "Cannot evict an empty step set"
            raise ValueError(msg)

        first_step = steps[0].step_number
        last_step = steps[-1].step_number
        timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
        incident_slug = slugify(context.trigger.id)
        title = f"Cold context for {context.trigger.title} steps {first_step}-{last_step}"
        relative_path = (
            f"agent-notes/compression/{incident_slug}/"
            f"steps-{first_step}-{last_step}-{timestamp}.md"
        )
        payload = {
            "incident": context.trigger.model_dump(mode="json"),
            "reason": reason,
            "evicted_at": datetime.now(UTC).isoformat(),
            "steps": [step.model_dump(mode="json") for step in steps],
        }
        content = (
            f"# {title}\n\n"
            f"Incident: `{context.trigger.id}` - {context.trigger.title}\n\n"
            f"Reason: {reason}\n\n"
            "Recall with `recall_from_vault` using this path when full detail is needed.\n\n"
            "```json\n"
            f"{json.dumps(payload, indent=2, sort_keys=True, default=str)}\n"
            "```\n"
        )
        path = self.writer.write_note(
            relative_path,
            content,
            overwrite=True,
            commit_message=f"Evict cold context for incident {context.trigger.id}",
        )
        return VaultReference(
            path=path.resolve().relative_to(self.writer.root).as_posix(),
            title=title,
            step_numbers=[step.step_number for step in steps],
        )
