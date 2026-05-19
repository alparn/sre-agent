"""Token budget management and staged context compression."""

from __future__ import annotations

import json
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import tiktoken
from pydantic import BaseModel, ConfigDict, Field, model_validator

from src.agent.context import AgentContext
from src.agent.types import AgentStep
from src.compression.llm_compressor import LLMStepCompressor
from src.compression.rule_compressors import RuleBasedCompressor
from src.compression.vault_eviction import VaultEvictor, VaultReference
from src.llm.router import ModelRouter
from src.tools.types import ToolResult
from src.vault.writer import VaultWriter


class TokenBudgetConfig(BaseModel):
    """Thresholds and retention windows for the compression pipeline."""

    model_config = ConfigDict(extra="forbid")

    total_token_limit: int = Field(default=100_000, gt=0)
    rule_compress_threshold: float = Field(default=0.70, gt=0.0, lt=1.0)
    llm_summarize_threshold: float = Field(default=0.85, gt=0.0, lt=1.0)
    vault_evict_threshold: float = Field(default=0.95, gt=0.0, lt=1.0)
    hot_step_count: int = Field(default=10, ge=1)
    hot_observation_count: int = Field(default=10, ge=1)
    warm_step_count: int = Field(default=10, ge=0)
    encoding_name: str = Field(default="cl100k_base", min_length=1)

    @model_validator(mode="after")
    def validate_threshold_order(self) -> TokenBudgetConfig:
        """Ensure staged compression thresholds are monotonic."""

        if not (
            self.rule_compress_threshold
            < self.llm_summarize_threshold
            < self.vault_evict_threshold
        ):
            msg = "Compression thresholds must be ordered: rule < llm < vault"
            raise ValueError(msg)
        return self


class TokenBudgetSnapshot(BaseModel):
    """Debug metadata for one compression pass."""

    model_config = ConfigDict(extra="forbid")

    before_tokens: int = Field(ge=0)
    after_tokens: int = Field(ge=0)
    total_token_limit: int = Field(gt=0)
    actions: list[str] = Field(default_factory=list)

    @property
    def before_ratio(self) -> float:
        return self.before_tokens / self.total_token_limit

    @property
    def after_ratio(self) -> float:
        return self.after_tokens / self.total_token_limit


