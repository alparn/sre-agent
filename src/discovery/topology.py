"""Automated topology discovery that writes service and infrastructure notes."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from src.adapters.interface import Alert, Deployment, ObservabilityBackend, ServiceNode, Trace
from src.vault.reader import VaultReader
from src.vault.writer import VaultWriter, slugify


class DiscoveryResult(BaseModel):
    """Summary of a discovery pass."""

    model_config = ConfigDict(extra="forbid")

    services_seen: int = Field(ge=0)
    service_notes_written: int = Field(ge=0)
    topology_note: str
    alert_rules_seen: int = Field(ge=0)
    deployments_seen: int = Field(ge=0)
    runbooks_seen: int = Field(ge=0)


class TopologyDiscovery:
    """Discovers services, dependencies, alerts, and deployment context."""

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

    async def run_once(self) -> DiscoveryResult:
        """Run all topology-oriented discovery phases once."""

        services = await self.discover_services()
        topology_path = await self.discover_infrastructure(services)
        await self.discover_network_topology(services)
        alerts = await self.discover_alert_rules(services)
        deployments = await self.discover_deployments(services)
        runbooks = await self.discover_runbooks()
        return DiscoveryResult(
            services_seen=len(services),
            service_notes_written=len(services),
            topology_note=topology_path,
            alert_rules_seen=len(alerts),
            deployments_seen=len(deployments),
            runbooks_seen=runbooks,
        )

    async def discover_services(self) -> list[ServiceNode]:
        """Discover services and create service notes for unknown services."""

        topology = await self.backend.get_topology()
        services_by_name = {node.service: node for node in topology}

        for service in self._service_names_from_alerts(await self.backend.get_alerts()):
            services_by_name.setdefault(service, ServiceNode(service=service))

        since = datetime.now(UTC) - timedelta(days=self.lookback_days)
        for deployment in await self.backend.get_deployments(since=since):
            services_by_name.setdefault(deployment.service, ServiceNode(service=deployment.service))

        services = sorted(services_by_name.values(), key=lambda node: node.service)
        for node in services:
            self._write_service_note(node)
        return services

    async def discover_infrastructure(self, services: list[ServiceNode] | None = None) -> str:
        """Write the infrastructure topology note from known service graph data."""

        services = services if services is not None else await self.backend.get_topology()
        alerts = await self.backend.get_alerts()
        since = datetime.now(UTC) - timedelta(days=self.lookback_days)
        deployments = await self.backend.get_deployments(since=since)
        content = self._topology_note(services, alerts, deployments)
        path = self.vault_writer.write_note(
            "infrastructure/topology.md",
            content,
            commit_message="Update discovered infrastructure topology",
        )
        return path.relative_to(self.vault_writer.root).as_posix()

    async def discover_network_topology(self, services: list[ServiceNode] | None = None) -> None:
        """Append dependency observations to service notes."""

        services = services if services is not None else await self.backend.get_topology()
        for node in services:
            if not node.dependencies:
                continue
            dependencies = "\n".join(
                f"- Calls [[services/{slugify(dependency)}|{dependency}]]"
                for dependency in sorted(set(node.dependencies))
            )
            self.vault_writer.append_to_section(
                f"services/{slugify(node.service)}.md",
                "## Dependencies",
                dependencies,
                commit_message=f"Update discovered dependencies for {node.service}",
            )

    async def discover_alert_rules(self, services: list[ServiceNode] | None = None) -> list[Alert]:
        """Capture current alert rules/frequency signal in the topology note."""

        service_names = {node.service for node in services or []}
        alerts = await self.backend.get_alerts()
        for alert in alerts:
            if alert.service:
                service_names.add(alert.service)

        for service in sorted(service_names):
            service_alerts = [alert for alert in alerts if alert.service == service]
            if not service_alerts:
                continue
            self.vault_writer.append_to_section(
                f"services/{slugify(service)}.md",
                "## Alert Rules",
                self._alert_rules_markdown(service_alerts),
                commit_message=f"Update discovered alerts for {service}",
            )
        return alerts

    async def discover_deployments(
        self,
        services: list[ServiceNode] | None = None,
    ) -> list[Deployment]:
        """Capture deployment history references for known services."""

        since = datetime.now(UTC) - timedelta(days=self.lookback_days)
        deployments = await self.backend.get_deployments(since=since)
        service_names = {node.service for node in services or []}
        for deployment in deployments:
            service_names.add(deployment.service)

        for service in sorted(service_names):
            service_deployments = [
                deployment for deployment in deployments if deployment.service == service
            ]
            if not service_deployments:
                continue
            self.vault_writer.append_to_section(
                f"services/{slugify(service)}.md",
                "## Deployments",
                self._deployments_markdown(service_deployments),
                commit_message=f"Update deployment history for {service}",
            )
        return deployments

    async def discover_runbooks(self) -> int:
        """Count existing runbooks so topology notes can link to human-authored procedures."""

        runbook_dir = self.vault_writer.root / "runbooks"
        runbook_count = len(list(runbook_dir.glob("*.md"))) if runbook_dir.exists() else 0
        self.vault_writer.append_to_section(
            "infrastructure/topology.md",
            "## Runbooks",
            f"- Existing runbooks indexed: {runbook_count}",
            commit_message="Update discovered runbook inventory",
        )
        return runbook_count

    async def discover_trace_services(self) -> list[str]:
        """Infer services from recent traces when the backend supports trace search."""

        to_ts = datetime.now(UTC)
        from_ts = to_ts - timedelta(days=min(self.lookback_days, 7))
        traces = await self.backend.get_traces(from_ts=from_ts, to_ts=to_ts)
        return sorted(self._service_names_from_traces(traces))

    def _write_service_note(self, node: ServiceNode) -> Path:
        existing = self.reader.resolve_note(f"services/{slugify(node.service)}.md")
        if existing is not None:
            return existing

        dependencies = [
            f"[[services/{slugify(dependency)}|{dependency}]]"
            for dependency in sorted(set(node.dependencies))
        ]
        return self.vault_writer.write_from_template(
            "service",
            node.service,
            {
                "service_name": node.service,
                "language": self._metadata_value(node.metadata, "language", "unknown"),
                "criticality": self._metadata_value(node.metadata, "criticality", "unknown"),
                "overview": "Discovered automatically from observability topology.",
                "dependencies": dependencies or ["No dependencies discovered yet."],
                "seasonality": "Not calculated yet.",
                "known_patterns": "No known patterns yet.",
                "incidents": "No incidents linked yet.",
                "agent_notes": f"Discovered at {datetime.now(UTC).isoformat()}.",
            },
            overwrite=False,
            commit_message=f"Create discovered service note {node.service}",
        )

    def _topology_note(
        self,
        services: list[ServiceNode],
        alerts: list[Alert],
        deployments: list[Deployment],
    ) -> str:
        generated_at = datetime.now(UTC).isoformat()
        service_lines = [
            f"- [[services/{slugify(node.service)}|{node.service}]]"
            + self._dependency_suffix(node.dependencies)
            for node in sorted(services, key=lambda item: item.service)
        ]
        alert_lines = [
            f"- {alert.labels.get('alertname', 'unnamed alert')} "
            f"({alert.status})"
            + self._service_link_suffix(alert.service)
            for alert in alerts
        ]
        deployment_lines = [
            f"- {deployment.deployed_at.isoformat()} "
            f"[[services/{slugify(deployment.service)}|{deployment.service}]]"
            + (f" {deployment.version}" if deployment.version else "")
            for deployment in deployments
        ]
        return "\n".join(
            [
                "# Infrastructure Topology",
                "",
                f"last_updated: {generated_at}",
                "",
                "## Services",
                *(service_lines or ["- No services discovered yet."]),
                "",
                "## Alert Rules",
                *(alert_lines or ["- No alerts discovered yet."]),
                "",
                "## Deployments",
                *(deployment_lines or ["- No deployments discovered yet."]),
                "",
            ],
        )

    @staticmethod
    def _dependency_suffix(dependencies: list[str]) -> str:
        if not dependencies:
            return ""
        linked = ", ".join(
            f"[[services/{slugify(dependency)}|{dependency}]]"
            for dependency in dependencies
        )
        return f" calls {linked}"

    @staticmethod
    def _service_link_suffix(service: str | None) -> str:
        if service is None:
            return ""
        return f" for [[services/{slugify(service)}|{service}]]"

    @staticmethod
    def _service_names_from_alerts(alerts: Iterable[Alert]) -> set[str]:
        services: set[str] = set()
        for alert in alerts:
            if alert.service:
                services.add(alert.service)
            for key in ("service", "app", "job"):
                value = alert.labels.get(key)
                if value:
                    services.add(value)
        return services

    @staticmethod
    def _service_names_from_traces(traces: Iterable[Trace]) -> set[str]:
        services: set[str] = set()
        for trace in traces:
            if trace.service:
                services.add(trace.service)
            for span in trace.spans:
                if span.service:
                    services.add(span.service)
        return services

    @staticmethod
    def _metadata_value(metadata: dict[str, Any], key: str, default: str) -> str:
        value = metadata.get(key, default)
        return str(value) if value is not None else default

    @staticmethod
    def _alert_rules_markdown(alerts: list[Alert]) -> str:
        lines: list[str] = []
        for alert in alerts:
            name = alert.labels.get("alertname", "unnamed alert")
            summary = alert.annotations.get("summary") or alert.annotations.get("description") or ""
            lines.append(f"- {name} ({alert.status})" + (f": {summary}" if summary else ""))
        return "\n".join(lines)

    @staticmethod
    def _deployments_markdown(deployments: list[Deployment]) -> str:
        return "\n".join(
            f"- {deployment.deployed_at.isoformat()}"
            + (f" {deployment.version}" if deployment.version else "")
            + (f" via {deployment.source}" if deployment.source else "")
            for deployment in sorted(deployments, key=lambda item: item.deployed_at, reverse=True)
        )
