"""Database action tools for PostgreSQL lock inspection and query termination."""

from __future__ import annotations

import csv
import io
from typing import Any

from pydantic import Field, ValidationError

from src.tools.act.common import (
    ActToolParams,
    AsyncSubprocessRunner,
    CommandResult,
    CommandRunner,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class DatabaseToolParams(ActToolParams):
    """Shared database command parameters."""

    database_url: str = Field(
        min_length=1,
        description="PostgreSQL connection URL understood by psql.",
    )
    timeout_seconds: int = Field(default=30, gt=0, le=600)


class DbShowLocksParams(DatabaseToolParams):
    """Arguments accepted by the db_show_locks tool."""

    min_duration_seconds: int = Field(default=0, ge=0)
    include_idle: bool = Field(default=False)
    limit: int = Field(default=50, gt=0, le=500)


class DbKillQueryParams(DatabaseToolParams):
    """Arguments accepted by the db_kill_query tool."""

    pid: int = Field(gt=0, description="PostgreSQL backend PID to terminate.")
    reason: str | None = Field(default=None, min_length=1)


def build_psql_command(database_url: str, sql: str) -> list[str]:
    """Build a psql command that emits CSV rows."""

    return [
        "psql",
        database_url,
        "--no-psqlrc",
        "--csv",
        "--tuples-only",
        "--command",
        sql,
    ]


def mask_database_url(command: list[str]) -> list[str]:
    """Replace the database URL in a psql command before returning it to callers."""

    if len(command) > 1 and command[0] == "psql":
        return [command[0], "<database_url>", *command[2:]]
    return command


def command_data(
    result: CommandResult,
    *,
    rows: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    """Return database command output without exposing connection secrets."""

    data: dict[str, Any] = result.model_dump()
    data["command"] = mask_database_url(result.command)
    if rows is not None:
        data["rows"] = rows
        data["count"] = len(rows)
    return data


def parse_csv_rows(output: str) -> list[dict[str, str]]:
    """Parse psql CSV output into dictionaries."""

    if not output.strip():
        return []
    return [dict(row) for row in csv.DictReader(io.StringIO(output))]


class DbShowLocksTool(Tool):
    """Show active PostgreSQL locks and related session queries."""

    name = "db_show_locks"
    description = "Show PostgreSQL locks and related active queries via psql."
    parameters = DbShowLocksParams.model_json_schema()
    tier = "readonly"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or AsyncSubprocessRunner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and query pg_locks plus pg_stat_activity."""

        try:
            params = DbShowLocksParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        idle_filter = "" if params.include_idle else "AND a.state <> 'idle'"
        sql = f"""
SELECT
  a.pid,
  a.usename,
  a.datname,
  a.application_name,
  a.state,
  l.locktype,
  l.mode,
  l.granted,
  COALESCE(EXTRACT(EPOCH FROM now() - a.query_start)::bigint, 0) AS query_age_seconds,
  left(a.query, 500) AS query
FROM pg_locks l
JOIN pg_stat_activity a ON a.pid = l.pid
WHERE a.pid <> pg_backend_pid()
  {idle_filter}
  AND COALESCE(EXTRACT(EPOCH FROM now() - a.query_start), 0) >= {params.min_duration_seconds}
ORDER BY l.granted ASC, query_age_seconds DESC
LIMIT {params.limit}
"""
        command = build_psql_command(params.database_url, sql)

        try:
            result = await self.runner.run(command, timeout_seconds=params.timeout_seconds)
        except Exception as error:
            return execution_error_result(self.name, error)

        rows = parse_csv_rows(result.stdout) if result.successful else None
        data = command_data(result, rows=rows)
        if result.successful:
            return ToolResult.ok(data)
        return ToolResult.fail(f"psql exited with status {result.exit_code}", data=data)


class DbKillQueryTool(Tool):
    """Terminate a PostgreSQL backend query by PID."""

    name = "db_kill_query"
    description = "Terminate a PostgreSQL backend query by PID via pg_terminate_backend."
    parameters = DbKillQueryParams.model_json_schema()
    tier = "destructive"

    def __init__(self, runner: CommandRunner | None = None) -> None:
        self.runner = runner or AsyncSubprocessRunner()

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and terminate the requested backend PID."""

        try:
            params = DbKillQueryParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        sql = f"""
SELECT
  pid,
  pg_terminate_backend(pid) AS terminated
FROM pg_stat_activity
WHERE pid = {params.pid}
  AND pid <> pg_backend_pid()
"""
        command = build_psql_command(params.database_url, sql)

        try:
            result = await self.runner.run(command, timeout_seconds=params.timeout_seconds)
        except Exception as error:
            return execution_error_result(self.name, error)

        rows = parse_csv_rows(result.stdout) if result.successful else None
        data = command_data(result, rows=rows)
        if params.reason is not None:
            data["reason"] = params.reason
        if result.successful:
            return ToolResult.ok(data)
        return ToolResult.fail(f"psql exited with status {result.exit_code}", data=data)
