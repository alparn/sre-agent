"""Notify tool registration helpers."""

from src.integrations.types import ComposioActionExecutor
from src.tools.notify.composio_adapter import (
    GitHubCreateIssueTool,
    LinearCreateTicketTool,
    PagerDutyCreateIncidentTool,
    PagerDutyResolveTool,
    SlackRequestApprovalTool,
    SlackSendMessageTool,
)
from src.tools.types import Tool


def create_notify_tools(client: ComposioActionExecutor) -> list[Tool]:
    """Create all Composio-backed notification tools."""

    return [
        SlackSendMessageTool(client),
        SlackRequestApprovalTool(client),
        PagerDutyCreateIncidentTool(client),
        PagerDutyResolveTool(client),
        GitHubCreateIssueTool(client),
        LinearCreateTicketTool(client),
    ]


__all__ = [
    "GitHubCreateIssueTool",
    "LinearCreateTicketTool",
    "PagerDutyCreateIncidentTool",
    "PagerDutyResolveTool",
    "SlackRequestApprovalTool",
    "SlackSendMessageTool",
    "create_notify_tools",
]
