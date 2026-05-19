"""Typed configuration schema and YAML loading helpers."""

import os
import re
from collections.abc import Mapping
from copy import deepcopy
from pathlib import Path
from typing import Any, Literal, cast

import yaml
from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, ValidationInfo, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from src.config.defaults import DEFAULT_CONFIG, DEFAULT_CONFIG_PATH

Severity = Literal["P0", "P1", "P2", "P3", "P4"]
ObservabilityBackend = Literal["grafana", "datadog", "elastic", "honeycomb"]
ComposioTool = Literal["SLACK", "PAGERDUTY", "GITHUB", "LINEAR"]
ENV_PATTERN = re.compile(r"\$\{([A-Z0-9_]+)\}")


class StrictConfigModel(BaseModel):
    """Base model that rejects unknown config keys."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class AgentConfig(StrictConfigModel):
    name: str = Field(min_length=1)
    max_steps: int = Field(gt=0)
    step_timeout_seconds: int = Field(gt=0)
    default_severity: Severity


class GrafanaConfig(StrictConfigModel):
    loki_url: AnyHttpUrl
    prometheus_url: AnyHttpUrl
    tempo_url: AnyHttpUrl
    alertmanager_url: AnyHttpUrl


class ObservabilityConfig(StrictConfigModel):
    backend: ObservabilityBackend
    grafana: GrafanaConfig | None = None

    @field_validator("grafana")
    @classmethod
    def validate_grafana_config(
        cls,
        grafana: GrafanaConfig | None,
        info: ValidationInfo,
    ) -> GrafanaConfig | None:
        if info.data.get("backend") == "grafana" and grafana is None:
            msg = "observability.grafana is required when backend is 'grafana'"
            raise ValueError(msg)
        return grafana


class VaultConfig(StrictConfigModel):
    path: Path
    git_auto_commit: bool
    embedding_model: str = Field(min_length=1)


class ComposioConfig(StrictConfigModel):
    api_key: str = Field(min_length=1)
    tools: list[ComposioTool] = Field(default_factory=list)

    @field_validator("api_key")
    @classmethod
    def validate_api_key(cls, api_key: str) -> str:
        if api_key.startswith("${") and api_key.endswith("}"):
            msg = f"Environment variable {api_key} is not set"
            raise ValueError(msg)
        return api_key


class LLMConfig(StrictConfigModel):
    proxy_url: AnyHttpUrl
    default_model: str = Field(min_length=1)
    severity_override: dict[Severity, str] = Field(default_factory=dict)

    @field_validator("severity_override")
    @classmethod
    def validate_override_models(
        cls,
        severity_override: dict[Severity, str],
    ) -> dict[Severity, str]:
        empty_keys = [severity for severity, model in severity_override.items() if not model]
        if empty_keys:
            msg = f"LLM severity overrides must not be empty: {', '.join(empty_keys)}"
            raise ValueError(msg)
        return severity_override


class ApprovalConfig(StrictConfigModel):
    channel: str = Field(min_length=1)
    reversible_timeout_seconds: int = Field(ge=0)
    destructive_timeout_seconds: int = Field(ge=0)


class DiscoveryConfig(StrictConfigModel):
    enabled: bool
    initial_lookback_days: int = Field(gt=0)
    baseline_recalc_cron: str
    topology_refresh_cron: str

    @field_validator("baseline_recalc_cron", "topology_refresh_cron")
    @classmethod
    def validate_cron_expression(cls, cron_expression: str) -> str:
        if len(cron_expression.split()) != 5:
            msg = "Cron expressions must use five fields: minute hour day month weekday"
            raise ValueError(msg)
        return cron_expression


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_nested_delimiter="__",
        env_prefix="SRE_AGENT_",
        extra="forbid",
        validate_assignment=True,
    )

    agent: AgentConfig
    observability: ObservabilityConfig
    vault: VaultConfig
    composio: ComposioConfig
    llm: LLMConfig
    approval: ApprovalConfig
    discovery: DiscoveryConfig


def deep_merge(base: Mapping[str, Any], override: Mapping[str, Any]) -> dict[str, Any]:
    """Merge user YAML over defaults while preserving nested sections."""

    merged = deepcopy(dict(base))
    for key, value in override.items():
        base_value = merged.get(key)
        if isinstance(base_value, Mapping) and isinstance(value, Mapping):
            merged[key] = deep_merge(base_value, value)
        else:
            merged[key] = value
    return merged


def resolve_env_placeholders[T](value: T) -> T:
    """Resolve ${ENV_VAR} placeholders in loaded config values."""

    if isinstance(value, str):
        resolved = ENV_PATTERN.sub(lambda match: os.getenv(match.group(1), match.group(0)), value)
        return cast(T, resolved)
    if isinstance(value, list):
        return cast(T, [resolve_env_placeholders(item) for item in value])
    if isinstance(value, dict):
        return cast(
            T,
            {key: resolve_env_placeholders(item) for key, item in value.items()},
        )
    return value


def load_config(path: str | Path = DEFAULT_CONFIG_PATH) -> Settings:
    """Load config YAML, apply defaults, resolve env placeholders, and validate it."""

    config_path = Path(path)
    if config_path.exists():
        with config_path.open(encoding="utf-8") as config_file:
            raw_config = yaml.safe_load(config_file) or {}
    else:
        raw_config = {}

    if not isinstance(raw_config, Mapping):
        msg = f"Config file {config_path} must contain a YAML mapping"
        raise ValueError(msg)

    config = resolve_env_placeholders(deep_merge(DEFAULT_CONFIG, raw_config))
    return Settings.model_validate(config)
