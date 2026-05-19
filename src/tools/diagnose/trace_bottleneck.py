"""Read-only tool for finding slow spans in a distributed trace."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Self

from pydantic import Field, ValidationError, model_validator

from src.adapters.interface import ObservabilityBackend, Trace, TraceSpan
from src.tools.diagnose.common import (
    DiagnoseToolParams,
    execution_error_result,
    invalid_args_result,
)
from src.tools.types import Tool, ToolResult


class TraceBottleneckParams(DiagnoseToolParams):
    """Arguments accepted by the trace_bottleneck tool."""

    trace_id: str = Field(min_length=1, description="Trace ID to inspect.")
    from_ts: datetime = Field(description="Inclusive start timestamp for trace lookup.")
    to_ts: datetime = Field(description="Exclusive end timestamp for trace lookup.")
    service: str | None = Field(default=None, min_length=1, description="Optional service filter.")
    top_n: int = Field(default=5, gt=0, le=50, description="Number of slow spans to return.")

    @model_validator(mode="after")
    def validate_window(self) -> Self:
        """Require a non-empty time window."""

        if self.from_ts >= self.to_ts:
            msg = "from_ts must be before to_ts"
            raise ValueError(msg)
        return self


class TraceBottleneckTool(Tool):
    """Tool wrapper that extracts slow and error spans from a trace."""

    name = "trace_bottleneck"
    description = "Find the slowest spans and likely bottleneck in a trace."
    parameters = TraceBottleneckParams.model_json_schema()
    tier = "readonly"

    def __init__(self, backend: ObservabilityBackend) -> None:
        self.backend = backend

    async def execute(self, **kwargs: Any) -> ToolResult:
        """Validate arguments and inspect the requested trace."""

        try:
            params = TraceBottleneckParams.model_validate(kwargs)
        except ValidationError as error:
            return invalid_args_result(self.name, error)

        try:
            traces = await self.backend.get_traces(
                from_ts=params.from_ts,
                to_ts=params.to_ts,
                service=params.service,
                trace_id=params.trace_id,
            )
        except Exception as error:
            return execution_error_result(self.name, error)

        trace = next((item for item in traces if item.trace_id == params.trace_id), None)
        if trace is None and traces:
            trace = traces[0]
        if trace is None:
            return ToolResult.ok(
                {
                    "trace_id": params.trace_id,
                    "found": False,
                    "bottleneck": None,
                    "slow_spans": [],
                    "error_spans": [],
                },
            )

        slow_spans = self._slow_spans(trace, params.top_n)
        error_spans = self._error_spans(trace)
        bottleneck = slow_spans[0] if slow_spans else None
        return ToolResult.ok(
            {
                "trace_id": trace.trace_id,
                "found": True,
                "trace": trace.model_dump(mode="json", exclude={"spans"}),
                "span_count": len(trace.spans),
                "bottleneck": bottleneck,
                "slow_spans": slow_spans,
                "error_spans": error_spans,
            },
        )

    @staticmethod
    def _slow_spans(trace: Trace, limit: int) -> list[dict[str, Any]]:
        spans = [span for span in trace.spans if span.duration_ms is not None]
        spans = sorted(spans, key=lambda span: span.duration_ms or 0, reverse=True)
        return [
            TraceBottleneckTool._span_summary(span, trace.duration_ms)
            for span in spans[:limit]
        ]

    @staticmethod
    def _error_spans(trace: Trace) -> list[dict[str, Any]]:
        return [
            TraceBottleneckTool._span_summary(span, trace.duration_ms)
            for span in trace.spans
            if (span.status or "").lower() in {"error", "failed"}
            or span.attributes.get("error") is True
        ]

    @staticmethod
    def _span_summary(span: TraceSpan, trace_duration_ms: float | None) -> dict[str, Any]:
        duration = span.duration_ms
        return {
            "span_id": span.span_id,
            "parent_span_id": span.parent_span_id,
            "name": span.name,
            "service": span.service,
            "start_time": span.start_time.isoformat() if span.start_time else None,
            "duration_ms": duration,
            "status": span.status,
            "attributes": span.attributes,
            "trace_duration_percent": (duration / trace_duration_ms) * 100
            if duration is not None and trace_duration_ms
            else None,
        }


__all__ = ["TraceBottleneckParams", "TraceBottleneckTool"]
