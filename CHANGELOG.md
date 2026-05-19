# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- Open-source repository metadata and contribution guidelines
- Apache-2.0 license
- Security policy and responsible disclosure process
- GitHub issue and pull request templates
- CI, release, and security workflow definitions
- `.env.example` with safe placeholders

## [0.1.0] - 2026-05-19

### Added

- FastAPI webhook entrypoints for generic alerts and Alertmanager payloads
- Explicit `OBSERVE -> REASON -> ACT -> LEARN` agent loop
- LiteLLM-based model routing
- Grafana-stack observability adapter for Prometheus, Loki, and Tempo
- Tool registry for observe, diagnose, act, memory, and notify tools
- Approval gate for risky remediation actions
- Markdown vault with incident, pattern, service, and runbook templates
- Token budget management and compression pipeline
- Discovery scheduler for topology and baseline updates
- Local Docker Compose observability stack
- Demo service and scripted incident trigger
- Unit tests for core agent behavior, tools, adapters, compression, and discovery
