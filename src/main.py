"""FastAPI entrypoint for the SRE agent service."""

from __future__ import annotations

import inspect
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, status
from pydantic import BaseModel, ConfigDict, Field

from src.adapters.factory import create_observability_backend
from src.adapters.interface import ObservabilityBackend
from src.agent.approval_gate import ApprovalGate
from src.agent.core import SREAgent
from src.agent.types import IncidentReport, Trigger
from src.compression import create_token_budget_manager
from src.config.schema import Settings, load_config
from src.discovery.scheduler import DiscoveryScheduler, create_discovery_scheduler
from src.integrations.composio import ComposioClient, create_composio_client
from src.integrations.composio_tools import create_composio_tools
from src.llm.router import ModelRouter
from src.tools.act import create_act_tools
from src.tools.diagnose import create_diagnose_tools
from src.tools.memory import create_memory_tools
from src.tools.observe import create_observe_tools
from src.tools.registry import ToolRegistry


class HealthResponse(BaseModel):
    """Public health response for probes and operators."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    agent: str
    tools_registered: int = Field(ge=0)


class AlertmanagerAlert(BaseModel):
    """Single alert from an Alertmanager webhook payload."""

    model_config = ConfigDict(extra="allow")

    status: str | None = None
    labels: dict[str, str] = Field(default_factory=dict)
    annotations: dict[str, str] = Field(default_factory=dict)
    startsAt: str | None = None
    endsAt: str | None = None
    generatorURL: str | None = None


class AlertmanagerWebhook(BaseModel):
    """Alertmanager webhook payload shape used by the demo and production alerts."""

    model_config = ConfigDict(extra="allow")

    receiver: str | None = None
    status: str | None = None
    groupLabels: dict[str, str] = Field(default_factory=dict)
    commonLabels: dict[str, str] = Field(default_factory=dict)
    commonAnnotations: dict[str, str] = Field(default_factory=dict)
    externalURL: str | None = None
    alerts: list[AlertmanagerAlert] = Field(default_factory=list)


class AppState(BaseModel):
    """Typed container for runtime dependencies stored on FastAPI state."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    settings: Settings
    observability_backend: ObservabilityBackend
    tool_registry: ToolRegistry
    model_router: ModelRouter
    agent: SREAgent
    composio_client: ComposioClient | None = None
    discovery_scheduler: DiscoveryScheduler | None = None


def build_app_state(config_path: str | Path | None = None) -> AppState:
    """Load configuration and assemble the Phase 1 runtime graph."""

    settings = load_config(config_path) if config_path is not None else load_config()
    observability_backend = create_observability_backend(settings)
    tool_registry = ToolRegistry()
    tool_registry.register_many(create_observe_tools(observability_backend))
    tool_registry.register_many(create_diagnose_tools(observability_backend))
    tool_registry.register_many(
        create_memory_tools(
            settings.vault.path,
            git_auto_commit=settings.vault.git_auto_commit,
            embedding_model=settings.vault.embedding_model,
        ),
    )
    composio_client = (
        create_composio_client(settings.composio)
        if settings.composio.tools
        else None
    )
    if composio_client is not None:
        tool_registry.register_many(create_composio_tools(composio_client, settings.composio.tools))
    tool_registry.register_many(
        create_act_tools(settings.vault.path, composio_client=composio_client),
    )
    model_router = ModelRouter.from_settings(settings)
    token_budget = create_token_budget_manager(
        model_router,
        settings.vault.path,
        git_auto_commit=settings.vault.git_auto_commit,
    )
    agent = SREAgent.from_settings(
        settings,
        model_router=model_router,
        tool_registry=tool_registry,
        token_budget=token_budget,
        approval_gate=ApprovalGate.from_settings(settings, tool_registry),
        notification_tool_name="slack_send_message",
        notification_args_builder=create_llm_failure_notification_builder(settings.approval.channel),
    )
    discovery_scheduler = (
        create_discovery_scheduler(settings, observability_backend)
        if settings.discovery.enabled
        else None
    )
    return AppState(
        settings=settings,
        observability_backend=observability_backend,
        tool_registry=tool_registry,
        model_router=model_router,
        agent=agent,
        composio_client=composio_client,
        discovery_scheduler=discovery_scheduler,
    )


def create_llm_failure_notification_builder(
    channel: str,
) -> Callable[[Trigger, Exception], dict[str, Any]]:
    """Create the Slack message builder used when LLM completion is unavailable."""

    def build_llm_failure_notification_args(trigger: Trigger, error: Exception) -> dict[str, Any]:
        return {
            "channel": channel,
            "text": (
                f"SRE agent LLM failure for `{trigger.title}` "
                f"({trigger.severity}): {error}"
            ),
            "metadata": {"incident_id": trigger.id, "source": trigger.source},
        }

    return build_llm_failure_notification_args


