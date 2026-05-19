"""Deterministic compression for common observability payloads."""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from statistics import quantiles
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from src.tools.types import ToolResult

ContentType = Literal["logs", "metrics", "kubectl", "trace", "generic", "already_compressed"]

MESSAGE_KEYS = ("message", "msg", "line", "log", "body")
TIMESTAMP_KEYS = ("timestamp", "ts", "time", "datetime")
VALUE_KEYS = ("value", "val", "y")
ERROR_WORDS = ("error", "failed", "exception", "timeout", "panic", "fatal")
KUBECTL_STATUS_PATTERN = re.compile(
    r"(?P<name>\S+)\s+(?P<ready>\d+/\d+)\s+(?P<status>\S+)\s+"
    r"(?P<restarts>\d+)(?:\s+\S+)?",
)


class CompressionSummary(BaseModel):
    """Metadata attached to rule-compressed tool results."""

    model_config = ConfigDict(extra="forbid")

    content_type: ContentType
    original_items: int = Field(ge=0)
    compressed_items: int = Field(ge=0)
    summary: str


class RuleBasedCompressor:
    """Compress logs, metrics, kubectl output, traces, and generic JSON without LLM calls."""

    def __init__(
        self,
        *,
        max_log_patterns: int = 25,
        max_metric_points: int = 20,
        max_trace_spans: int = 25,
        max_generic_chars: int = 4000,
    ) -> None:
        self.max_log_patterns = max_log_patterns
        self.max_metric_points = max_metric_points
        self.max_trace_spans = max_trace_spans
        self.max_generic_chars = max_generic_chars

    def compress_tool_result(self, result: ToolResult) -> ToolResult:
        """Return a compact equivalent of a tool result when its payload is large."""

        if self._is_already_compressed(result.data):
            return result

        content_type = self.detect_content_type(result.data)
        if content_type == "logs":
            compressed = self._compress_logs(result.data)
        elif content_type == "metrics":
            compressed = self._compress_metrics(result.data)
        elif content_type == "kubectl":
            compressed = self._compress_kubectl(result.data)
        elif content_type == "trace":
            compressed = self._compress_trace(result.data)
        else:
            compressed = self._compress_generic(result.data)

        data = {
            "compressed": True,
            "compression": compressed.model_dump(mode="json"),
            "data": compressed.summary,
        }
        return ToolResult(success=result.success, data=data, error=result.error)

    def detect_content_type(self, data: Any) -> ContentType:
        """Infer the payload shape from keys and string markers."""

        if self._is_already_compressed(data):
            return "already_compressed"

        items = self._as_items(data)
        if items and self._looks_like_logs(items):
            return "logs"
        if items and self._looks_like_metrics(items):
            return "metrics"
        if items and self._looks_like_trace(items):
            return "trace"

        text = self._to_text(data)
        if "kubectl" in text.lower() or KUBECTL_STATUS_PATTERN.search(text):
            return "kubectl"
        return "generic"

    def _compress_logs(self, data: Any) -> CompressionSummary:
        entries = self._as_items(data)
        lines = [self._log_line(entry) for entry in entries]
        counts = Counter(line for line in lines if line)
        first_ts = self._first_timestamp(entries)
        last_ts = self._last_timestamp(entries)
        patterns = counts.most_common(self.max_log_patterns)
        rendered = [
            f'{count}x "{line}"{self._time_range_suffix(first_ts, last_ts)}'
            for line, count in patterns
        ]
        if len(counts) > self.max_log_patterns:
            omitted = len(counts) - self.max_log_patterns
            rendered.append(f"... {omitted} additional patterns omitted")

        return CompressionSummary(
            content_type="logs",
            original_items=len(lines),
            compressed_items=len(rendered),
            summary="\n".join(rendered) or "No log lines were present.",
        )

    def _compress_metrics(self, data: Any) -> CompressionSummary:
        series = self._as_metric_series(data)
        rendered: list[str] = []
        point_count = 0

        for name, points in series:
            values = [point[1] for point in points if math.isfinite(point[1])]
            point_count += len(points)
            if not values:
                rendered.append(f"{name}: no numeric points")
                continue

            trend = "flat"
            if len(values) >= 2:
                delta = values[-1] - values[0]
                if delta > 0:
                    trend = "increasing"
                elif delta < 0:
                    trend = "decreasing"

            p99 = max(values) if len(values) < 2 else quantiles(values, n=100)[98]
            anomalies = self._metric_anomalies(points)
            rendered.append(
                f"{name}: trend={trend}, min={min(values):.4g}, max={max(values):.4g}, "
                f"p99={p99:.4g}, points={len(points)}, anomalies={len(anomalies)}",
            )
            rendered.extend(
                f"  anomaly {timestamp}: {value:.4g}" for timestamp, value in anomalies[:5]
            )

        return CompressionSummary(
            content_type="metrics",
            original_items=point_count,
            compressed_items=len(rendered),
            summary="\n".join(rendered) or "No metric points were present.",
        )

    def _compress_kubectl(self, data: Any) -> CompressionSummary:
        text = self._to_text(data)
        statuses: list[str] = []
        events: list[str] = []

        for line in text.splitlines():
            match = KUBECTL_STATUS_PATTERN.search(line.strip())
            if match:
                statuses.append(
                    "{name}: ready={ready}, status={status}, restarts={restarts}".format(
                        **match.groupdict(),
                    ),
                )
            elif any(word in line.lower() for word in ("warning", "failed", "back-off", "oom")):
                events.append(line.strip())

        rendered = statuses[:50]
        if events:
            rendered.append("Events:")
            rendered.extend(events[:25])

        return CompressionSummary(
            content_type="kubectl",
            original_items=len(text.splitlines()),
            compressed_items=len(rendered),
            summary="\n".join(rendered) or text[: self.max_generic_chars],
        )

    def _compress_trace(self, data: Any) -> CompressionSummary:
        spans = self._as_items(data)
        critical = sorted(
            spans,
            key=lambda span: self._numeric_value(span, "duration_ms", "duration", default=0.0),
            reverse=True,
        )
        error_spans = [
            span
            for span in spans
            if self._string_value(span, "status", "error", "kind").lower() in {"error", "true"}
            or any(word in self._to_text(span).lower() for word in ERROR_WORDS)
        ]

        selected = self._dedupe_items([*error_spans, *critical[: self.max_trace_spans]])
        rendered = [
            self._format_mapping(
                span,
                keys=("name", "operation", "service", "status", "duration_ms", "duration"),
            )
            for span in selected[: self.max_trace_spans]
        ]

        return CompressionSummary(
            content_type="trace",
            original_items=len(spans),
            compressed_items=len(rendered),
            summary="\n".join(rendered) or "No trace spans were present.",
        )

    def _compress_generic(self, data: Any) -> CompressionSummary:
        text = self._to_text(data)
        summary = text
        if len(text) > self.max_generic_chars:
            summary = text[: self.max_generic_chars].rstrip() + "\n... truncated by rule compressor"
        return CompressionSummary(
            content_type="generic",
            original_items=1 if data is not None else 0,
            compressed_items=1 if summary else 0,
            summary=summary,
        )

    @staticmethod
    def _is_already_compressed(data: Any) -> bool:
        return isinstance(data, Mapping) and data.get("compressed") is True

    @staticmethod
    def _as_items(data: Any) -> list[Any]:
        if isinstance(data, Mapping):
            for key in ("logs", "entries", "items", "results", "spans", "traces", "points", "data"):
                value = data.get(key)
                if isinstance(value, Sequence) and not isinstance(value, str):
                    return list(value)
            return [data]
        if isinstance(data, Sequence) and not isinstance(data, str):
            return list(data)
        return []

    @classmethod
    def _looks_like_logs(cls, items: list[Any]) -> bool:
        mappings = [item for item in items[:10] if isinstance(item, Mapping)]
        return bool(mappings) and any(any(key in item for key in MESSAGE_KEYS) for item in mappings)

    @classmethod
    def _looks_like_metrics(cls, items: list[Any]) -> bool:
        mappings = [item for item in items[:10] if isinstance(item, Mapping)]
        if not mappings:
            return False
        return any("points" in item or "values" in item for item in mappings) or any(
            any(key in item for key in VALUE_KEYS) for item in mappings
        )

    @staticmethod
    def _looks_like_trace(items: list[Any]) -> bool:
        mappings = [item for item in items[:10] if isinstance(item, Mapping)]
        return bool(mappings) and any(
            "span" in str(item.get("type", "")).lower()
            or "trace_id" in item
            or "span_id" in item
            or "duration_ms" in item
            for item in mappings
        )

    @classmethod
    def _log_line(cls, entry: Any) -> str:
        if isinstance(entry, Mapping):
            for key in MESSAGE_KEYS:
                value = entry.get(key)
                if value:
                    return str(value).strip()
        return str(entry).strip()

    @classmethod
    def _first_timestamp(cls, entries: list[Any]) -> str | None:
        for entry in entries:
            timestamp = cls._timestamp(entry)
            if timestamp:
                return timestamp
        return None

    @classmethod
    def _last_timestamp(cls, entries: list[Any]) -> str | None:
        for entry in reversed(entries):
            timestamp = cls._timestamp(entry)
            if timestamp:
                return timestamp
        return None

    @staticmethod
    def _timestamp(entry: Any) -> str | None:
        if not isinstance(entry, Mapping):
            return None
        for key in TIMESTAMP_KEYS:
            value = entry.get(key)
            if value:
                return str(value)
        return None

    @staticmethod
    def _time_range_suffix(first_ts: str | None, last_ts: str | None) -> str:
        if not first_ts and not last_ts:
            return ""
        if first_ts == last_ts or not last_ts:
            return f" [{first_ts}]"
        return f" [{first_ts} - {last_ts}]"

    @classmethod
    def _as_metric_series(cls, data: Any) -> list[tuple[str, list[tuple[str, float]]]]:
        items = cls._as_items(data)
        series: list[tuple[str, list[tuple[str, float]]]] = []

        for index, item in enumerate(items, start=1):
            if not isinstance(item, Mapping):
                continue
            name = str(
                item.get("query")
                or item.get("name")
                or item.get("metric")
                or f"series_{index}",
            )
            raw_points = item.get("points") or item.get("values")
            if isinstance(raw_points, Sequence) and not isinstance(raw_points, str):
                points = cls._coerce_metric_points(raw_points)
            else:
                value = cls._coerce_float(cls._first_present(item, VALUE_KEYS))
                points = [("current", value)] if value is not None else []
            series.append((name, points))

        return series

    @classmethod
    def _coerce_metric_points(cls, raw_points: Sequence[Any]) -> list[tuple[str, float]]:
        points: list[tuple[str, float]] = []
        for index, point in enumerate(raw_points, start=1):
            timestamp = str(index)
            value: float | None = None
            if isinstance(point, Mapping):
                timestamp = str(cls._first_present(point, TIMESTAMP_KEYS) or index)
                value = cls._coerce_float(cls._first_present(point, VALUE_KEYS))
            elif isinstance(point, Sequence) and not isinstance(point, str) and len(point) >= 2:
                timestamp = str(point[0])
                value = cls._coerce_float(point[1])
            else:
                value = cls._coerce_float(point)
            if value is not None:
                points.append((timestamp, value))
        return points

    @staticmethod
    def _metric_anomalies(points: list[tuple[str, float]]) -> list[tuple[str, float]]:
        values = [value for _, value in points]
        if len(values) < 4:
            return []
        mean = sum(values) / len(values)
        variance = sum((value - mean) ** 2 for value in values) / len(values)
        stdev = math.sqrt(variance)
        if stdev == 0:
            return []
        return [(timestamp, value) for timestamp, value in points if abs(value - mean) > stdev * 3]

    @staticmethod
    def _first_present(mapping: Mapping[str, Any], keys: Iterable[str]) -> Any:
        for key in keys:
            if key in mapping:
                return mapping[key]
        return None

    @staticmethod
    def _coerce_float(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @classmethod
    def _numeric_value(cls, value: Any, *keys: str, default: float) -> float:
        if not isinstance(value, Mapping):
            return default
        coerced = cls._coerce_float(cls._first_present(value, keys))
        return coerced if coerced is not None else default

    @classmethod
    def _string_value(cls, value: Any, *keys: str) -> str:
        if not isinstance(value, Mapping):
            return ""
        item = cls._first_present(value, keys)
        return str(item or "")

    @staticmethod
    def _dedupe_items(items: list[Any]) -> list[Any]:
        seen: set[str] = set()
        deduped: list[Any] = []
        for item in items:
            key = json.dumps(item, sort_keys=True, default=str)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(item)
        return deduped

    @staticmethod
    def _format_mapping(value: Any, *, keys: Sequence[str]) -> str:
        if not isinstance(value, Mapping):
            return str(value)
        parts = [f"{key}={value[key]}" for key in keys if key in value and value[key] is not None]
        return ", ".join(parts) if parts else json.dumps(value, sort_keys=True, default=str)

    @staticmethod
    def _to_text(data: Any) -> str:
        if isinstance(data, str):
            return data
        return json.dumps(data, indent=2, sort_keys=True, default=str)
