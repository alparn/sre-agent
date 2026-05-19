"""Default configuration values for the SRE agent."""

from pathlib import Path
from typing import Any

DEFAULT_CONFIG_PATH = Path("config/config.yaml")

DEFAULT_CONFIG: dict[str, Any] = {
    "agent": {
        "name": "sre-agent",
        "max_steps": 50,
        "step_timeout_seconds": 60,
        "default_severity": "P3",
    },
    "observability": {
        "backend": "grafana",
        "grafana": {
            "loki_url": "http://loki:3100",
            "prometheus_url": "http://prometheus:9090",
            "tempo_url": "http://tempo:3200",
            "alertmanager_url": "http://alertmanager:9093",
        },
    },
    "vault": {
        "path": "./vault",
        "git_auto_commit": True,
        "embedding_model": "all-MiniLM-L6-v2",
    },
    "composio": {
        "api_key": "${COMPOSIO_API_KEY}",
        "tools": ["SLACK", "PAGERDUTY", "GITHUB", "LINEAR"],
    },
    "llm": {
        "proxy_url": "http://litellm:4000",
        "default_model": "sre-standard",
        "severity_override": {
            "P0": "sre-powerful",
            "P1": "sre-powerful",
        },
    },
    "approval": {
        "channel": "#sre-agent-approvals",
        "reversible_timeout_seconds": 300,
        "destructive_timeout_seconds": 0,
    },
    "discovery": {
        "enabled": True,
        "initial_lookback_days": 90,
        "baseline_recalc_cron": "0 3 * * *",
        "topology_refresh_cron": "0 4 * * *",
    },
}
