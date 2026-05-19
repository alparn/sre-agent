"""Map enabled Composio apps to the agent Tool interface."""

from __future__ import annotations

from collections.abc import Iterable

from src.config.schema import ComposioTool
from src.integrations.types import ComposioActionExecutor
from src.tools.notify import (
    GitHubCreateIssueTool,
    LinearCreateTicketTool,
    PagerDutyCreateIncidentTool,
    PagerDutyResolveTool,
    SlackRequestApprovalTool,
    SlackSendMessageTool,
)
from src.tools.types import Tool


def create_composio_tools(
    client: ComposioActionExecutor,
    enabled_tools: Iterable[ComposioTool],
) -> list[Tool]:
    """Create Composio-backed tools for enabled app families."""

    enabled = set(enabled_tools)
    tools: list[Tool] = []

    if "SLACK" in enabled:
        tools.extend([SlackSendMessageTool(client), SlackRequestApprovalTool(client)])
    if "PAGERDUTY" in enabled:
        tools.extend([PagerDutyCreateIncidentTool(client), PagerDutyResolveTool(client)])
    if "GITHUB" in enabled:
        tools.append(GitHubCreateIssueTool(client))
    if "LINEAR" in enabled:
        tools.append(LinearCreateTicketTool(client))

    return tools
