"""LLM-backed summarization for older agent steps."""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from src.agent.types import AgentStep
from src.llm.router import ModelRouter

COMPRESSION_SYSTEM_PROMPT = """You compress SRE incident investigation steps.
Keep facts, timelines, service names, symptoms, commands, observations, decisions, hypotheses,
and unresolved questions. Remove repetition and raw payload noise. Do not invent causes."""


class LLMStepCompressor:
    """Summarize old agent steps through the configured LiteLLM model router."""

    def __init__(
        self,
        model_router: ModelRouter,
        *,
        max_input_chars: int = 24000,
        max_tokens: int = 500,
    ) -> None:
        self.model_router = model_router
        self.max_input_chars = max_input_chars
        self.max_tokens = max_tokens

    async def summarize_steps(self, steps: Sequence[AgentStep]) -> str:
        """Return a compact summary of the supplied steps."""

        if not steps:
            return "No older agent steps were available for summarization."

        payload = [step.model_dump(mode="json") for step in steps]
        content = json.dumps(payload, indent=2, sort_keys=True, default=str)
        if len(content) > self.max_input_chars:
            content = content[: self.max_input_chars].rstrip() + "\n... truncated before summary"

        response = await self.model_router.complete(
            "compression",
            [
                {"role": "system", "content": COMPRESSION_SYSTEM_PROMPT},
                {
                    "role": "user",
                    "content": (
                        "Summarize these older SRE agent steps for future reasoning. "
                        "Return concise Markdown bullets.\n\n"
                        f"{content}"
                    ),
                },
            ],
            max_tokens=self.max_tokens,
            temperature=0.0,
        )
        return self._content_or_fallback(response.content, steps)

    @staticmethod
    def _content_or_fallback(content: str | None, steps: Sequence[AgentStep]) -> str:
        if content and content.strip():
            return content.strip()

        step_numbers = ", ".join(str(step.step_number) for step in steps)
        decisions = [
            step.decision.summary or step.decision.rationale or step.decision.type
            for step in steps
            if step.decision is not None
        ]
        fallback: dict[str, Any] = {
            "step_numbers": step_numbers,
            "decisions": decisions,
            "note": "Compression model returned no content.",
        }
        return json.dumps(fallback, indent=2, sort_keys=True)
