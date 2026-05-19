"""Historical incident ingestion from alerting backends into the vault."""

from __future__ import annotations

from collections import Counter
from datetime import UTC, datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from src.adapters.interface import Alert, ObservabilityBackend
from src.config.schema import Severity
from src.vault.reader import VaultReader
from src.vault.writer import VaultWriter, slugify


class IncidentIngestionResult(BaseModel):
    """Summary of an incident history ingestion pass."""

    model_config = ConfigDict(extra="forbid")

    alerts_seen: int = Field(ge=0)
    incident_notes_written: int = Field(ge=0)
    patterns_written: int = Field(ge=0)


class HistoricalIncidentIngestion:
    """Turns alert history into incident and recurring-pattern notes."""

    def __init__(
        self,
        backend: ObservabilityBackend,
        vault_writer: VaultWriter,
        *,
        lookback_days: int = 90,
    ) -> None:
        if lookback_days <= 0:
            msg = "lookback_days must be greater than 0"
            raise ValueError(msg)
        self.backend = backend
        self.vault_writer = vault_writer
        self.lookback_days = lookback_days
        self.reader = VaultReader(vault_writer.root)

    async def ingest(self) -> IncidentIngestionResult:
        """Ingest available alerts into incident notes and pattern notes."""

        alerts = await self._load_recent_alerts()
        incident_paths = [self._write_incident_note(alert) for alert in alerts]
        patterns_written = self._write_pattern_notes(alerts, incident_paths)
        return IncidentIngestionResult(
            alerts_seen=len(alerts),
            incident_notes_written=len(incident_paths),
            patterns_written=patterns_written,
        )

    async def _load_recent_alerts(self) -> list[Alert]:
        since = datetime.now(UTC) - timedelta(days=self.lookback_days)
        alerts = await self.backend.get_alerts()
        recent: list[Alert] = []
        for alert in alerts:
            starts_at = alert.starts_at or datetime.now(UTC)
            if starts_at >= since:
                recent.append(alert)
        return sorted(recent, key=lambda item: item.starts_at or datetime.now(UTC))

    def _write_incident_note(self, alert: Alert) -> str:
        started = alert.starts_at or datetime.now(UTC)
        alert_name = alert.labels.get("alertname", "alert")
        service = self._service_for(alert)
        slug = slugify(f"{started.date().isoformat()}-{service or 'unknown'}-{alert_name}")
        existing = self.reader.resolve_note(f"incidents/{slug}.md")
        if existing is not None:
            return existing.relative_to(self.vault_writer.root).as_posix()

        duration = self._duration_text(alert)
        path = self.vault_writer.write_from_template(
            "incident",
            f"{started.date().isoformat()}-{alert_name}",
            {
                "slug": slug,
                "severity": self._severity_for(alert),
                "duration": duration,
                "status": alert.status,
                "affected_services": [service] if service else ["unknown"],
                "trigger": self._trigger_text(alert),
                "symptoms": self._symptoms_text(alert),
                "timeline": self._timeline_text(alert),
                "root_cause": "Unknown during historical ingestion.",
                "resolution": "Unknown during historical ingestion.",
                "agent_got_right": "Historical note created from alert history.",
                "agent_missed": "Root cause and remediation require human review.",
            },
            overwrite=False,
            commit_message=f"Ingest historical incident {slug}",
        )
        return path.relative_to(self.vault_writer.root).as_posix()

    def _write_pattern_notes(self, alerts: list[Alert], incident_paths: list[str]) -> int:
        if not alerts:
            return 0

        grouped = Counter(self._pattern_key(alert) for alert in alerts)
        written = 0
        for pattern_key, count in grouped.items():
            if count < 2:
                continue
            slug = slugify(pattern_key)
            related_alerts = [alert for alert in alerts if self._pattern_key(alert) == pattern_key]
            related_incidents = [
                f"[[{path.removesuffix('.md')}]]"
                for alert, path in zip(alerts, incident_paths, strict=True)
                if self._pattern_key(alert) == pattern_key
            ]
            existing = self.reader.resolve_note(f"patterns/{slug}.md")
            if existing is None:
                self.vault_writer.write_from_template(
                    "pattern",
                    pattern_key,
                    {
                        "slug": slug,
                        "pattern_name": pattern_key,
                        "signal": self._pattern_signal(related_alerts),
                        "typical_causes": "Unknown. Review linked incidents to classify causes.",
                        "confirmation_queries": self._confirmation_queries(related_alerts),
                        "remediation": "No automated remediation documented yet.",
                        "related_services": self._related_services(related_alerts),
                        "related_incidents": related_incidents,
                    },
                    overwrite=False,
                    commit_message=f"Create discovered incident pattern {pattern_key}",
                )
                written += 1
            else:
                self.vault_writer.append_to_section(
                    f"patterns/{slug}.md",
                    "## Related Incidents",
                    "\n".join(f"- {incident}" for incident in related_incidents),
                    commit_message=f"Update discovered incident pattern {pattern_key}",
                )
        return written

    @staticmethod
    def _service_for(alert: Alert) -> str | None:
        return alert.service or alert.labels.get("service") or alert.labels.get("app")

    @staticmethod
    def _severity_for(alert: Alert) -> Severity:
        raw = (
            alert.labels.get("severity")
            or alert.labels.get("priority")
            or alert.labels.get("pagerduty_severity")
            or ""
        ).upper()
        if raw in {"CRITICAL", "SEV0", "SEV1", "P0"}:
            return "P0"
        if raw in {"HIGH", "SEV2", "P1"}:
            return "P1"
        if raw in {"MEDIUM", "SEV3", "P2"}:
            return "P2"
        if raw in {"LOW", "SEV4", "P4"}:
            return "P4"
        return "P3"

    @staticmethod
    def _duration_text(alert: Alert) -> str:
        if alert.starts_at is None:
            return "unknown"
        end = alert.ends_at or datetime.now(UTC)
        seconds = max(0, int((end - alert.starts_at).total_seconds()))
        minutes = seconds // 60
        return f"{minutes}m"

    @staticmethod
    def _trigger_text(alert: Alert) -> str:
        name = alert.labels.get("alertname", "Unnamed alert")
        summary = alert.annotations.get("summary") or alert.annotations.get("description")
        return name if not summary else f"{name}: {summary}"

    @staticmethod
    def _symptoms_text(alert: Alert) -> str:
        symptoms = [
            f"- Status: {alert.status}",
            f"- Labels: {alert.labels}",
        ]
        if alert.annotations:
            symptoms.append(f"- Annotations: {alert.annotations}")
        return "\n".join(symptoms)

    @staticmethod
    def _timeline_text(alert: Alert) -> str:
        lines: list[str] = []
        if alert.starts_at:
            lines.append(f"- {alert.starts_at.isoformat()} alert started")
        if alert.ends_at:
            lines.append(f"- {alert.ends_at.isoformat()} alert resolved")
        return "\n".join(lines or ["- Timeline unavailable from alert payload."])

    @staticmethod
    def _pattern_key(alert: Alert) -> str:
        service = HistoricalIncidentIngestion._service_for(alert) or "unknown-service"
        alert_name = alert.labels.get("alertname", "unnamed-alert")
        return f"{service}-{alert_name}"

    @staticmethod
    def _pattern_signal(alerts: list[Alert]) -> str:
        alert_name = alerts[0].labels.get("alertname", "unnamed alert")
        return f"{len(alerts)} occurrences of {alert_name} in the ingestion window."

    @staticmethod
    def _related_services(alerts: list[Alert]) -> list[str]:
        return sorted(
            service
            for alert in alerts
            if (service := HistoricalIncidentIngestion._service_for(alert))
        )

    @staticmethod
    def _confirmation_queries(alerts: list[Alert]) -> list[str]:
        service = HistoricalIncidentIngestion._service_for(alerts[0]) if alerts else None
        if service is None:
            return ["Check current alerts and correlated logs for this alert name."]
        return [
            f'get_alerts(service="{service}")',
            f'get_logs(service="{service}", filter="error")',
            f'get_metrics(query="sum(rate(http_requests_total{{service=\\"{service}\\"}}[5m]))")',
        ]
