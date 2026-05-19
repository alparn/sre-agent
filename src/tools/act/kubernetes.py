"""Kubernetes action tools backed by kubectl."""

from __future__ import annotations

from typing import Any

from pydantic import Field, ValidationError

from src.tools.act.common import (
    ActToolParams,
    AsyncSubprocessRunner,
    CommandRunner,
    command_tool_result,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class KubernetesToolParams(ActToolParams):
    """Shared Kubernetes command parameters."""

    namespace: str = Field(min_length=1, description="Kubernetes namespace.")
    context: str | None = Field(
        default=None,
        min_length=1,
        description="Optional kubeconfig context.",
    )
    timeout_seconds: int = Field(default=60, gt=0, le=1800)


class RestartPodParams(KubernetesToolParams):
    """Arguments accepted by the restart_pod tool."""

    pod: str = Field(min_length=1, description="Pod name to restart by deletion.")
    grace_period_seconds: int | None = Field(default=None, ge=0, le=3600)


class ScaleDeploymentParams(KubernetesToolParams):
    """Arguments accepted by the scale_deployment tool."""

    deployment: str = Field(min_length=1, description="Deployment name to scale.")
    replicas: int = Field(ge=0, le=1000, description="Desired replica count.")


class RollbackDeploymentParams(KubernetesToolParams):
    """Arguments accepted by the rollback_deployment tool."""

    deployment: str = Field(min_length=1, description="Deployment name to roll back.")
    revision: int | None = Field(default=None, ge=1, description="Optional target revision.")


def kubectl_base_command(namespace: str, context: str | None) -> list[str]:
    """Build the shared kubectl command prefix."""

    command = ["kubectl"]
    if context is not None:
        command.extend(["--context", context])
    command.extend(["--namespace", namespace])
    return command


class RestartPodTool(Tool):
    """Restart a pod by asking Kubernetes to recreate it."""

    name = "restart_pod"
    description = "Restart a Kubernetes pod by deleting it so its controller recreates it."
    parameters = RestartPodParams.model_json_schema()
    tier = "reversible"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or AsyncSubprocessRunner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and execute kubectl delete pod."""

        try:
            params = RestartPodParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        command = kubectl_base_command(params.namespace, params.context)
        command.extend(["delete", "pod", params.pod, "--wait=false"])
        if params.grace_period_seconds is not None:
            command.append(f"--grace-period={params.grace_period_seconds}")

        try:
            result = await self.runner.run(command, timeout_seconds=params.timeout_seconds)
        except Exception as error:
            return execution_error_result(self.name, error)
        return command_tool_result(result)


class ScaleDeploymentTool(Tool):
    """Scale a Kubernetes deployment to a target replica count."""

    name = "scale_deployment"
    description = "Scale a Kubernetes deployment to a requested replica count."
    parameters = ScaleDeploymentParams.model_json_schema()
    tier = "reversible"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or AsyncSubprocessRunner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and execute kubectl scale."""

        try:
            params = ScaleDeploymentParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        command = kubectl_base_command(params.namespace, params.context)
        command.extend(
            [
                "scale",
                f"deployment/{params.deployment}",
                f"--replicas={params.replicas}",
            ],
        )

        try:
            result = await self.runner.run(command, timeout_seconds=params.timeout_seconds)
        except Exception as error:
            return execution_error_result(self.name, error)
        return command_tool_result(result)


class RollbackDeploymentTool(Tool):
    """Roll back a Kubernetes deployment to a previous ReplicaSet revision."""

    name = "rollback_deployment"
    description = "Roll back a Kubernetes deployment with kubectl rollout undo."
    parameters = RollbackDeploymentParams.model_json_schema()
    tier = "destructive"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or AsyncSubprocessRunner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and execute kubectl rollout undo."""

        try:
            params = RollbackDeploymentParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        command = kubectl_base_command(params.namespace, params.context)
        command.extend(["rollout", "undo", f"deployment/{params.deployment}"])
        if params.revision is not None:
            command.append(f"--to-revision={params.revision}")

        try:
            result = await self.runner.run(command, timeout_seconds=params.timeout_seconds)
        except Exception as error:
            return execution_error_result(self.name, error)
        return command_tool_result(result)
