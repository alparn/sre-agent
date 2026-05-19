"""Main SRE agent loop."""

from __future__ import annotations

import asyncio
import inspect
import json
from collections.abc import Awaitable, Callable, Mapping
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Protocol, cast

from src.agent.context import AgentContext
from src.agent.types import AgentStep, Decision, IncidentReport, Trigger
from src.config.schema import Settings
from src.llm.client import LLMResponse
from src.llm.router import ModelRouter
from src.tools.registry import ToolRegistry, ToolRegistryError, ToolTierDeniedError
from src.tools.types import ALL_ACTION_TIERS, ActionTier, ToolResult

NotificationArgsBuilder = Callable[[Trigger, Exception], Mapping[str, Any]]


class TokenBudgetManager(Protocol):
    """Future compression boundary used by Phase 4."""

    async def compress(self, context: AgentContext) -> AgentContext:
        """Return a context that fits the current token budget."""


class ApprovalGate(Protocol):
    """Future approval boundary used by Phase 4."""

    async def request(
        self,
        action: str,
        *,
        tier: ActionTier = "destructive",
        tool: str | None = None,
        args: Mapping[str, Any] | None = None,
    ) -> bool:
        """Return whether the requested action was approved."""


class IncidentWriter(Protocol):
    """Future vault writer boundary used by Phase 2."""

    async def write_incident_note(self, context: AgentContext) -> None:
        """Persist the completed incident context."""


class AgentStepLogger(Protocol):
    """Append-only logger for every agent step."""

    async def log_step(self, context: AgentContext, step: AgentStep) -> None:
        """Persist a step."""


class FileAgentStepLogger:
    """Minimal daily markdown logger until the full vault writer exists."""

    def __init__(self, vault_path: str | Path) -> None:
        self.notes_dir = Path(vault_path) / "agent-notes" / "daily"

    async def log_step(self, context: AgentContext, step: AgentStep) -> None:
        """Append a step entry to the current daily agent note."""

        await asyncio.to_thread(self._append_step, context, step)

    def _append_step(self, context: AgentContext, step: AgentStep) -> None:
        self.notes_dir.mkdir(parents=True, exist_ok=True)
        note_path = self.notes_dir / f"{datetime.now(UTC).date().isoformat()}.md"
        if not note_path.exists():
            note_path.write_text(f"# Agent Notes - {note_path.stem}\n", encoding="utf-8")
        with note_path.open("a", encoding="utf-8") as note_file:
            note_file.write(context.to_markdown_log_entry(step))


