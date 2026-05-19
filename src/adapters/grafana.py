"""Grafana observability adapter backed by Loki, Prometheus, Tempo, and Alertmanager."""

from __future__ import annotations

import json
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, cast

import httpx

from src.adapters.interface import (
    Alert,
    AlertStatus,
    Deployment,
    LogEntry,
    MetricPoint,
    MetricSeries,
    ObservabilityBackend,
    ServiceNode,
    Trace,
    TraceSpan,
)
from src.config.schema import GrafanaConfig


class GrafanaAdapterError(Exception):
    """Raised when a Grafana-backed query cannot be completed."""


class GrafanaAdapter(ObservabilityBackend):
    """Adapter for the Grafana OSS observability stack."""

    def __init__(
        self,
        *,
        loki_url: str,
        prometheus_url: str,
        tempo_url: str,
        alertmanager_url: str,
        timeout_seconds: float = 30.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        if timeout_seconds <= 0:
            msg = "timeout_seconds must be greater than 0"
            raise ValueError(msg)

        self.loki_url = self._normalize_base_url(loki_url)
        self.prometheus_url = self._normalize_base_url(prometheus_url)
        self.tempo_url = self._normalize_base_url(tempo_url)
        self.alertmanager_url = self._normalize_base_url(alertmanager_url)
        self._client = client or httpx.AsyncClient(timeout=timeout_seconds)
        self._owns_client = client is None

    @classmethod
    def from_config(cls, config: GrafanaConfig) -> GrafanaAdapter:
        """Build an adapter from validated Grafana config."""

        return cls(
            loki_url=str(config.loki_url),
            prometheus_url=str(config.prometheus_url),
            tempo_url=str(config.tempo_url),
            alertmanager_url=str(config.alertmanager_url),
        )

    async def aclose(self) -> None:
        """Close the owned HTTP client, if any."""

        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> GrafanaAdapter:
        return self

    async def __aexit__(self, *_exc_info: object) -> None:
        await self.aclose()

    async def get_logs(
        self,
        service: str,
        from_ts: datetime,
        to_ts: datetime,
        filter: str | None = None,
        limit: int = 100,
    ) -> list[LogEntry]:
        """Query Loki logs for a service."""

        if limit <= 0:
            msg = "limit must be greater than 0"
            raise ValueError(msg)

        response = await self._get(
            f"{self.loki_url}/loki/api/v1/query_range",
            params={
                "query": self._build_logql(service, filter),
                "start": self._to_unix_nanos(from_ts),
                "end": self._to_unix_nanos(to_ts),
                "limit": limit,
                "direction": "backward",
            },
        )
        data = self._require_success(response, "Loki")
        streams = self._data_result(data)
        entries: list[LogEntry] = []
        for stream in streams:
            stream_data = self._as_mapping(stream)
            labels = self._string_dict(stream_data.get("stream"))
            for value in self._as_list(stream_data.get("values")):
                pair = self._as_list(value)
                if len(pair) < 2:
                    continue
                entries.append(
                    LogEntry(
                        timestamp=self._from_unix_nanos(pair[0]),
                        message=str(pair[1]),
                        service=labels.get("service") or labels.get("app") or service,
                        labels=labels,
                        raw={"stream": labels},
                    ),
                )
        return sorted(entries, key=lambda entry: entry.timestamp)

    async def get_metrics(
        self,
        query: str,
        from_ts: datetime,
        to_ts: datetime,
        step: str = "60s",
    ) -> list[MetricSeries]:
        """Query Prometheus using PromQL's range query API."""

        response = await self._get(
            f"{self.prometheus_url}/api/v1/query_range",
            params={
                "query": query,
                "start": self._to_unix_seconds(from_ts),
                "end": self._to_unix_seconds(to_ts),
                "step": step,
            },
        )
        data = self._require_success(response, "Prometheus")
        series: list[MetricSeries] = []
        for result in self._data_result(data):
            result_data = self._as_mapping(result)
            points = [
                MetricPoint(timestamp=self._from_unix_seconds(point[0]), value=float(point[1]))
                for point in (
                    self._as_list(value) for value in self._as_list(result_data.get("values"))
                )
                if len(point) >= 2
            ]
            series.append(
                MetricSeries(
                    query=query,
                    metric=self._string_dict(result_data.get("metric")),
                    points=points,
                ),
            )
        return series

    async def get_traces(
        self,
        from_ts: datetime,
        to_ts: datetime,
        service: str | None = None,
        trace_id: str | None = None,
        has_error: bool | None = None,
    ) -> list[Trace]:
        """Query Tempo for a trace by ID or search traces by service/error state."""

        if trace_id:
            response = await self._get(f"{self.tempo_url}/api/traces/{trace_id}")
            data = self._require_tempo_payload(response)
            return [self._trace_from_detail(trace_id, data)]

        params: dict[str, Any] = {
            "start": int(self._to_unix_seconds(from_ts)),
            "end": int(self._to_unix_seconds(to_ts)),
            "limit": 100,
        }
        query = self._build_traceql(service, has_error)
        if query:
            params["q"] = query

        response = await self._get(f"{self.tempo_url}/api/search", params=params)
        data = self._require_tempo_payload(response)
        return [self._trace_from_search_result(item) for item in self._tempo_traces(data)]

    async def get_alerts(
        self,
        status: AlertStatus | None = None,
        service: str | None = None,
    ) -> list[Alert]:
        """Query Alertmanager alerts."""

        params: list[tuple[str, str]] = []
        if status == "firing":
            params.append(("active", "true"))
        elif status == "resolved":
            params.append(("active", "false"))
        if service:
            params.append(("filter", f'service="{service}"'))

        response = await self._get(f"{self.alertmanager_url}/api/v2/alerts", params=params)
        payload = response.json()
        if not isinstance(payload, list):
            msg = "Alertmanager returned an unexpected response shape"
            raise GrafanaAdapterError(msg)

        alerts = [self._alert_from_payload(item) for item in payload]
        if status is not None:
            alerts = [alert for alert in alerts if alert.status == status]
        if service is not None:
            alerts = [alert for alert in alerts if alert.service == service]
        return alerts

    async def get_topology(self) -> list[ServiceNode]:
        """Return service topology.

        The base Grafana OSS stack has no single portable topology API. Discovery will
        layer richer topology extraction on top of traces and service metadata later.
        """

        return []

    async def get_deployments(
        self,
        since: datetime,
        service: str | None = None,
    ) -> list[Deployment]:
        """Return deployment events.

        Deployment data is environment-specific in Grafana setups, so the MVP exposes
        the interface and leaves source-specific discovery for a later integration.
        """

        return []

    async def _get(
        self,
        url: str,
        *,
        params: Mapping[str, Any] | list[tuple[str, str]] | None = None,
    ) -> httpx.Response:
        try:
            response = await self._client.get(url, params=params)
            response.raise_for_status()
        except httpx.HTTPError as error:
            msg = f"Grafana backend request failed: {error}"
            raise GrafanaAdapterError(msg) from error
        return response

    @staticmethod
    def _normalize_base_url(url: str) -> str:
        normalized = url.rstrip("/")
        if not normalized:
            msg = "backend URL must not be empty"
            raise ValueError(msg)
        return normalized

    @classmethod
    def _require_success(cls, response: httpx.Response, backend_name: str) -> Mapping[str, Any]:
        data = cls._as_mapping(response.json())
        if data.get("status") != "success":
            error = data.get("error") or data.get("message") or "unknown error"
            msg = f"{backend_name} query failed: {error}"
            raise GrafanaAdapterError(msg)
        return data

    @classmethod
    def _require_tempo_payload(cls, response: httpx.Response) -> Mapping[str, Any]:
        payload = cls._as_mapping(response.json())
        if payload.get("status") == "error":
            msg = f"Tempo query failed: {payload.get('error') or 'unknown error'}"
            raise GrafanaAdapterError(msg)
        return payload

    @classmethod
    def _data_result(cls, payload: Mapping[str, Any]) -> list[Any]:
        data = cls._as_mapping(payload.get("data"))
        return cls._as_list(data.get("result"))

    @classmethod
    def _tempo_traces(cls, payload: Mapping[str, Any]) -> list[Any]:
        data = cls._as_mapping(payload.get("data"))
        traces = data.get("traces", payload.get("traces", []))
        return cls._as_list(traces)

    @staticmethod
    def _build_logql(service: str, filter_value: str | None) -> str:
        selector = f'{{service="{GrafanaAdapter._escape_label_value(service)}"}}'
        if not filter_value:
            return selector
        if filter_value.lstrip().startswith("|"):
            return f"{selector} {filter_value.strip()}"
        return f"{selector} |= {json.dumps(filter_value)}"

    @staticmethod
    def _build_traceql(service: str | None, has_error: bool | None) -> str | None:
        predicates: list[str] = []
        if service:
            escaped_service = service.replace("\\", "\\\\").replace('"', '\\"')
            predicates.append(f'resource.service.name = "{escaped_service}"')
        if has_error is True:
            predicates.append("status = error")
        if not predicates:
            return None
        return "{ " + " && ".join(predicates) + " }"

    @staticmethod
    def _escape_label_value(value: str) -> str:
        return value.replace("\\", "\\\\").replace('"', '\\"')

    @staticmethod
    def _to_unix_seconds(value: datetime) -> float:
        return value.timestamp()

    @staticmethod
    def _to_unix_nanos(value: datetime) -> int:
        return int(value.timestamp() * 1_000_000_000)

    @staticmethod
    def _from_unix_seconds(value: Any) -> datetime:
        return datetime.fromtimestamp(float(value), UTC)

    @staticmethod
    def _from_unix_nanos(value: Any) -> datetime:
        return datetime.fromtimestamp(int(value) / 1_000_000_000, UTC)

    @staticmethod
    def _optional_datetime(value: Any) -> datetime | None:
        if not value:
            return None
        if isinstance(value, str):
            normalized = value.replace("Z", "+00:00")
            try:
                return datetime.fromisoformat(normalized)
            except ValueError:
                return None
        return None

    @staticmethod
    def _optional_nanos_datetime(value: Any) -> datetime | None:
        if value in (None, "", 0, "0"):
            return None
        return GrafanaAdapter._from_unix_nanos(value)

    @classmethod
    def _trace_from_search_result(cls, value: Any) -> Trace:
        data = cls._as_mapping(value)
        trace_id = str(data.get("traceID") or data.get("traceId") or data.get("trace_id") or "")
        return Trace(
            trace_id=trace_id,
            service=cls._optional_str(data.get("rootServiceName") or data.get("service")),
            name=cls._optional_str(data.get("rootTraceName") or data.get("name")),
            start_time=cls._optional_nanos_datetime(
                data.get("startTimeUnixNano") or data.get("startTimeUnixNanoSec"),
            ),
            duration_ms=cls._optional_float(data.get("durationMs")),
            has_error=bool(data.get("error") or data.get("hasError")),
            raw=dict(data),
        )

    @classmethod
    def _trace_from_detail(cls, trace_id: str, payload: Mapping[str, Any]) -> Trace:
        batches = cls._as_list(payload.get("batches") or payload.get("resourceSpans"))
        spans: list[TraceSpan] = []
        for batch in batches:
            batch_data = cls._as_mapping(batch)
            resource = cls._as_mapping(batch_data.get("resource"))
            resource_attributes = cls._attributes_to_dict(resource.get("attributes"))
            service = cls._optional_str(resource_attributes.get("service.name"))
            scope_spans = cls._as_list(
                batch_data.get("scopeSpans") or batch_data.get("instrumentationLibrarySpans"),
            )
            for scope_span in scope_spans:
                for span_payload in cls._as_list(cls._as_mapping(scope_span).get("spans")):
                    spans.append(cls._span_from_payload(span_payload, service))

        start_times = [span.start_time for span in spans if span.start_time is not None]
        durations = [span.duration_ms for span in spans if span.duration_ms is not None]
        return Trace(
            trace_id=trace_id,
            service=next((span.service for span in spans if span.service), None),
            name=spans[0].name if spans else None,
            start_time=min(start_times) if start_times else None,
            duration_ms=max(durations) if durations else None,
            has_error=any(span.status == "error" for span in spans),
            spans=spans,
            raw=dict(payload),
        )

    @classmethod
    def _span_from_payload(cls, value: Any, default_service: str | None) -> TraceSpan:
        data = cls._as_mapping(value)
        attributes = cls._attributes_to_dict(data.get("attributes"))
        status_data = cls._as_mapping(data.get("status"))
        status = cls._optional_str(status_data.get("code") or status_data.get("message"))
        duration_ms = cls._duration_ms(data.get("startTimeUnixNano"), data.get("endTimeUnixNano"))
        return TraceSpan(
            span_id=str(data.get("spanId") or data.get("spanID") or ""),
            parent_span_id=cls._optional_str(data.get("parentSpanId") or data.get("parentSpanID")),
            name=str(data.get("name") or "unknown"),
            service=cls._optional_str(attributes.get("service.name")) or default_service,
            start_time=cls._optional_nanos_datetime(data.get("startTimeUnixNano")),
            duration_ms=duration_ms,
            status=status.lower() if status else None,
            attributes=attributes,
        )

    @classmethod
    def _alert_from_payload(cls, value: Any) -> Alert:
        data = cls._as_mapping(value)
        labels = cls._string_dict(data.get("labels"))
        status_data = cls._as_mapping(data.get("status"))
        state = str(status_data.get("state") or data.get("status") or "firing")
        status: AlertStatus = "resolved" if state == "resolved" else "firing"
        return Alert(
            status=status,
            labels=labels,
            annotations=cls._string_dict(data.get("annotations")),
            starts_at=cls._optional_datetime(data.get("startsAt")),
            ends_at=cls._optional_datetime(data.get("endsAt")),
            service=labels.get("service") or labels.get("app"),
            raw=dict(data),
        )

    @staticmethod
    def _duration_ms(start_nanos: Any, end_nanos: Any) -> float | None:
        if start_nanos in (None, "") or end_nanos in (None, ""):
            return None
        duration_nanos = int(end_nanos) - int(start_nanos)
        if duration_nanos < 0:
            return None
        return duration_nanos / 1_000_000

    @staticmethod
    def _attributes_to_dict(value: Any) -> dict[str, Any]:
        attributes: dict[str, Any] = {}
        for item in GrafanaAdapter._as_list(value):
            data = GrafanaAdapter._as_mapping(item)
            key = data.get("key")
            if not key:
                continue
            attributes[str(key)] = GrafanaAdapter._attribute_value(data.get("value"))
        return attributes

    @staticmethod
    def _attribute_value(value: Any) -> Any:
        data = GrafanaAdapter._as_mapping(value)
        if not data:
            return value
        for field in ("stringValue", "intValue", "doubleValue", "boolValue", "arrayValue"):
            if field in data:
                return data[field]
        return data

    @staticmethod
    def _optional_float(value: Any) -> float | None:
        if value in (None, ""):
            return None
        return float(value)

    @staticmethod
    def _optional_str(value: Any) -> str | None:
        if value in (None, ""):
            return None
        return str(value)

    @staticmethod
    def _string_dict(value: Any) -> dict[str, str]:
        return {str(key): str(item) for key, item in GrafanaAdapter._as_mapping(value).items()}

    @staticmethod
    def _as_mapping(value: Any) -> Mapping[str, Any]:
        if isinstance(value, Mapping):
            return cast(Mapping[str, Any], value)
        return {}

    @staticmethod
    def _as_list(value: Any) -> list[Any]:
        if isinstance(value, list):
            return value
        return []
