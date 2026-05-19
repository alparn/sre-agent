"""Tests for Composio notify tools and approval policy."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from typing import Any

import pytest

from src.agent.approval_gate import ApprovalGate, ApprovalStore, SlackApprovalNotifier
from src.config.schema import ApprovalConfig
from src.tools.notify import SlackRequestApprovalTool, SlackSendMessageTool
from src.tools.registry import ToolRegistry


class FakeComposioClient:
    """Captures Composio action executions for assertions."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def execute_action(
        self,
        action: str,
        params: Mapping[str, Any],
        *,
        entity_id: str | None = None,
        connected_account_id: str | None = None,
        text: str | None = None,
    ) -> dict[str, Any]:
        self.calls.append((action, dict(params)))
        return {"successful": True, "data": {"id": "msg-1"}}


@pytest.mark.asyncio
async def test_slack_send_message_delegates_to_composio() -> None:
    client = FakeComposioClient()
    tool = SlackSendMessageTool(client)

    result = await tool.execute(channel="#sre", text="hello")

    assert result.success is True
    assert client.calls == [
        (
            "SLACKBOT_CHAT_POST_MESSAGE",
            {"channel": "#sre", "text": "hello", "metadata": {}},
        ),
    ]


@pytest.mark.asyncio
async def test_approval_gate_auto_approves_reversible_after_timeout() -> None:
    client = FakeComposioClient()
    registry = ToolRegistry()
    registry.register(SlackRequestApprovalTool(client))
    gate = ApprovalGate(
        ApprovalConfig(
            channel="#approvals",
            reversible_timeout_seconds=0,
            destructive_timeout_seconds=0,
        ),
        SlackApprovalNotifier(registry),
        store=ApprovalStore(),
    )

    approved = await gate.request(
        "Restart pod api-123",
        tier="reversible",
        tool="restart_pod",
        args={"pod": "api-123"},
    )

    assert approved is True
    assert client.calls[0][0] == "SLACKBOT_CHAT_POST_MESSAGE"
    assert client.calls[0][1]["channel"] == "#approvals"
    assert "Restart pod api-123" in client.calls[0][1]["text"]


@pytest.mark.asyncio
async def test_approval_gate_uses_manual_destructive_decision() -> None:
    client = FakeComposioClient()
    registry = ToolRegistry()
    registry.register(SlackRequestApprovalTool(client))
    store = ApprovalStore()
    gate = ApprovalGate(
        ApprovalConfig(
            channel="#approvals",
            reversible_timeout_seconds=300,
            destructive_timeout_seconds=0,
        ),
        SlackApprovalNotifier(registry),
        store=store,
    )

    approval_task = asyncio.create_task(
        gate.request("Kill database query", tier="destructive", tool="db_kill_query"),
    )
    while not client.calls:
        await asyncio.sleep(0)

    request_id = client.calls[0][1]["metadata"]["approval_request_id"]
    await store.decide(request_id, approved=False, reason="Too risky")

    assert await approval_task is False