def get_app_state(request: Request) -> AppState:
    """Return initialized app dependencies or fail with a service error."""

    app_state = getattr(request.app.state, "runtime", None)
    if not isinstance(app_state, AppState):
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="SRE agent runtime is not initialized",
        )
    return app_state


RuntimeState = Annotated[AppState, Depends(get_app_state)]


def create_app(config_path: str | Path | None = None) -> FastAPI:
    """Create the FastAPI app and initialize runtime dependencies on startup."""

    @asynccontextmanager
    async def lifespan(fastapi_app: FastAPI) -> AsyncIterator[None]:
        effective_config_path = config_path or os.getenv("SRE_AGENT_CONFIG_PATH")
        fastapi_app.state.runtime = build_app_state(effective_config_path)
        if fastapi_app.state.runtime.discovery_scheduler is not None:
            fastapi_app.state.runtime.discovery_scheduler.start()
        try:
            yield
        finally:
            await close_app_state(fastapi_app.state.runtime)

    app = FastAPI(
        title="SRE Agent",
        description="Webhook receiver and health API for the self-hosted SRE agent.",
        version="0.1.0",
        lifespan=lifespan,
    )

    @app.get("/health", response_model=HealthResponse)
    async def health(runtime: RuntimeState) -> HealthResponse:
        """Return basic service health and runtime registration state."""

        return HealthResponse(
            status="ok",
            agent=runtime.settings.agent.name,
            tools_registered=len(runtime.tool_registry.list()),
        )

    @app.post("/webhook", response_model=IncidentReport)
    async def webhook(trigger: Trigger, runtime: RuntimeState) -> IncidentReport:
        """Receive an incident trigger and run the agent investigation loop."""

        return await runtime.agent.run(trigger)

    @app.post("/webhook/alertmanager", response_model=list[IncidentReport])
    async def alertmanager_webhook(
        payload: AlertmanagerWebhook,
        runtime: RuntimeState,
    ) -> list[IncidentReport]:
        """Receive Alertmanager webhooks and run one agent investigation per firing alert."""

        triggers = alertmanager_payload_to_triggers(
            payload,
            runtime.settings.agent.default_severity,
        )
        if not triggers:
            return []
        reports: list[IncidentReport] = []
        for trigger in triggers:
            reports.append(await runtime.agent.run(trigger))
        return reports

    return app


app = create_app()


def alertmanager_payload_to_triggers(
    payload: AlertmanagerWebhook,
    default_severity: str,
) -> list[Trigger]:
    """Convert Alertmanager alerts into internal agent triggers."""

    triggers: list[Trigger] = []
    for index, alert in enumerate(payload.alerts):
        if alert.status == "resolved":
            continue

        labels = {**payload.commonLabels, **alert.labels}
        annotations = {**payload.commonAnnotations, **alert.annotations}
        alert_name = labels.get("alertname") or payload.groupLabels.get("alertname") or "Alert"
        service = labels.get("service") or labels.get("app") or labels.get("job")
        severity = _normalize_alert_severity(labels.get("severity"), default_severity)
        starts_at = _parse_optional_datetime(alert.startsAt)
        trigger_id = (
            labels.get("fingerprint")
            or f"alertmanager-{alert_name.lower().replace(' ', '-')}-{index}"
        )
        summary = annotations.get("summary") or annotations.get("description")

        triggers.append(
            Trigger(
                id=trigger_id,
                source="alertmanager",
                title=summary or alert_name,
                severity=severity,
                service=service,
                description=annotations.get("description") or summary,
                starts_at=starts_at or datetime.now(UTC),
                labels=labels,
                annotations=annotations,
                raw=payload.model_dump(mode="json"),
            ),
        )
    return triggers


def _normalize_alert_severity(value: str | None, default_severity: str) -> str:
    normalized = (value or default_severity).upper()
    if normalized in {"CRITICAL", "SEV1"}:
        return "P1"
    if normalized in {"WARNING", "WARN", "SEV2"}:
        return "P2"
    if normalized in {"INFO", "INFORMATIONAL"}:
        return "P4"
    if normalized in {"P0", "P1", "P2", "P3", "P4"}:
        return normalized
    return default_severity


def _parse_optional_datetime(value: str | None) -> datetime | None:
    if not value:
        return None

    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


async def close_app_state(app_state: AppState) -> None:
    """Release runtime resources owned by the app state."""

    if app_state.discovery_scheduler is not None:
        app_state.discovery_scheduler.shutdown(wait=False)

    close = getattr(app_state.observability_backend, "aclose", None)
    if close is None:
        return
    result: Any = close()
    if inspect.isawaitable(result):
        await result


__all__: list[str] = [
    "AppState",
    "HealthResponse",
    "app",
    "build_app_state",
    "close_app_state",
    "create_app",
]