class TokenBudgetManager:
    """Apply rule compression, LLM summaries, and vault eviction by token pressure."""

    def __init__(
        self,
        *,
        config: TokenBudgetConfig | None = None,
        rule_compressor: RuleBasedCompressor | None = None,
        llm_compressor: LLMStepCompressor | None = None,
        vault_evictor: VaultEvictor | None = None,
    ) -> None:
        self.config = config or TokenBudgetConfig()
        self.rule_compressor = rule_compressor or RuleBasedCompressor()
        self.llm_compressor = llm_compressor
        self.vault_evictor = vault_evictor
        self._encoding = tiktoken.get_encoding(self.config.encoding_name)
        self.last_snapshot: TokenBudgetSnapshot | None = None

    async def compress(self, context: AgentContext) -> AgentContext:
        """Return a prompt-sized context while preserving recall references."""

        before_tokens = self.count_context_tokens(context)
        before_ratio = before_tokens / self.config.total_token_limit
        actions: list[str] = []

        if before_ratio < self.config.rule_compress_threshold:
            self.last_snapshot = TokenBudgetSnapshot(
                before_tokens=before_tokens,
                after_tokens=before_tokens,
                total_token_limit=self.config.total_token_limit,
                actions=actions,
            )
            return context

        compressed = context.model_copy(deep=True)
        self._apply_rule_compression(compressed)
        actions.append("rule_compress")
        current_tokens = self.count_context_tokens(compressed)

        if (
            current_tokens / self.config.total_token_limit >= self.config.llm_summarize_threshold
            and self.llm_compressor is not None
        ):
            llm_applied = await self._apply_llm_summary(compressed)
            if llm_applied:
                actions.append("llm_summarize")
                current_tokens = self.count_context_tokens(compressed)

        if (
            current_tokens / self.config.total_token_limit >= self.config.vault_evict_threshold
            and self.vault_evictor is not None
        ):
            evicted = await self._apply_vault_eviction(context, compressed)
            if evicted:
                actions.append("vault_evict")
                current_tokens = self.count_context_tokens(compressed)

        self.last_snapshot = TokenBudgetSnapshot(
            before_tokens=before_tokens,
            after_tokens=current_tokens,
            total_token_limit=self.config.total_token_limit,
            actions=actions,
        )
        return compressed

    def count_context_tokens(self, context: AgentContext) -> int:
        """Estimate the chat-message token footprint for the current context."""

        return self.count_tokens(context.to_messages())

    def count_tokens(self, value: Any) -> int:
        """Estimate tokens for arbitrary JSON-serializable content."""

        text = value if isinstance(value, str) else json.dumps(value, sort_keys=True, default=str)
        return len(self._encoding.encode(text))

    def _apply_rule_compression(self, context: AgentContext) -> None:
        hot_observations = self.config.hot_observation_count
        if len(context.observations) > hot_observations:
            retained = context.observations[-hot_observations:]
            context.observations = [
                self.rule_compressor.compress_tool_result(observation)
                for observation in context.observations[:-hot_observations]
            ] + retained

        hot_steps = self.config.hot_step_count
        if len(context.steps) <= hot_steps:
            return

        cold_steps = context.steps[:-hot_steps]
        context.steps = [
            self._compress_step_observation(step, "rule_compress") for step in cold_steps
        ] + context.steps[-hot_steps:]

    async def _apply_llm_summary(self, context: AgentContext) -> bool:
        if self.llm_compressor is None:
            return False

        warm_candidates = self._non_hot_steps(context)
        if len(warm_candidates) < 2 or self._has_llm_summary(context):
            return False

        try:
            summary = await self.llm_compressor.summarize_steps(warm_candidates)
        except Exception:
            return False

        source_steps = [step.step_number for step in warm_candidates]
        summary_result = ToolResult.ok(
            {
                "compressed": True,
                "compression": {
                    "content_type": "agent_steps",
                    "strategy": "llm_summary",
                    "source_steps": source_steps,
                },
                "data": summary,
            },
        )
        context.observations.insert(0, summary_result)
        context.steps = [
            self._step_with_summary_ref(step, summary, source_steps, is_primary=index == 0)
            if step.step_number in source_steps
            else step
            for index, step in enumerate(context.steps)
        ]
        return True

    async def _apply_vault_eviction(
        self,
        original_context: AgentContext,
        compressed_context: AgentContext,
    ) -> bool:
        if self.vault_evictor is None:
            return False

        evictable_steps = self._cold_steps_for_eviction(original_context)
        if not evictable_steps:
            return False

        try:
            reference = await self.vault_evictor.evict_steps(
                original_context,
                evictable_steps,
                reason="Token budget exceeded emergency vault eviction threshold.",
            )
        except Exception:
            return False

        step_numbers = {step.step_number for step in evictable_steps}
        compressed_context.steps = [
            self._step_with_vault_reference(step, reference)
            if step.step_number in step_numbers
            else step
            for step in compressed_context.steps
        ]
        compressed_context.observations.insert(
            0,
            ToolResult.ok(
                {
                    "compressed": True,
                    "compression": {
                        "content_type": "agent_steps",
                        "strategy": "vault_eviction",
                        "source_steps": sorted(step_numbers),
                    },
                    "data": (
                        f"Cold context evicted to vault note `{reference.path}`. "
                        "Use `recall_from_vault` to load full details."
                    ),
                },
            ),
        )
        return True

    def _non_hot_steps(self, context: AgentContext) -> list[AgentStep]:
        if len(context.steps) <= self.config.hot_step_count:
            return []
        return context.steps[: -self.config.hot_step_count]

    def _cold_steps_for_eviction(self, context: AgentContext) -> list[AgentStep]:
        retained = self.config.hot_step_count + self.config.warm_step_count
        if len(context.steps) <= retained:
            if len(context.steps) <= self.config.hot_step_count:
                return []
            return context.steps[: -self.config.hot_step_count]
        return context.steps[:-retained]

    def _compress_step_observation(self, step: AgentStep, strategy: str) -> AgentStep:
        if step.observation is None:
            return step
        observation = self.rule_compressor.compress_tool_result(step.observation)
        data = observation.data
        if isinstance(data, dict):
            data["strategy"] = strategy
        return step.model_copy(update={"observation": observation})

    @staticmethod
    def _step_with_summary_ref(
        step: AgentStep,
        summary: str,
        source_steps: Sequence[int],
        *,
        is_primary: bool,
    ) -> AgentStep:
        data = {
            "compressed": True,
            "compression": {
                "content_type": "agent_steps",
                "strategy": "llm_summary",
                "source_steps": list(source_steps),
            },
            "data": summary
            if is_primary
            else f"Covered by LLM summary for steps {source_steps[0]}-{source_steps[-1]}.",
        }
        return step.model_copy(update={"observation": ToolResult.ok(data)})

    @staticmethod
    def _step_with_vault_reference(step: AgentStep, reference: VaultReference) -> AgentStep:
        data = {
            "compressed": True,
            "compression": {
                "content_type": "agent_steps",
                "strategy": "vault_eviction",
                "source_steps": reference.step_numbers,
            },
            "data": (
                f"Full step detail evicted to `{reference.path}`. "
                "Use `recall_from_vault` to retrieve it."
            ),
        }
        return step.model_copy(update={"observation": ToolResult.ok(data)})

    @staticmethod
    def _has_llm_summary(context: AgentContext) -> bool:
        return any(
            isinstance(observation.data, dict)
            and isinstance(observation.data.get("compression"), dict)
            and observation.data["compression"].get("strategy") == "llm_summary"
            for observation in context.observations
        )


def create_token_budget_manager(
    model_router: ModelRouter,
    vault_path: str | Path,
    *,
    git_auto_commit: bool = False,
    config: TokenBudgetConfig | None = None,
) -> TokenBudgetManager:
    """Build the default Phase 4 compression pipeline."""

    writer = VaultWriter(vault_path, git_auto_commit=git_auto_commit)
    return TokenBudgetManager(
        config=config,
        llm_compressor=LLMStepCompressor(model_router),
        vault_evictor=VaultEvictor(writer),
    )
