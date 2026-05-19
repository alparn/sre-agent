"""APScheduler-backed recurring discovery jobs."""

from __future__ import annotations

import inspect
from typing import Any

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger

from src.adapters.interface import ObservabilityBackend
from src.config.schema import Settings
from src.discovery.baselines import BaselineDiscovery, ServiceBaseline
from src.discovery.history import HistoricalIncidentIngestion, IncidentIngestionResult
from src.discovery.topology import DiscoveryResult, TopologyDiscovery
from src.vault.indexer import VaultIndexer
from src.vault.search import VaultSearchIndex
from src.vault.writer import VaultWriter


class DiscoveryScheduler:
    """Coordinates one-time and recurring discovery workflows."""

    def __init__(
        self,
        topology: TopologyDiscovery,
        baselines: BaselineDiscovery,
        history: HistoricalIncidentIngestion,
        indexer: VaultIndexer,
        *,
        baseline_cron: str,
        topology_cron: str,
        scheduler: AsyncIOScheduler | None = None,
    ) -> None:
        self.topology = topology
        self.baselines = baselines
        self.history = history
        self.indexer = indexer
        self.baseline_cron = baseline_cron
        self.topology_cron = topology_cron
        self.scheduler = scheduler or AsyncIOScheduler(timezone="UTC")
        self._configured = False

    def configure_jobs(self) -> None:
        """Register recurring discovery jobs idempotently."""

        if self._configured:
            return
        self.scheduler.add_job(
            self.refresh_topology,
            CronTrigger.from_crontab(self.topology_cron, timezone="UTC"),
            id="discovery.topology_refresh",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self.recalculate_baselines,
            CronTrigger.from_crontab(self.baseline_cron, timezone="UTC"),
            id="discovery.baseline_recalc",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self.detect_new_services,
            CronTrigger.from_crontab(self.topology_cron, timezone="UTC"),
            id="discovery.new_service_detection",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self.scheduler.add_job(
            self.rebuild_vault_index,
            CronTrigger.from_crontab(self.baseline_cron, timezone="UTC"),
            id="discovery.vault_index_rebuild",
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        self._configured = True

    def start(self) -> None:
        """Start recurring jobs if they are not already running."""

        self.configure_jobs()
        if not self.scheduler.running:
            self.scheduler.start()

    def shutdown(self, *, wait: bool = False) -> None:
        """Stop recurring jobs."""

        if self.scheduler.running:
            self.scheduler.shutdown(wait=wait)

    async def bootstrap(self) -> dict[str, Any]:
        """Run Day-1 discovery tasks once in dependency order."""

        topology_result = await self.refresh_topology()
        baseline_result = await self.recalculate_baselines(
            lookback_days=self.baselines.lookback_days,
        )
        history_result = await self.ingest_history()
        indexed_notes = await self.rebuild_vault_index()
        return {
            "topology": topology_result.model_dump(mode="json"),
            "baselines": [baseline.model_dump(mode="json") for baseline in baseline_result],
            "history": history_result.model_dump(mode="json"),
            "indexed_notes": indexed_notes,
        }

    async def refresh_topology(self) -> DiscoveryResult:
        """Refresh service topology and infrastructure notes."""

        return await self.topology.run_once()

    async def detect_new_services(self) -> DiscoveryResult:
        """Run the service discovery portion used by the daily new-service job."""

        services = await self.topology.discover_services()
        topology_note = await self.topology.discover_infrastructure(services)
        return DiscoveryResult(
            services_seen=len(services),
            service_notes_written=len(services),
            topology_note=topology_note,
            alert_rules_seen=0,
            deployments_seen=0,
            runbooks_seen=0,
        )

    async def recalculate_baselines(
        self,
        *,
        lookback_days: int | None = None,
    ) -> list[ServiceBaseline]:
        """Recalculate baselines using the scheduler default or an override."""

        if lookback_days is None or lookback_days == self.baselines.lookback_days:
            return await self.baselines.recalculate()

        temporary = BaselineDiscovery(
            self.baselines.backend,
            self.baselines.vault_writer,
            lookback_days=lookback_days,
            step=self.baselines.step,
            metric_queries=self.baselines.metric_queries,
        )
        return await temporary.recalculate()

    async def ingest_history(self) -> IncidentIngestionResult:
        """Ingest currently available alert history into incident notes."""

        return await self.history.ingest()

    async def rebuild_vault_index(self) -> int:
        """Rebuild the semantic vault index."""

        return await self.indexer.reindex_once()


def create_discovery_scheduler(
    settings: Settings,
    backend: ObservabilityBackend,
    *,
    scheduler: AsyncIOScheduler | None = None,
) -> DiscoveryScheduler:
    """Build a DiscoveryScheduler from app settings and runtime dependencies."""

    vault_writer = VaultWriter(
        settings.vault.path,
        git_auto_commit=settings.vault.git_auto_commit,
    )
    search_index = VaultSearchIndex(
        settings.vault.path,
        embedding_model=settings.vault.embedding_model,
    )
    indexer = VaultIndexer(search_index)
    topology = TopologyDiscovery(
        backend,
        vault_writer,
        lookback_days=settings.discovery.initial_lookback_days,
    )
    baselines = BaselineDiscovery(
        backend,
        vault_writer,
        lookback_days=7,
    )
    history = HistoricalIncidentIngestion(
        backend,
        vault_writer,
        lookback_days=settings.discovery.initial_lookback_days,
    )
    return DiscoveryScheduler(
        topology,
        baselines,
        history,
        indexer,
        baseline_cron=settings.discovery.baseline_recalc_cron,
        topology_cron=settings.discovery.topology_refresh_cron,
        scheduler=scheduler,
    )


async def maybe_await(value: Any) -> Any:
    """Await a value only when it is awaitable."""

    if inspect.isawaitable(value):
        return await value
    return value
