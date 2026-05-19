"""Act tool registration helpers."""

from __future__ import annotations

from pathlib import Path

from src.integrations.types import ComposioActionExecutor
from src.tools.act.database import DbKillQueryTool, DbShowLocksTool
from src.tools.act.kubernetes import RestartPodTool, RollbackDeploymentTool, ScaleDeploymentTool
from src.tools.act.runbook_executor import RunRunbookTool
from src.tools.act.sandbox import RunCodeSandboxTool
from src.tools.types import Tool
from src.vault.reader import VaultReader


def create_act_tools(
    vault_path: str | Path,
    *,
    composio_client: ComposioActionExecutor | None = None,
) -> list[Tool]:
    """Create operational action tools for Kubernetes, database, sandbox, and runbooks."""

    reader = VaultReader(vault_path)
    tools: list[Tool] = [
        RestartPodTool(),
        ScaleDeploymentTool(),
        RollbackDeploymentTool(),
        DbShowLocksTool(),
        DbKillQueryTool(),
        RunRunbookTool(reader),
    ]
    if composio_client is not None:
        tools.append(RunCodeSandboxTool(composio_client))
    return tools


__all__ = [
    "DbKillQueryTool",
    "DbShowLocksTool",
    "RollbackDeploymentTool",
    "RestartPodTool",
    "RunCodeSandboxTool",
    "RunRunbookTool",
    "ScaleDeploymentTool",
    "create_act_tools",
]