class SREAgent:
    """Explicit OBSERVE -> REASON -> ACT -> LEARN loop for SRE incidents."""

    def __init__(
        self,
        *,
        model_router: ModelRouter,
        tool_registry: ToolRegistry,
        max_steps: int = 50,
        step_timeout_seconds: float = 60.0,
        token_budget: TokenBudgetManager | None = None,
        approval_gate: ApprovalGate | None = None,
        incident_writer: IncidentWriter | None = None,
        step_logger: AgentStepLogger | None = None,
        notification_tool_name: str | None = None,
        notification_args_builder: NotificationArgsBuilder | None = None,
    ) -> None:
        if max_steps <= 0:
            msg = "max_steps must be greater than 0"
            raise ValueError(msg)
        if step_timeout_seconds <= 0:
            msg = "step_timeout_seconds must be greater than 0"
            raise ValueError(msg)

        self.model_router = model_router
        self.tool_registry = tool_registry
        self.max_steps = max_steps
        self.step_timeout_seconds = step_timeout_seconds
        self.token_budget = token_budget
        self.approval_gate = approval_gate
        self.incident_writer = incident_writer
        self.step_logger = step_logger
        self.notification_tool_name = notification_tool_name
        self.notification_args_builder = notification_args_builder

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        *,
        model_router: ModelRouter,
        tool_registry: ToolRegistry,
        token_budget: TokenBudgetManager | None = None,
        approval_gate: ApprovalGate | None = None,
        incident_writer: IncidentWriter | None = None,
        step_logger: AgentStepLogger | None = None,
        notification_tool_name: str | None = None,
        notification_args_builder: NotificationArgsBuilder | None = None,
    ) -> SREAgent:
        """Build an agent using validated application settings."""

        return cls(
            model_router=model_router,
            tool_registry=tool_registry,
            max_steps=settings.agent.max_steps,
            step_timeout_seconds=float(settings.agent.step_timeout_seconds),
            token_budget=token_budget,
            approval_gate=approval_gate,
            incident_writer=incident_writer,
            step_logger=step_logger or FileAgentStepLogger(settings.vault.path),
            notification_tool_name=notification_tool_name,
            notification_args_builder=notification_args_builder,
        )

    async def run(self, trigger: Trigger) -> IncidentReport:
        """Investigate an incident trigger and return a final report."""

        context = await AgentContext.build(trigger)

        for step_number in range(1, self.max_steps + 1):
            context = await self._compress_context(context)
            started_at = datetime.now(UTC)

            try:
                response = await self.model_router.complete(
                    "reasoning",
                    context.to_messages(),
                    severity=trigger.severity,
                    tools=self.tool_registry.anthropic_definitions(),
                )
            except Exception as error:
                await self._handle_llm_failure(context, error, step_number, started_at)
                return context.to_report()

            decision = self._decision_from_response(response)
            observation = await self._act_on_decision(decision)
            step = AgentStep(
                step_number=step_number,
                started_at=started_at,
                completed_at=datetime.now(UTC),
                decision=decision,
                observation=observation,
            )
            context.add_step(step)
            await self._log_step(context, step)

            if decision.type == "done":
                context.apply_done(decision)
                await self._write_incident(context)
                return context.to_report()

        context.exceed_max_steps()
        await self._write_incident(context)
        return context.to_report()

    async def _compress_context(self, context: AgentContext) -> AgentContext:
        if self.token_budget is None:
            return context
        return await self.token_budget.compress(context)

    async def _act_on_decision(self, decision: Decision) -> ToolResult | None:
        if decision.type == "tool_call":
            return await self._execute_tool_call(decision)
        if decision.type == "needs_approval":
            return await self._request_approval(decision)
        return None

    async def _execute_tool_call(self, decision: Decision) -> ToolResult:
        tool_name = cast(str, decision.tool)
        try:
            return await asyncio.wait_for(
                self.tool_registry.execute(tool_name, decision.args),
                timeout=self.step_timeout_seconds,
            )
        except ToolTierDeniedError as error:
            return await self._execute_after_approval(decision, error)
        except TimeoutError:
            return ToolResult.fail(f"Tool '{tool_name}' timed out")
        except ToolRegistryError as error:
            return ToolResult.fail(str(error))
        except Exception as error:
            return ToolResult.fail(f"Tool '{tool_name}' failed: {error}")

    async def _execute_after_approval(
        self,
        decision: Decision,
        denial_error: ToolTierDeniedError,
    ) -> ToolResult:
        if self.approval_gate is None:
            return ToolResult.fail(str(denial_error))

        tool_name = cast(str, decision.tool)
        tool = self.tool_registry.get(tool_name)
        action = decision.action or f"Execute tool '{decision.tool}'"
        approved = await self.approval_gate.request(
            action,
            tier=tool.tier,
            tool=tool_name,
            args=decision.args,
        )
        if not approved:
            return ToolResult.fail("Approval denied", data={"action": action})

        return await asyncio.wait_for(
            self.tool_registry.execute(
                tool_name,
                decision.args,
                allowed_tiers=ALL_ACTION_TIERS,
            ),
            timeout=self.step_timeout_seconds,
        )

    async def _request_approval(self, decision: Decision) -> ToolResult:
        if self.approval_gate is None:
            return ToolResult.fail("Approval requested but no approval gate is configured")

        approved = await self.approval_gate.request(
            cast(str, decision.action),
            tier="destructive",
            args=decision.args,
        )
        if approved:
            return ToolResult.ok({"approval": "approved", "action": decision.action})
        return ToolResult.fail("Approval denied", data={"action": decision.action})

    async def _handle_llm_failure(
        self,
        context: AgentContext,
        error: Exception,
        step_number: int,
        started_at: datetime,
    ) -> None:
        context.fail(f"LLM completion failed: {error}")
        observation = ToolResult.fail("LLM unavailable", data={"error": str(error)})
        step = AgentStep(
            step_number=step_number,
            started_at=started_at,
            completed_at=datetime.now(UTC),
            observation=observation,
            error=str(error),
        )
        context.add_step(step)
        await self._log_step(context, step)
        await self._notify_on_llm_failure(context.trigger, error)
        await self._write_incident(context)

    async def _notify_on_llm_failure(self, trigger: Trigger, error: Exception) -> None:
        if self.notification_tool_name is None or self.notification_args_builder is None:
            return

        args = self.notification_args_builder(trigger, error)
        try:
            await asyncio.wait_for(
                self.tool_registry.execute(self.notification_tool_name, args),
                timeout=self.step_timeout_seconds,
            )
        except Exception:
            return

    async def _log_step(self, context: AgentContext, step: AgentStep) -> None:
        if self.step_logger is None:
            return
        await self._maybe_await(self.step_logger.log_step(context, step))

    async def _write_incident(self, context: AgentContext) -> None:
        if self.incident_writer is None:
            return
        await self._maybe_await(self.incident_writer.write_incident_note(context))

    @staticmethod
    async def _maybe_await(value: Awaitable[Any] | Any) -> Any:
        if inspect.isawaitable(value):
            return await value
        return value

    @classmethod
    def _decision_from_response(cls, response: LLMResponse) -> Decision:
        if response.tool_calls:
            return cls._decision_from_tool_call(response.tool_calls[0])

        content = (response.content or "").strip()
        if not content:
            return Decision(type="done", summary="LLM returned no content.")

        parsed = cls._parse_json_object(content)
        if parsed is None:
            return Decision(type="done", summary=content)
        return Decision.model_validate(parsed)

    @classmethod
    def _decision_from_tool_call(cls, tool_call: Mapping[str, Any]) -> Decision:
        function = tool_call.get("function")
        function_data = function if isinstance(function, Mapping) else {}
        name = tool_call.get("name") or function_data.get("name")
        args = (
            tool_call.get("args")
            or tool_call.get("arguments")
            or function_data.get("arguments")
            or {}
        )
        return Decision(type="tool_call", tool=str(name), args=cls._coerce_args(args))

    @staticmethod
    def _coerce_args(args: Any) -> dict[str, Any]:
        if isinstance(args, Mapping):
            return dict(args)
        if isinstance(args, str) and args.strip():
            parsed = json.loads(args)
            if isinstance(parsed, Mapping):
                return dict(parsed)
        return {}

    @staticmethod
    def _parse_json_object(content: str) -> dict[str, Any] | None:
        cleaned = content.removeprefix("```json").removeprefix("```").removesuffix("```").strip()
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start == -1 or end == -1 or end <= start:
            return None

        try:
            parsed = json.loads(cleaned[start : end + 1])
        except json.JSONDecodeError:
            return None
        if isinstance(parsed, dict):
            return parsed
        return None
