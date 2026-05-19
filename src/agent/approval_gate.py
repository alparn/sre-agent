"""Human-in-the-loop approval gate for non-auto-approved actions."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from src.config.schema import ApprovalConfig, Settings
from src.tools.registry import ToolRegistry
from src.tools.types import AUTO_APPROVED_TIERS, ActionTier

ApprovalStatus = Literal["pending", "approved", "denied", "auto_approved", "timed_out"]


class ApprovalRequest(BaseModel):
    """A pending or completed action approval request."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex, min_length=1)
    action: str = Field(min_length=1)
    tier: ActionTier
    channel: str = Field(min_length=1)
    tool: str | None = Field(default=None, min_length=1)
    args: dict[str, Any] = Field(default_factory=dict)
    requested_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    decided_at: datetime | None = None
    status: ApprovalStatus = "pending"
    reason: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=0)

    @property
    def approved(self) -> bool:
        """Return whether this request allows execution to continue."""

        return self.status in {"approved", "auto_approved"}


class ApprovalStore:
    """Async in-memory approval store used by callbacks and tests."""

    def __init__(self) -> None:
        self._requests: dict[str, ApprovalRequest] = {}
        self._condition = asyncio.Condition()

    async def create(self, request: ApprovalRequest) -> ApprovalRequest:
        """Store a new approval request."""

        async with self._condition:
            self._requests[request.id] = request
            self._condition.notify_all()
            return request

    async def decide(
        self,
        request_id: str,
        approved: bool,
        *,
        reason: str | None = None,
    ) -> ApprovalRequest:
        """Approve or deny a request by ID."""

        async with self._condition:
            request = self._requests[request_id]
            request.status = "approved" if approved else "denied"
            request.reason = reason
            request.decided_at = datetime.now(UTC)
            self._condition.notify_all()
            return request

    async def mark_auto_approved(self, request_id: str) -> ApprovalRequest:
        """Mark a reversible request as auto-approved after timeout."""

        async with self._condition:
            request = self._requests[request_id]
            request.status = "auto_approved"
            request.reason = "Timed out; reversible actions auto-approve by policy."
            request.decided_at = datetime.now(UTC)
            self._condition.notify_all()
            return request

    async def mark_timed_out(self, request_id: str) -> ApprovalRequest:
        """Mark a non-auto-approvable request as timed out."""

        async with self._condition:
            request = self._requests[request_id]
            request.status = "timed_out"
            request.reason = "Approval timed out."
            request.decided_at = datetime.now(UTC)
            self._condition.notify_all()
            return request

    async def get(self, request_id: str) -> ApprovalRequest | None:
        """Return a request by ID if it exists."""

        async with self._condition:
            return self._requests.get(request_id)

    async def wait_for_decision(
        self,
        request_id: str,
        *,
        timeout_seconds: int | None,
    ) -> ApprovalRequest | None:
        """Wait until a request leaves pending state or the timeout elapses."""

        def has_decision() -> bool:
            request = self._requests[request_id]
            return request.status != "pending"

        async with self._condition:
            if timeout_seconds is None:
                await self._condition.wait_for(has_decision)
            else:
                try:
                    await asyncio.wait_for(
                        self._condition.wait_for(has_decision),
                        timeout=timeout_seconds,
                    )
                except TimeoutError:
                    return None
            return self._requests[request_id]


class SlackApprovalNotifier:
    """Sends approval prompts through the registered Slack notify tool."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        *,
        tool_name: str = "slack_request_approval",
    ) -> None:
        self.tool_registry = tool_registry
        self.tool_name = tool_name

    async def notify(self, request: ApprovalRequest) -> None:
        """Send an approval request to Slack."""

        await self.tool_registry.execute(
            self.tool_name,
            {
                "channel": request.channel,
                "action": request.action,
                "request_id": request.id,
                "tier": request.tier,
                "tool": request.tool,
                "timeout_seconds": request.timeout_seconds,
                "details": request.args,
            },
            allowed_tiers=AUTO_APPROVED_TIERS,
        )


class ApprovalGate:
    """Enforces tiered approval policy before risky tool execution."""

    def __init__(
        self,
        config: ApprovalConfig,
        notifier: SlackApprovalNotifier,
        *,
        store: ApprovalStore | None = None,
    ) -> None:
        self.config = config
        self.notifier = notifier
        self.store = store or ApprovalStore()

    @classmethod
    def from_settings(
        cls,
        settings: Settings,
        tool_registry: ToolRegistry,
        *,
        store: ApprovalStore | None = None,
    ) -> ApprovalGate:
        """Build the gate from app settings and the tool registry."""

        return cls(
            settings.approval,
            SlackApprovalNotifier(tool_registry),
            store=store,
        )

    async def request(
        self,
        action: str,
        *,
        tier: ActionTier = "destructive",
        tool: str | None = None,
        args: Mapping[str, Any] | None = None,
    ) -> bool:
        """Request approval for an action and apply tier-specific timeout policy."""

        if tier in AUTO_APPROVED_TIERS:
            return True

        timeout_seconds = self._timeout_for_tier(tier)
        request = await self.store.create(
            ApprovalRequest(
                action=action,
                tier=tier,
                channel=self.config.channel,
                tool=tool,
                args=dict(args or {}),
                timeout_seconds=timeout_seconds,
            ),
        )
        await self.notifier.notify(request)

        wait_timeout = None if tier == "destructive" and timeout_seconds == 0 else timeout_seconds
        decision = await self.store.wait_for_decision(
            request.id,
            timeout_seconds=wait_timeout,
        )
        if decision is not None:
            return decision.approved

        if tier == "reversible":
            decision = await self.store.mark_auto_approved(request.id)
            return decision.approved

        await self.store.mark_timed_out(request.id)
        return False

    def _timeout_for_tier(self, tier: ActionTier) -> int:
        if tier == "reversible":
            return self.config.reversible_timeout_seconds
        if tier == "destructive":
            return self.config.destructive_timeout_seconds
        return 0
