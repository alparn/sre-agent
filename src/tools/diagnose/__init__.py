"""Diagnose tool registration helpers."""

from __future__ import annotations

from src.adapters.interface import ObservabilityBackend
from src.tools.diagnose.correlate_events import CorrelateEventsTool
from src.tools.diagnose.diff_metrics import DiffMetricsTool
from src.tools.diagnose.find_anomalies import FindAnomaliesTool
from src.tools.diagnose.trace_bottleneck import TraceBottleneckTool
from src.tools.types import Tool


def create_diagnose_tools(backend: ObservabilityBackend) -> list[Tool]:
    """Create all read-only diagnostic tools for a backend instance."""

    return [
        CorrelateEventsTool(backend),
        DiffMetricsTool(backend),
        FindAnomaliesTool(backend),
        TraceBottleneckTool(backend),
    ]


__all__ = [
    "CorrelateEventsTool",
    "DiffMetricsTool",
    "FindAnomaliesTool",
    "TraceBottleneckTool",
    "create_diagnose_tools",
]
