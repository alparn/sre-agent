"""Metric baseline calculation and vault persistence."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from src.adapters.interface import MetricPoint, ObservabilityBackend
from src.vault.reader import VaultReader
from src.vault.writer import VaultWriter, slugify


class MetricBaseline(BaseModel):
    """Percentile baseline for a single metric over a time window."""

    model_config = ConfigDict(extra="forbid")

    metric: str
    query: str
    sample_count: int = Field(ge=0)
    p50: float | None = None
    p95: float | None = None
    p99: float | None = None
    min_value: float | None = None
    max_value: float | None = None


class ServiceBaseline(BaseModel):
    """Baseline bundle for one service."""

    model_config = ConfigDict(extra="forbid")

    service: str
    from_ts: datetime
    to_ts: datetime
    metrics: list[MetricBaseline] = Field(default_factory=list)
    seasonality: list[str] = Field(default_factory=list)


DEFAULT_METRIC_QUERIES: dict[str, str] = {
    "error_rate": (
        'sum(rate(http_requests_total{{service="{service}",status=~"5.."}}[5m])) '
        '/ clamp_min(sum(rate(http_requests_total{{service="{service}"}}[5m])), 1)'
    ),
    "latency_ms": (
        'histogram_quantile(0.95, '
        'sum(rate(http_request_duration_seconds_bucket{{service="{service}"}}[5m])) by (le)) * 1000'
    ),
    "rps": 'sum(rate(http_requests_total{{service="{service}"}}[5m]))',
}


class BaselineDiscovery:
    """Calculates service metric baselines from the observability backend."""

    def __init__(
        self,
        backend: ObservabilityBackend,
        vault_writer: VaultWriter,
        *,
        lookback_days: int = 90,
        step: str = "1h",
        metric_queries: dict[str, str] | None = None,
    ) -> None:
        if lookback_days <= 0:
            msg = "lookback_days must be greater than 0"
            raise ValueError(msg)
        self.backend = backend
        self.vault_writer = vault_writer
        self.lookback_days = lookback_days
        self.step = step
        self.metric_queries = metric_queries or DEFAULT_METRIC_QUERIES
        self.reader = VaultReader(vault_writer.root)

    async def recalculate(self, services: Iterable[str] | None = None) -> list[ServiceBaseline]:
        """Recalculate baselines for known or explicitly supplied services."""

        service_names = sorted(set(services or await self.discover_service_names()))
        to_ts = datetime.now(UTC)
        from_ts = to_ts - timedelta(days=self.lookback_days)
        baselines = [
            await self.calculate_for_service(service, from_ts=from_ts, to_ts=to_ts)
            for service in service_names
        ]
        self.write_baselines(baselines)
        return baselines

    async def calculate_for_service(
        self,
        service: str,
        *,
        from_ts: datetime,
        to_ts: datetime,
    ) -> ServiceBaseline:
        """Fetch metrics for one service and compute percentiles."""

        metric_baselines: list[MetricBaseline] = []
        all_points: list[MetricPoint] = []
        for metric, query_template in self.metric_queries.items():
            query = query_template.format(service=self._escape_label_value(service))
            series = await self.backend.get_metrics(
                query=query,
                from_ts=from_ts,
                to_ts=to_ts,
                step=self.step,
            )
            points = [point for item in series for point in item.points]
            all_points.extend(points)
            values = [point.value for point in points if math.isfinite(point.value)]
            metric_baselines.append(
                MetricBaseline(
                    metric=metric,
                    query=query,
                    sample_count=len(values),
                    p50=self._percentile(values, 50),
                    p95=self._percentile(values, 95),
                    p99=self._percentile(values, 99),
                    min_value=min(values) if values else None,
                    max_value=max(values) if values else None,
                ),
            )

        return ServiceBaseline(
            service=service,
            from_ts=from_ts,
            to_ts=to_ts,
            metrics=metric_baselines,
            seasonality=self.detect_seasonality(all_points),
        )

    async def discover_service_names(self) -> list[str]:
        """Find services from topology first and service notes as a fallback."""

        services = {node.service for node in await self.backend.get_topology()}
        for note in self.reader.list_notes():
            if note.startswith("services/") and note.endswith(".md"):
                services.add(note.removeprefix("services/").removesuffix(".md"))
        return sorted(services)

    def write_baselines(self, baselines: list[ServiceBaseline]) -> None:
        """Write global and per-service baseline summaries to the vault."""

        generated_at = datetime.now(UTC).isoformat()
        self.vault_writer.write_note(
            "infrastructure/baselines.md",
            self._global_baseline_note(baselines, generated_at),
            commit_message="Update discovered service baselines",
        )
        for baseline in baselines:
            self.vault_writer.append_to_section(
                f"services/{slugify(baseline.service)}.md",
                "## Baseline Snapshots",
                self._service_baseline_markdown(baseline, generated_at),
                commit_message=f"Update metric baselines for {baseline.service}",
            )

    @staticmethod
    def detect_seasonality(points: list[MetricPoint]) -> list[str]:
        """Detect simple hourly and weekday patterns from timestamped samples."""

        if len(points) < 24:
            return ["Insufficient samples for seasonality detection."]

        by_hour: dict[int, list[float]] = defaultdict(list)
        by_weekday: dict[int, list[float]] = defaultdict(list)
        for point in points:
            if not math.isfinite(point.value):
                continue
            by_hour[point.timestamp.hour].append(point.value)
            by_weekday[point.timestamp.weekday()].append(point.value)

        observations: list[str] = []
        hourly = BaselineDiscovery._rank_bucket_means(by_hour)
        if hourly:
            high_hour, high_value = hourly[-1]
            low_hour, low_value = hourly[0]
            observations.append(
                f"Hourly range: peak around {high_hour:02d}:00 "
                f"({high_value:.4g}), low around {low_hour:02d}:00 ({low_value:.4g}).",
            )

        weekdays = BaselineDiscovery._rank_bucket_means(by_weekday)
        if weekdays:
            weekday_names = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
            high_day, high_value = weekdays[-1]
            observations.append(
                f"Highest weekday average: {weekday_names[high_day]} ({high_value:.4g}).",
            )

        return observations or ["No clear seasonality detected."]

    @staticmethod
    def _global_baseline_note(baselines: list[ServiceBaseline], generated_at: str) -> str:
        lines = [
            "# Metric Baselines",
            "",
            f"last_updated: {generated_at}",
            "",
            "| Service | Metric | Samples | p50 | p95 | p99 |",
            "|---------|--------|---------|-----|-----|-----|",
        ]
        for baseline in baselines:
            for metric in baseline.metrics:
                lines.append(
                    "| "
                    f"[[services/{slugify(baseline.service)}|{baseline.service}]] | "
                    f"{metric.metric} | {metric.sample_count} | "
                    f"{BaselineDiscovery._format_number(metric.p50)} | "
                    f"{BaselineDiscovery._format_number(metric.p95)} | "
                    f"{BaselineDiscovery._format_number(metric.p99)} |",
                )
        if not baselines:
            lines.append("| No services discovered | | 0 | | | |")
        lines.append("")
        return "\n".join(lines)

    @staticmethod
    def _service_baseline_markdown(baseline: ServiceBaseline, generated_at: str) -> str:
        lines = [
            f"### {generated_at}",
            f"- Window: {baseline.from_ts.isoformat()} to {baseline.to_ts.isoformat()}",
            "",
            "| Metric | Samples | p50 | p95 | p99 | min | max |",
            "|--------|---------|-----|-----|-----|-----|-----|",
        ]
        for metric in baseline.metrics:
            lines.append(
                f"| {metric.metric} | {metric.sample_count} | "
                f"{BaselineDiscovery._format_number(metric.p50)} | "
                f"{BaselineDiscovery._format_number(metric.p95)} | "
                f"{BaselineDiscovery._format_number(metric.p99)} | "
                f"{BaselineDiscovery._format_number(metric.min_value)} | "
                f"{BaselineDiscovery._format_number(metric.max_value)} |",
            )
        lines.extend(["", "Seasonality:"])
        lines.extend(f"- {item}" for item in baseline.seasonality)
        return "\n".join(lines)

    @staticmethod
    def _percentile(values: list[float], percentile: int) -> float | None:
        if not values:
            return None
        ordered = sorted(values)
        rank = (len(ordered) - 1) * (percentile / 100)
        lower = math.floor(rank)
        upper = math.ceil(rank)
        if lower == upper:
            return ordered[int(rank)]
        weight = rank - lower
        return ordered[lower] * (1 - weight) + ordered[upper] * weight

    @staticmethod
    def _rank_bucket_means(buckets: dict[int, list[float]]) -> list[tuple[int, float]]:
        means = [
            (bucket, sum(values) / len(values))
            for bucket, values in buckets.items()
            if values
        ]
        return sorted(means, key=lambda item: item[1])

    @staticmethod
    def _format_number(value: float | None) -> str:
        return "" if value is None else f"{value:.4g}"

    @staticmethod
    def _escape_label_value(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')
