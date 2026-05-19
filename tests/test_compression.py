from __future__ import annotations

from datetime import UTC, datetime

import pytest

from src.agent.context import AgentContext
from src.agent.types import AgentStep, Decision, Trigger
from src.compression.budget_manager import TokenBudgetConfig, TokenBudgetManager
from src.compression.llm_compressor import LLMStepCompressor
from src.compression.rule_compressors import RuleBasedCompressor
from src.compression.vault_eviction import VaultEvictor
from src.llm.client import LLMResponse
from src.tools.types import ToolResult
from src.vault.writer import VaultWriter


class FakeModelRouter:
    async def complete(self, *args, **kwargs) -> LLMResponse:
        return LLMResponse(model="sre-fast", content="- Earlier steps saw repeated auth failures.")


def test_rule_compressor_deduplicates_logs() -> None:
    compressor = RuleBasedCompressor()
    result = ToolResult.ok(
        {
            "logs": [
                {"timestamp": "2026-01-01T00:00:00Z", "message": "token validation failed"},
                {"timestamp": "2026-01-01T00:00:01Z", "message": "token validation failed"},
                {"timestamp": "2026-01-01T00:00:02Z", "message": "db timeout"},
            ],
        },
    )

    compressed = compressor.compress_tool_result(result)

    assert compressed.success is True
    assert compressed.data["compressed"] is True
    assert '2x "token validation failed"' in compressed.data["data"]


@pytest.mark.asyncio
async def test_token_budget_rule_compresses_old_observations() -> None:
    context = _context_with_steps(step_count=6, payload="error " * 500)
    manager = TokenBudgetManager(
        config=TokenBudgetConfig(
            total_token_limit=300,
            rule_compress_threshold=0.1,
            llm_summarize_threshold=0.8,
            vault_evict_threshold=0.9,
            hot_step_count=2,
            hot_observation_count=2,
        ),
    )

    compressed = await manager.compress(context)

    assert manager.last_snapshot is not None
    assert "rule_compress" in manager.last_snapshot.actions
    assert compressed.observations[0].data["compressed"] is True
    assert compressed.steps[0].observation is not None
    assert compressed.steps[0].observation.data["compressed"] is True


@pytest.mark.asyncio
async def test_token_budget_summarizes_and_evicts_to_vault(tmp_path) -> None:
    context = _context_with_steps(step_count=8, payload="very large payload " * 800)
    manager = TokenBudgetManager(
        config=TokenBudgetConfig(
            total_token_limit=50,
            rule_compress_threshold=0.1,
            llm_summarize_threshold=0.2,
            vault_evict_threshold=0.3,
            hot_step_count=1,
            hot_observation_count=1,
            warm_step_count=0,
        ),
        llm_compressor=LLMStepCompressor(FakeModelRouter()),
        vault_evictor=VaultEvictor(VaultWriter(tmp_path)),
    )

    compressed = await manager.compress(context)

    assert manager.last_snapshot is not None
    assert "llm_summarize" in manager.last_snapshot.actions
    assert "vault_evict" in manager.last_snapshot.actions
    assert any((tmp_path / "agent-notes/compression").rglob("*.md"))
    assert "recall_from_vault" in compressed.observations[0].data["data"]


def _context_with_steps(*, step_count: int, payload: str) -> AgentContext:
    trigger = Trigger(source="test", title="API error rate high", service="api")
    context = AgentContext(trigger=trigger)
    for step_number in range(1, step_count + 1):
        observation = ToolResult.ok(
            {
                "logs": [
                    {
                        "timestamp": f"2026-01-01T00:00:{step_number:02d}Z",
                        "message": payload,
                    },
                    {
                        "timestamp": f"2026-01-01T00:01:{step_number:02d}Z",
                        "message": payload,
                    },
                ],
            },
        )
        step = AgentStep(
            step_number=step_number,
            started_at=datetime(2026, 1, 1, tzinfo=UTC),
            completed_at=datetime(2026, 1, 1, tzinfo=UTC),
            decision=Decision(type="tool_call", tool="get_logs", args={"service": "api"}),
            observation=observation,
        )
        context.add_step(step)
    return context
