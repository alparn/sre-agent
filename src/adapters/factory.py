"""Factory for constructing observability adapters from validated settings."""

from __future__ import annotations

from src.adapters.grafana import GrafanaAdapter
from src.adapters.interface import ObservabilityBackend
from src.config.schema import ObservabilityConfig, Settings


class ObservabilityAdapterError(Exception):
    """Raised when the configured observability backend cannot be constructed."""


def create_observability_backend(settings: Settings | ObservabilityConfig) -> ObservabilityBackend:
    """Create the configured observability backend adapter."""

    config = settings.observability if isinstance(settings, Settings) else settings

    match config.backend:
        case "grafana":
            if config.grafana is None:
                msg = "observability.grafana is required when backend is 'grafana'"
                raise ObservabilityAdapterError(msg)
            return GrafanaAdapter.from_config(config.grafana)
        case "datadog" | "elastic" | "honeycomb":
            msg = f"Observability backend '{config.backend}' is not implemented yet"
            raise ObservabilityAdapterError(msg)

    msg = f"Unsupported observability backend '{config.backend}'"
    raise ObservabilityAdapterError(msg)


__all__ = [
    "ObservabilityAdapterError",
    "create_observability_backend",
]
