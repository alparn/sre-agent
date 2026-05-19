from __future__ import annotations

import pytest
from conftest import (
    FailingModelRouter,
    FakeModelRouter,
    RecordingApprovalGate,
    RecordingDestructiveTool,
    RecordingIncidentWriter,
    RecordingStepLogger,
    RecordingTool,
)

from src.agent.core import SREAgent
from src.agent.types import Trigger
from src.llm.client import LLMResponse
from src.tools.registry import ToolRegistry


@pytest.mark.asyncio
async def test_agent_executes_tool_call_then_writes_done_report(sample_trigger: Trigger) -> None:
    router = FakeModelRouter(
        responses=[
            LLMResponse(
                model="sre-standard",
                tool_calls=[
                    {
                        "function": {
                            "name": "get_logs",
                            "arguments": '{"service":"api"}',
                        },
                    },
                ],
            ),
            LLMResponse(
                model="sre-standard",
                content=(
                    '{"type":"done","summary":"API recovered after database timeout cleared.",'
                    '"report":{"root_cause":"Database timeout","resolution":"No action needed"}}'
                ),
            ),
        ],
    )
    tool = RecordingTool()
    registry = ToolRegistry()
    registry.register(tool)
    writer = RecordingIncidentWriter()
    step_logger = RecordingStepLogger()
    agent = SREAgent(
        model_router=router,
        tool_registry=registry,
        incident_writer=writer,
        step_logger=step_logger,
    )

    report = await agent.run(sample_trigger)

    assert report.status == "resolved"
    assert report.summary == "API recovered after database timeout cleared."
    assert report.root_cause == "Database timeout"
    assert report.resolution == "No action needed"
    assert tool.calls == [{"service": "api"}]
    assert len(report.steps) == 2
    assert len(step_logger.steps) == 2
    assert writer.contexts[0].trigger.id == sample_trigger.id
    assert router.calls[0]["severity"] == "P1"
    assert router.calls[0]["tools"][0]["name"] == "get_logs"


@pytest.mark.asyncio
async def test_agent_requests_approval_before_destructive_tool(sample_trigger: Trigger) -> None:
    router = FakeModelRouter(
        responses=[
            LLMResponse(
                model="sre-standard",
                content=(
                    '{"type":"tool_call","tool":"rollback_deployment",'
                    '"args":{"deployment":"api"},"action":"Rollback api deployment"}'
                ),
            ),
            LLMResponse(
                model="sre-standard",
                content='{"type":"done","summary":"Rolled back api."}',
            ),
        ],
    )
    tool = RecordingDestructiveTool()
    registry = ToolRegistry()
    registry.register(tool)
    approval_gate = RecordingApprovalGate(approved=True)
    agent = SREAgent(
        model_router=router,
        tool_registry=registry,
        approval_gate=approval_gate,
        step_logger=RecordingStepLogger(),
    )

    report = await agent.run(sample_trigger)

    assert report.status == "resolved"
    assert tool.calls == [{"deployment": "api"}]
    assert approval_gate.requests == [
        {
            "action": "Rollback api deployment",
            "tier": "destructive",
            "tool": "rollback_deployment",
            "args": {"deployment": "api"},
        },
    ]


@pytest.mark.asyncio
async def test_agent_degrades_gracefully_when_llm_fails(sample_trigger: Trigger) -> None:
    registry = ToolRegistry()
    notification_tool = RecordingTool()
    notification_tool.name = "notify_oncall"
    registry.register(notification_tool)
    writer = RecordingIncidentWriter()
    step_logger = RecordingStepLogger()
    agent = SREAgent(
        model_router=FailingModelRouter(RuntimeError("proxy unavailable")),
        tool_registry=registry,
        incident_writer=writer,
        step_logger=step_logger,
        notification_tool_name="notify_oncall",
        notification_args_builder=lambda trigger, error: {
            "service": trigger.service,
            "message": str(error),
        },
    )

    report = await agent.run(sample_trigger)

    assert report.status == "failed"
    assert report.error == "proxy unavailable"
    assert len(report.steps) == 1
    assert report.steps[0].observation is not None
    assert report.steps[0].observation.error == "LLM unavailable"
    assert notification_tool.calls == [{"service": "api", "message": "proxy unavailable"}]
    assert len(writer.contexts) == 1
    assert len(step_logger.steps) == 1
