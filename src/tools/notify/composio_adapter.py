"""Composio-backed notification and ticketing tools."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from src.integrations.types import ComposioActionExecutor
from src.tools.types import Tool, ToolResult


class NotifyParams(BaseModel):
    """Base model for notification tool arguments."""

    model_config = ConfigDict(extra="forbid")


class SlackSendMessageParams(NotifyParams):
    channel: str = Field(min_length=1, description="Slack channel ID or name.")
    text: str = Field(min_length=1, description="Message body to post.")
    thread_ts: str | None = Field(default=None, min_length=1)
    blocks: list[dict[str, Any]] | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class SlackRequestApprovalParams(NotifyParams):
    channel: str = Field(min_length=1, description="Slack channel ID or name.")
    action: str = Field(min_length=1, description="Human-readable action needing approval.")
    request_id: str = Field(min_length=1, description="Stable approval request ID.")
    tier: str = Field(min_length=1, description="Action tier requiring approval.")
    tool: str | None = Field(default=None, min_length=1)
    timeout_seconds: int | None = Field(default=None, ge=0)
    details: dict[str, Any] = Field(default_factory=dict)


class PagerDutyCreateIncidentParams(NotifyParams):
    title: str = Field(min_length=1)
    service_id: str | None = Field(default=None, min_length=1)
    urgency: str = Field(default="high", min_length=1)
    body: str | None = Field(default=None, min_length=1)
    details: dict[str, Any] = Field(default_factory=dict)


class PagerDutyResolveParams(NotifyParams):
    incident_id: str = Field(min_length=1)
    resolution: str = Field(default="Resolved by SRE agent.", min_length=1)


class GitHubCreateIssueParams(NotifyParams):
    owner: str = Field(min_length=1)
    repo: str = Field(min_length=1)
    title: str = Field(min_length=1)
    body: str | None = Field(default=None, min_length=1)
    labels: list[str] = Field(default_factory=list)
    assignees: list[str] = Field(default_factory=list)


class LinearCreateTicketParams(NotifyParams):
    team_id: str = Field(min_length=1)
    title: str = Field(min_length=1)
    description: str | None = Field(default=None, min_length=1)
    priority: int | None = Field(default=None, ge=0)
    labels: list[str] = Field(default_factory=list)


class ComposioNotifyTool(Tool):
    """Base class for safe tools that delegate to a Composio action."""

    tier = "safe"
    action: ClassVar[str]
    params_model: ClassVar[type[NotifyParams]]

    def __init__(self, client: ComposioActionExecutor) -> None:
        self.client = client

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments, call Composio, and normalize the response."""

        try:
            params = self.params_model.model_validate(kwargs)
        except ValidationError as error:
            return ToolResult.fail(
                f"Invalid arguments for {self.name}: {error}",
                data={"errors": error.errors()},
            )

        try:
            response = await self.client.execute_action(
                self.action,
                self.to_composio_params(params),
            )
        except Exception as error:
            return ToolResult.fail(f"{self.name} failed via Composio: {error}")

        if response.get("error"):
            return ToolResult.fail(str(response["error"]), data=response)
        if response.get("successful") is False or response.get("successfull") is False:
            return ToolResult.fail(f"{self.name} was not successful", data=response)
        return ToolResult.ok(response)

    def to_composio_params(self, params: NotifyParams) -> dict[str, Any]:
        """Convert public tool params into Composio action params."""

        return params.model_dump(exclude_none=True)


class SlackSendMessageTool(ComposioNotifyTool):
    """Post a message to Slack."""

    name = "slack_send_message"
    description = "Send a Slack message through Composio."
    parameters = SlackSendMessageParams.model_json_schema()
    action = "SLACKBOT_CHAT_POST_MESSAGE"
    params_model = SlackSendMessageParams


class SlackRequestApprovalTool(ComposioNotifyTool):
    """Send a Slack approval request message."""

    name = "slack_request_approval"
    description = "Request human approval for an SRE agent action in Slack."
    parameters = SlackRequestApprovalParams.model_json_schema()
    action = "SLACKBOT_CHAT_POST_MESSAGE"
    params_model = SlackRequestApprovalParams

    def to_composio_params(self, params: NotifyParams) -> dict[str, Any]:
        approval_params = SlackRequestApprovalParams.model_validate(params)
        timeout = (
            "no auto-approval"
            if approval_params.timeout_seconds in (None, 0)
            else f"{approval_params.timeout_seconds}s timeout"
        )
        details = self._format_details(approval_params.details)
        text = (
            f"*SRE Agent approval required*\n"
            f"Request: `{approval_params.request_id}`\n"
            f"Tier: `{approval_params.tier}` ({timeout})\n"
            f"Action: {approval_params.action}"
        )
        if approval_params.tool is not None:
            text += f"\nTool: `{approval_params.tool}`"
        if details:
            text += f"\nDetails:\n{details}"
        text += "\nReply through the configured approval callback with approve or deny."
        return {
            "channel": approval_params.channel,
            "text": text,
            "metadata": {
                "approval_request_id": approval_params.request_id,
                "tier": approval_params.tier,
                "tool": approval_params.tool,
            },
        }

    @staticmethod
    def _format_details(details: Mapping[str, Any]) -> str:
        return "\n".join(f"- {key}: `{value}`" for key, value in details.items())


class PagerDutyCreateIncidentTool(ComposioNotifyTool):
    """Create a PagerDuty incident."""

    name = "pagerduty_create_incident"
    description = "Create a PagerDuty incident through Composio."
    parameters = PagerDutyCreateIncidentParams.model_json_schema()
    action = "PAGERDUTY_CREATE_INCIDENT_RECORD"
    params_model = PagerDutyCreateIncidentParams


class PagerDutyResolveTool(ComposioNotifyTool):
    """Resolve a PagerDuty incident."""

    name = "pagerduty_resolve"
    description = "Resolve a PagerDuty incident through Composio."
    parameters = PagerDutyResolveParams.model_json_schema()
    action = "PAGERDUTY_UPDATE_INCIDENT_BY_ID"
    params_model = PagerDutyResolveParams

    def to_composio_params(self, params: NotifyParams) -> dict[str, Any]:
        resolve_params = PagerDutyResolveParams.model_validate(params)
        return {
            "id": resolve_params.incident_id,
            "status": "resolved",
            "resolution": resolve_params.resolution,
        }


class GitHubCreateIssueTool(ComposioNotifyTool):
    """Create a GitHub issue for incident follow-up."""

    name = "github_create_issue"
    description = "Create a GitHub issue through Composio."
    parameters = GitHubCreateIssueParams.model_json_schema()
    action = "GITHUB_CREATE_AN_ISSUE"
    params_model = GitHubCreateIssueParams


class LinearCreateTicketTool(ComposioNotifyTool):
    """Create a Linear issue for incident follow-up."""

    name = "linear_create_ticket"
    description = "Create a Linear issue through Composio."
    parameters = LinearCreateTicketParams.model_json_schema()
    action = "LINEAR_CREATE_LINEAR_ISSUE"
    params_model = LinearCreateTicketParams
