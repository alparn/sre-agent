from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

import pytest

from src.tools.act import create_act_tools
from src.tools.act.common import CommandResult
from src.tools.act.database import DbKillQueryTool, DbShowLocksTool
from src.tools.act.kubernetes import RestartPodTool, RollbackDeploymentTool, ScaleDeploymentTool
from src.tools.act.runbook_executor import RunRunbookTool
from src.tools.act.sandbox import RunCodeSandboxTool
from src.vault.reader import VaultReader


class FakeRunner:
    def __init__(self, result: CommandResult | None = None) -> None:
        self.calls: list[tuple[list[str], float | None]] = []
        self.result = result or CommandResult(
            command=[],
            exit_code=0,
            stdout="ok",
            stderr="",
        )

    async def run(
        self,
        command: Sequence[str],
        *,
        timeout_seconds: float | None = None,
    ) -> CommandResult:
        self.calls.append((list(command), timeout_seconds))
        return self.result.model_copy(update={"command": list(command)})


class FakeComposioClient:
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
        return {"successful": True, "data": {"stdout": "done"}}


@pytest.mark.asyncio
async def test_restart_pod_builds_kubectl_delete_command() -> None:
    runner = FakeRunner()
    tool = RestartPodTool(runner)

    result = await tool.execute(
        namespace="prod",
        pod="api-123",
        context="cluster-a",
        grace_period_seconds=0,
    )

    assert result.success is True
    assert runner.calls == [
        (
            [
                "kubectl",
                "--context",
                "cluster-a",
                "--namespace",
                "prod",
                "delete",
                "pod",
                "api-123",
                "--wait=false",
                "--grace-period=0",
            ],
            60,
        ),
    ]


@pytest.mark.asyncio
async def test_scale_and_rollback_use_expected_tiers_and_commands() -> None:
    runner = FakeRunner()
    scale_tool = ScaleDeploymentTool(runner)
    rollback_tool = RollbackDeploymentTool(runner)

    scale_result = await scale_tool.execute(namespace="prod", deployment="api", replicas=3)
    rollback_result = await rollback_tool.execute(namespace="prod", deployment="api", revision=4)

    assert scale_tool.tier == "reversible"
    assert rollback_tool.tier == "destructive"
    assert scale_result.success is True
    assert rollback_result.success is True
    assert runner.calls[0][0] == [
        "kubectl",
        "--namespace",
        "prod",
        "scale",
        "deployment/api",
        "--replicas=3",
    ]
    assert runner.calls[1][0] == [
        "kubectl",
        "--namespace",
        "prod",
        "rollout",
        "undo",
        "deployment/api",
        "--to-revision=4",
    ]


@pytest.mark.asyncio
async def test_db_show_locks_parses_csv_and_masks_database_url() -> None:
    runner = FakeRunner(
        CommandResult(
            command=[],
            exit_code=0,
            stdout="pid,state,query\n123,active,select 1\n",
            stderr="",
        ),
    )
    tool = DbShowLocksTool(runner)

    result = await tool.execute(database_url="postgres://user:secret@db/app")

    assert result.success is True
    assert result.data["count"] == 1
    assert result.data["rows"][0]["pid"] == "123"
    assert result.data["command"][1] == "<database_url>"


@pytest.mark.asyncio
async def test_db_kill_query_is_destructive_and_targets_pid() -> None:
    runner = FakeRunner(
        CommandResult(
            command=[],
            exit_code=0,
            stdout="pid,terminated\n123,t\n",
            stderr="",
        ),
    )
    tool = DbKillQueryTool(runner)

    result = await tool.execute(database_url="postgres://user:secret@db/app", pid=123)

    assert tool.tier == "destructive"
    assert result.success is True
    assert "WHERE pid = 123" in runner.calls[0][0][-1]
    assert result.data["command"][1] == "<database_url>"


@pytest.mark.asyncio
async def test_run_runbook_extracts_and_executes_shell_blocks(tmp_path) -> None:
    runbook_path = tmp_path / "runbooks" / "restart-api.md"
    runbook_path.parent.mkdir()
    runbook_path.write_text(
        """# Restart API

## Steps
```bash
kubectl rollout restart deployment/api
```

```python
print("ignored")
```

## Rollback
```bash
kubectl rollout undo deployment/api
```
""",
        encoding="utf-8",
    )
    runner = FakeRunner()
    tool = RunRunbookTool(VaultReader(tmp_path), runner)

    result = await tool.execute(reference="runbooks/restart-api")

    assert result.success is True
    assert result.data["completed"] == 1
    assert runner.calls == [(["/bin/sh", "-c", "kubectl rollout restart deployment/api"], 300)]


@pytest.mark.asyncio
async def test_run_code_sandbox_delegates_to_composio() -> None:
    client = FakeComposioClient()
    tool = RunCodeSandboxTool(client)

    result = await tool.execute(code="print('hello')", language="python", timeout_seconds=10)

    assert result.success is True
    assert client.calls == [
        (
            "CODEINTERPRETER_EXECUTE_CODE",
            {
                "code": "print('hello')",
                "language": "python",
                "timeout_seconds": 10,
                "files": {},
                "metadata": {},
            },
        ),
    ]


def test_create_act_tools_registers_expected_tools(tmp_path) -> None:
    client = FakeComposioClient()
    tools = create_act_tools(tmp_path, composio_client=client)

    assert {tool.name for tool in tools} == {
        "restart_pod",
        "scale_deployment",
        "rollback_deployment",
        "db_show_locks",
        "db_kill_query",
        "run_runbook",
        "run_code_sandbox",
    }
