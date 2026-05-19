"""Observe tool registration helpers."""

from __future__ import annotations

from src.adapters.interface import ObservabilityBackend
from src.tools.observe.get_alerts import GetAlertsTool
from src.tools.observe.get_deployments import GetDeploymentsTool
from src.tools.observe.get_logs import GetLogsTool
from src.tools.observe.get_metrics import GetMetricsTool
from src.tools.observe.get_topology import GetTopologyTool
from src.tools.observe.get_traces import GetTracesTool
from src.tools.types import Tool


def create_observe_tools(backend: ObservabilityBackend) -> list[Tool]:
    """Create all read-only observability tools for a backend instance."""

    return [
        GetLogsTool(backend),
        GetMetricsTool(backend),
        GetTracesTool(backend),
        GetAlertsTool(backend),
        GetTopologyTool(backend),
        GetDeploymentsTool(backend),
    ]


__all__ = [
    "GetAlertsTool",
    "GetDeploymentsTool",
    "GetLogsTool",
    "GetMetricsTool",
    "GetTopologyTool",
    "GetTracesTool",
    "create_observe_tools",
]
