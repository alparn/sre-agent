# SRE AI Agent — Project Scope

> A self-hosted, platform-agnostic SRE AI Agent with human-readable memory, smart token compression, and universal observability integration.

---

## 1. Vision

An AI-powered SRE Agent that:

- Receives alerts and investigates incidents autonomously
- Builds deep institutional knowledge over time via an Obsidian-compatible Markdown vault
- Is **completely independent** of any specific observability platform (Datadog, Grafana, Elastic, etc.)
- Lets humans inspect, edit, and override everything the agent knows
- Uses tiered action permissions (read-only → auto-approved → human approval)
- Routes to different LLM models based on task complexity and customer constraints (cloud vs. on-prem)

---

## 2. Architecture Overview

```
╔═══════════════════════════════════════════════════════════════╗
║                      CUSTOMER INFRA                           ║
║                                                               ║
║  Services/Apps ──OTel SDK──► OTel Collector ──► Backend       ║
║                                                 (Datadog /    ║
║                                                  Grafana /    ║
║                                                  Elastic)     ║
╚═══════════════════════════════╦═══════════════════════════════╝
                                ║
╔═══════════════════════════════▼═══════════════════════════════╗
║                       SRE AGENT                               ║
║                                                               ║
║  ┌──────────────────────────────────────────────────────────┐ ║
║  │                  Agent Core Loop                         │ ║
║  │          OBSERVE → REASON → ACT → LEARN                 │ ║
║  └────────────────────────┬─────────────────────────────────┘ ║
║                           │                                   ║
║  ┌────────────────────────▼─────────────────────────────────┐ ║
║  │               Token Budget Manager                       │ ║
║  │        + Smart Compression Pipeline                      │ ║
║  └────────────────────────┬─────────────────────────────────┘ ║
║                           │                                   ║
║  ┌────────────────────────▼─────────────────────────────────┐ ║
║  │                LiteLLM Model Router                      │ ║
║  │     haiku (fast) → sonnet → opus → ollama (on-prem)      │ ║
║  └────────────────────────┬─────────────────────────────────┘ ║
║                           │                                   ║
║  ┌────────────┬───────────┴────────────┬──────────────────┐  ║
║  │  Composio  │    Own Tools           │  Obsidian Vault  │  ║
║  │  3rd Party │    (OTel Adapters,     │  (Memory)        │  ║
║  │  (Slack,   │     kubectl,           │                  │  ║
║  │  PagerDuty,│     Sandbox)           │                  │  ║
║  │  GitHub,   │                        │                  │  ║
║  │  Linear)   │                        │                  │  ║
║  └────────────┴────────────────────────┴──────────────────┘  ║
╚═══════════════════════════════════════════════════════════════╝
```

---

## 3. Tech Stack

| Component             | Technology                              | Reason                                      |
|-----------------------|-----------------------------------------|----------------------------------------------|
| Language              | Python 3.12+                            | LiteLLM/Composio native, AI ecosystem       |
| Framework             | FastAPI (webhook receiver, health API)  | Async, lightweight, typed                    |
| Agent Core            | Self-built (~500 LOC)                   | No framework lock-in, full control           |
| LLM Routing           | LiteLLM (native Python SDK + proxy)    | Unified API, fallbacks, cost tracking        |
| 3rd Party Integration | Composio                                | Auth, tool registry, 1000+ integrations      |
| Code Sandbox          | Composio Sandbox (or Docker + seccomp)  | Secure code execution                        |
| Memory / Knowledge    | Obsidian Vault (plain `.md` files)      | Human-readable, Git-tracked, editable        |
| Semantic Search       | sqlite-vec (embedded)                   | Lightweight, no infra overhead               |
| Observability Backend | Platform Adapter Layer (own)            | Platform-agnostic                            |
| Supported Backends    | Grafana/Loki/Prometheus/Tempo, Datadog, Elastic, Honeycomb | Via adapter pattern |
| OTel                  | OTel Collector + SDKs                   | Universal telemetry collection               |
| Async HTTP            | httpx                                   | Async HTTP client for all adapter calls      |
| Validation            | Pydantic v2                             | Config, tool params, API schemas             |
| Packaging             | Docker / docker-compose                 | Self-hosted deployment                       |
| Version Control       | Git (for vault + config)                | Full audit trail of agent + human edits      |
| Task Scheduling       | APScheduler                             | Discovery cron jobs, baseline recalc         |
| Dependency Mgmt       | uv                                      | Fast, modern Python package manager          |

---

## 4. Components — Detailed Specifications

### 4.1 Agent Core Loop

The agent runs a simple, explicit loop. No external agent framework (no LangGraph, no Mastra).

```python
# Pseudocode — the entire "framework"
class SREAgent:
    async def run(self, trigger: Trigger) -> IncidentReport:
        ctx = await self.build_context(trigger)  # Load vault, baselines

        for step in range(MAX_STEPS):
            # Compress context if approaching token limit
            ctx = await self.token_budget.compress(ctx)

            # LLM decides next action
            decision = await self.model_router.complete("reasoning", ctx.to_messages())

            if decision.type == "tool_call":
                result = await self.tool_registry.execute(decision.tool, decision.args)
                ctx.add_observation(result)

            elif decision.type == "needs_approval":
                approved = await self.approval_gate.request(decision.action)
                if not approved:
                    ctx.add_observation({"type": "approval_denied"})

            elif decision.type == "done":
                await self.vault.write_incident_note(ctx)
                return ctx.to_report()
```

**Requirements:**
- Max steps configurable (default: 50)
- Every step logged to vault
- Timeout per step (default: 60s for tool calls)
- Graceful degradation: if LLM is down, log and notify on-call

**Files to create:**
- `src/agent/core.py` — Main agent loop
- `src/agent/context.py` — Context builder and state management
- `src/agent/types.py` — Shared type definitions

---

### 4.2 Tool Registry

Central registry where all tools are registered. Tools follow a uniform interface and are exposed to the LLM as Anthropic-compatible tool definitions.

```python
from abc import ABC, abstractmethod
from pydantic import BaseModel
from typing import Literal, Any

class ToolResult(BaseModel):
    success: bool
    data: Any
    error: str | None = None

class Tool(ABC):
    name: str
    description: str
    parameters: dict                          # JSON Schema (Anthropic tool_use compatible)
    tier: Literal["readonly", "safe", "reversible", "destructive"]

    @abstractmethod
    async def execute(self, **kwargs) -> ToolResult: ...
```

**Action Tiers:**

| Tier          | Examples                              | Approval     |
|---------------|---------------------------------------|--------------|
| `readonly`    | get_logs, get_metrics, get_traces     | Never needed |
| `safe`        | silence_alert, notify_oncall          | Auto-approved |
| `reversible`  | restart_pod, scale_deployment         | 5min timeout then auto |
| `destructive` | rollback_deployment, kill_db_query, run custom scripts | Always manual |

**Files to create:**
- `src/tools/registry.py` — Tool registration, lookup, tier enforcement
- `src/tools/types.py` — Tool interface and result types

---

### 4.3 Tool Implementations

#### 4.3.1 Observe Tools (own, via Platform Adapter)

| Tool                | Description                                     | Tier     |
|---------------------|-------------------------------------------------|----------|
| `get_logs`          | Query logs by service, time, filter              | readonly |
| `get_metrics`       | Query metrics (PromQL-compatible query language)  | readonly |
| `get_traces`        | Query traces by service, traceId, error flag     | readonly |
| `get_alerts`        | List active/resolved alerts                      | readonly |
| `get_topology`      | Service dependency graph                         | readonly |
| `get_deployments`   | Recent deployments with timestamps               | readonly |

**Files to create:**
- `src/tools/observe/get_logs.py`
- `src/tools/observe/get_metrics.py`
- `src/tools/observe/get_traces.py`
- `src/tools/observe/get_alerts.py`
- `src/tools/observe/get_topology.py`
- `src/tools/observe/get_deployments.py`

#### 4.3.2 Diagnose Tools (own)

| Tool                  | Description                                        | Tier     |
|-----------------------|----------------------------------------------------|----------|
| `correlate_events`    | Cross-correlate logs + metrics + deploys in window  | readonly |
| `diff_metrics`        | Before/after comparison around a timestamp          | readonly |
| `find_anomalies`      | Detect anomalous patterns for a service             | readonly |
| `trace_bottleneck`    | Find slowest span in a trace                        | readonly |

**Files to create:**
- `src/tools/diagnose/correlate_events.py`
- `src/tools/diagnose/diff_metrics.py`
- `src/tools/diagnose/find_anomalies.py`
- `src/tools/diagnose/trace_bottleneck.py`

#### 4.3.3 Act Tools (own + Composio)

| Tool                  | Source    | Tier          |
|-----------------------|-----------|---------------|
| `restart_pod`         | own       | reversible    |
| `scale_deployment`    | own       | reversible    |
| `rollback_deployment` | own       | destructive   |
| `run_runbook`         | own       | reversible    |
| `run_code_sandbox`    | Composio  | destructive   |
| `db_show_locks`       | own       | readonly      |
| `db_kill_query`       | own       | destructive   |

**Files to create:**
- `src/tools/act/kubernetes.py` — restart, scale, rollback
- `src/tools/act/runbook_executor.py`
- `src/tools/act/database.py`
- `src/tools/act/sandbox.py` — Composio sandbox wrapper

#### 4.3.4 Notify Tools (via Composio)

| Tool                    | Source   | Tier |
|-------------------------|----------|------|
| `slack_send_message`    | Composio | safe |
| `slack_request_approval`| Composio | safe |
| `pagerduty_create_incident` | Composio | safe |
| `pagerduty_resolve`     | Composio | safe |
| `github_create_issue`   | Composio | safe |
| `linear_create_ticket`  | Composio | safe |

**Files to create:**
- `src/tools/notify/composio_adapter.py` — Wrapper that maps our tool interface to Composio

#### 4.3.5 Memory Tools (own)

| Tool                   | Description                                    | Tier     |
|------------------------|------------------------------------------------|----------|
| `vault_read`           | Read a note from the Obsidian vault            | readonly |
| `vault_write`          | Write/update a note in the vault               | safe     |
| `vault_search`         | Semantic search across vault notes             | readonly |
| `vault_list_links`     | Get all `[[links]]` from a note                | readonly |
| `recall_from_vault`    | Load evicted context back into working memory  | readonly |

**Files to create:**
- `src/tools/memory/vault_read.py`
- `src/tools/memory/vault_write.py`
- `src/tools/memory/vault_search.py`

---

### 4.4 Platform Adapter Layer

The agent **never** talks directly to Datadog, Grafana, Elastic, etc. It talks to a unified `ObservabilityBackend` interface. Adapters translate.

```python
from abc import ABC, abstractmethod
from datetime import datetime
from typing import Literal

class ObservabilityBackend(ABC):
    @abstractmethod
    async def get_logs(
        self, service: str, from_ts: datetime, to_ts: datetime,
        filter: str | None = None, limit: int = 100
    ) -> list[LogEntry]: ...

    @abstractmethod
    async def get_metrics(
        self, query: str, from_ts: datetime, to_ts: datetime,  # PromQL as lingua franca
        step: str = "60s"
    ) -> list[MetricSeries]: ...

    @abstractmethod
    async def get_traces(
        self, from_ts: datetime, to_ts: datetime,
        service: str | None = None, trace_id: str | None = None,
        has_error: bool | None = None
    ) -> list[Trace]: ...

    @abstractmethod
    async def get_alerts(
        self, status: Literal["firing", "resolved"] | None = None,
        service: str | None = None
    ) -> list[Alert]: ...

    @abstractmethod
    async def get_topology(self) -> list[ServiceNode]: ...

    @abstractmethod
    async def get_deployments(
        self, since: datetime, service: str | None = None
    ) -> list[Deployment]: ...
```

**Adapters to implement (MVP: Grafana only, others later):**

| Adapter           | Backends                                  | Priority |
|-------------------|-------------------------------------------|----------|
| `GrafanaAdapter`  | Loki (LogQL), Prometheus (PromQL), Tempo   | P0 — MVP |
| `DatadogAdapter`  | Datadog API v1/v2                          | P1       |
| `ElasticAdapter`  | OpenSearch / Elasticsearch                 | P2       |
| `HoneycombAdapter`| Honeycomb API                              | P3       |

Configuration selects the adapter:

```yaml
# config.yaml
observability:
  backend: grafana           # "grafana" | "datadog" | "elastic"
  grafana:
    loki_url: http://loki:3100
    prometheus_url: http://prometheus:9090
    tempo_url: http://tempo:3200
```

**Files to create:**
- `src/adapters/interface.py` — ObservabilityBackend interface + shared types
- `src/adapters/grafana.py` — Loki + Prometheus + Tempo adapter
- `src/adapters/factory.py` — Creates adapter from config

---

### 4.5 Obsidian Vault (Memory System)

Memory is **not a black box**. Every chunk the agent reasons over is a plain `.md` file in an Obsidian-compatible vault. Users can open it in Obsidian, browse, edit, link notes by hand — and the agent will see their edits.

Inspired by [Andrej Karpathy's obsidian-wiki workflow](https://x.com/karpathy/status/2039805659525644595).

#### 4.5.1 Vault Structure

```
vault/
├── _index.md                   ← Agent entrypoint
│
├── services/
│   ├── auth-service.md
│   ├── payment-service.md
│   └── api-gateway.md
│
├── infrastructure/
│   ├── topology.md             ← Service dependency graph
│   └── baselines.md            ← Metric baselines with seasonality
│
├── incidents/
│   ├── 2026-03-12-auth-outage.md
│   └── 2026-05-10-redis-spike.md
│
├── patterns/
│   ├── memory-leak-signals.md
│   ├── deployment-correlation.md
│   └── monday-morning-traffic.md
│
├── runbooks/
│   ├── pod-restart-procedure.md
│   └── db-failover.md
│
└── agent-notes/
    └── daily/
        └── 2026-05-17.md       ← Agent's daily observations
```

#### 4.5.2 Service Note Template

```markdown
# {service_name}

tags: [service, {language}, {criticality}]
last_updated: {date}
discovered_at: {date}
criticality: {low|medium|high|critical}

## Overview
{auto-generated description}

## Dependencies
- [[dependency-1]] → {relationship}
- [[dependency-2]] → {relationship}

## Baselines
| Metric       | p50   | p95   | p99   |
|--------------|-------|-------|-------|
| error_rate   |       |       |       |
| latency_ms   |       |       |       |
| rps          |       |       |       |

## Seasonality
- {patterns, e.g. "Monday 8-10 UTC: 1.8x normal traffic"}

## Known Patterns
- [[pattern-link]] — {description}

## Incidents
- [[incident-link]] — {one-line summary}

## Agent Notes
> {Agent's free-form observations, timestamped}
```

#### 4.5.3 Incident Note Template

```markdown
# {date}-{slug}

date: {ISO timestamp}
severity: {P0-P4}
duration: {minutes}
status: {active|resolved|postmortem}
affected_services: [{service-links}]

## Trigger
{What alert fired, from which source}

## Symptoms
- {symptom 1}
- {symptom 2}

## Timeline
- {HH:MM} — {event}
- {HH:MM} — Agent: {action taken}
- {HH:MM} — Human: {intervention if any}

## Root Cause
{description, links to relevant patterns}

## Resolution
{what fixed it}

## Agent Self-Evaluation
### What Agent got right
- {correct diagnosis/action}

### What Agent missed
- {missed signal, wrong hypothesis}
```

#### 4.5.4 Vault Read/Write

- Agent reads vault via filesystem (direct `fs.readFile`)
- Agent writes vault via filesystem (direct `fs.writeFile`)
- Semantic search via sqlite-vec: embed all `.md` files, re-index on file change (via fs watcher)
- `[[wikilinks]]` are resolved by scanning vault directory
- Git tracks all changes: agent commits with `author: sre-agent`, humans commit with their own identity
- Vault is a mounted volume in Docker

**Files to create:**
- `src/vault/reader.py` — Read notes, resolve links, load linked notes
- `src/vault/writer.py` — Write/update notes using templates
- `src/vault/search.py` — sqlite-vec embedding + search
- `src/vault/indexer.py` — Watch filesystem, re-index on changes
- `src/vault/templates/` — Markdown templates for each note type

---

### 4.6 Discovery System

On first run (Day 1), the agent performs automated discovery to bootstrap its vault with infrastructure knowledge.

#### 4.6.1 Discovery Phases

**Phase 1: Topology Discovery (~1-2 hours, automated)**

```
1. discover_services()
   → Query OTel/backend for all services seen in traces
   → Create vault/services/{name}.md for each

2. discover_infrastructure()
   → K8s namespaces, deployments, pods
   → Databases, queues, caches
   → Create vault/infrastructure/topology.md

3. discover_network_topology()
   → Service-to-service communication from traces
   → Who calls whom, critical paths
   → Update [[links]] in service notes

4. discover_alert_rules()
   → Existing alert rules and thresholds
   → Historical alert frequency

5. discover_runbooks()
   → Ingest from configured sources (Git repo, Notion, Confluence)
   → Create vault/runbooks/{name}.md
```

**Phase 2: Historical Learning (~4-8 hours, async background)**

```
1. Ingest 90 days of metrics from Prometheus/backend
   → Compute baselines (p50, p95, p99) per service
   → Detect seasonality patterns
   → Write to vault/services/{name}.md#Baselines

2. Ingest past incidents from Alertmanager/backend
   → Create vault/incidents/{date}-{slug}.md for each
   → Extract patterns → vault/patterns/{name}.md

3. Ingest deployment history from Git/CI
   → Correlate deploys with metric changes
   → Write deployment-correlation patterns

4. Build embeddings for all vault notes
   → sqlite-vec index for semantic search
```

#### 4.6.2 Continuous Discovery

Discovery is not one-time. Schedule these recurring tasks:

| Task                       | Frequency | Description                           |
|----------------------------|-----------|---------------------------------------|
| Baseline recalculation     | Daily     | Recompute p50/p95/p99 from last 7d    |
| New service detection      | Daily     | Check for services not yet in vault    |
| Topology diff              | Daily     | Detect changed dependencies            |
| Incident note creation     | Per event | After every incident                   |
| Agent self-evaluation      | Per event | After every incident resolution        |
| Pattern extraction         | Weekly    | Look for recurring incident patterns   |

**Files to create:**
- `src/discovery/topology.py` — Service and infra discovery
- `src/discovery/baselines.py` — Metric baseline calculation
- `src/discovery/history.py` — Historical incident ingestion
- `src/discovery/scheduler.py` — Recurring discovery tasks

---

### 4.7 Smart Token Compression

Long-running incidents (2+ hours) will exceed the LLM context window. The compression system manages this.

#### 4.7.1 Context Window Layout

```
Total Budget: ~100,000 tokens (safety margin under 128k/200k limit)

┌─────────────────────────────────────────────────────┐
│  PINNED (~5k tokens) — never compressed             │
│  • System prompt                                    │
│  • Incident summary                                 │
│  • Current hypothesis + confidence                  │
│  • Pending actions                                  │
│  • Decision log                                     │
├─────────────────────────────────────────────────────┤
│  TOOLS (~10k tokens) — tool definitions             │
├─────────────────────────────────────────────────────┤
│  HOT (~20k tokens) — last N steps, full detail      │
├─────────────────────────────────────────────────────┤
│  WARM (~15k tokens) — older steps, LLM-summarized   │
├─────────────────────────────────────────────────────┤
│  RESPONSE (~10k tokens) — reserved for LLM output   │
├─────────────────────────────────────────────────────┤
│  AVAILABLE (~40k tokens) — free for new observations │
└─────────────────────────────────────────────────────┘

COLD = evicted to vault, recallable via tool
```

#### 4.7.2 Compression Strategies (by content type)

| Content Type | Strategy | LLM needed? |
|---|---|---|
| Logs (duplicate lines) | Pattern deduplication: `847x "token validation failed" [09:23-09:24]` | No |
| Metrics (time series) | Downsample to trend + anomalies + min/max/p99 | No |
| kubectl output | Extract key fields only (status, restarts, memory, events) | No |
| Agent steps (old) | Progressive summarization: steps 1-5 → paragraph | Yes (Haiku) |
| Trace spans | Keep only critical path + erroring spans | No |

#### 4.7.3 Compression Pipeline

```
New tool result arrives
        │
        ▼
Always write full result to vault (permanent record)
        │
        ▼
Rule-based compress (free, instant)
        │
        ▼
Check token budget:
├── < 70% used  → keep in HOT (full detail)
├── < 85% used  → move oldest HOT → WARM (rule-based compress)
├── < 95% used  → WARM → LLM summary (Haiku, cheap)
└── > 95% used  → emergency evict to vault (COLD)
        │
        ▼
Agent can recall from vault via `recall_from_vault` tool
```

**Files to create:**
- `src/compression/budget_manager.py` — Token counting, threshold management
- `src/compression/rule_compressors.py` — Log dedup, metric downsample, kubectl extract
- `src/compression/llm_compressor.py` — Haiku-based summarization
- `src/compression/vault_eviction.py` — Write to vault, return reference

---

### 4.8 LiteLLM Model Router

All LLM calls go through LiteLLM. Never call any LLM provider directly.

#### 4.8.1 Model Routing Rules

| Task Type          | Model                          | Max Tokens | Reason             |
|--------------------|--------------------------------|------------|---------------------|
| `compression`      | `anthropic/claude-haiku-4-5`   | 500        | Cheap, fast         |
| `discovery_bulk`   | `anthropic/claude-haiku-4-5`   | 2000       | High volume         |
| `reasoning`        | `anthropic/claude-sonnet-4-20250514` | 4000 | Balance             |
| `critical_incident`| `anthropic/claude-opus-4-20250514`  | 8000  | Best reasoning      |
| `on_prem`          | `ollama/llama3` (or configured) | 4000      | No data leaves network |

#### 4.8.2 LiteLLM Proxy Config

```yaml
# litellm-config.yaml
model_list:
  - model_name: sre-fast
    litellm_params:
      model: anthropic/claude-haiku-4-5

  - model_name: sre-standard
    litellm_params:
      model: anthropic/claude-sonnet-4-20250514

  - model_name: sre-powerful
    litellm_params:
      model: anthropic/claude-opus-4-20250514
      fallbacks: [openai/gpt-4o]

  - model_name: sre-local
    litellm_params:
      model: ollama/llama3
      api_base: http://localhost:11434
```

#### 4.8.3 Severity Override

If incident severity is P0 or P1, **always** use `sre-powerful` regardless of task type.

**Files to create:**
- `src/llm/router.py` — Model selection logic, severity override
- `src/llm/client.py` — LiteLLM Python SDK wrapper (native `litellm.acompletion()`)
- `config/litellm-config.yaml` — LiteLLM proxy configuration (optional, for multi-service setups)

---

### 4.9 Approval Gate

Human-in-the-loop for dangerous actions.

```
Agent wants to execute action
        │
        ▼
Check action tier:
├── readonly    → execute immediately
├── safe        → execute immediately
├── reversible  → start 5min timer, notify Slack, auto-approve on timeout
└── destructive → notify Slack, block until human approves/denies
        │
        ▼
Approval sent via Composio → Slack (interactive message with Approve/Deny buttons)
```

Timeout behavior is configurable per-customer.

**Files to create:**
- `src/agent/approval_gate.py` — Tier check, Slack approval request, timeout logic

---

### 4.10 Composio Integration

Composio handles all 3rd-party integrations (OAuth, retries, rate limits).

**Used for:**
- Slack (notifications, approval requests)
- PagerDuty (incident creation, resolution)
- GitHub (issue creation for post-incident tickets)
- Linear / Jira (ticket creation)
- Bash Sandbox (secure code execution)

**Not used for** (we build these ourselves):
- Observability queries (Loki, Prometheus, Tempo, etc.)
- Kubernetes operations (kubectl via kubeconfig)
- Vault filesystem operations
- Database queries

**Files to create:**
- `src/integrations/composio.py` — Composio client setup, tool wrapping
- `src/integrations/composio_tools.py` — Individual Composio tool definitions matching our Tool interface

---

## 5. Folder Structure

```
sre-agent/
├── src/
│   ├── agent/
│   │   ├── core.py                  # Main agent loop
│   │   ├── context.py               # Context builder + state
│   │   ├── approval_gate.py         # Human-in-the-loop
│   │   └── types.py                 # Shared types
│   │
│   ├── tools/
│   │   ├── registry.py              # Tool registration + tier enforcement
│   │   ├── types.py                 # Tool interface
│   │   ├── observe/
│   │   │   ├── get_logs.py
│   │   │   ├── get_metrics.py
│   │   │   ├── get_traces.py
│   │   │   ├── get_alerts.py
│   │   │   ├── get_topology.py
│   │   │   └── get_deployments.py
│   │   ├── diagnose/
│   │   │   ├── correlate_events.py
│   │   │   ├── diff_metrics.py
│   │   │   ├── find_anomalies.py
│   │   │   └── trace_bottleneck.py
│   │   ├── act/
│   │   │   ├── kubernetes.py
│   │   │   ├── runbook_executor.py
│   │   │   ├── database.py
│   │   │   └── sandbox.py
│   │   ├── notify/
│   │   │   └── composio_adapter.py
│   │   └── memory/
│   │       ├── vault_read.py
│   │       ├── vault_write.py
│   │       └── vault_search.py
│   │
│   ├── adapters/
│   │   ├── interface.py             # ObservabilityBackend interface
│   │   ├── grafana.py               # Loki + Prometheus + Tempo
│   │   ├── datadog.py               # (P1)
│   │   ├── elastic.py               # (P2)
│   │   └── factory.py               # Creates adapter from config
│   │
│   ├── vault/
│   │   ├── reader.py                # Read notes, resolve [[links]]
│   │   ├── writer.py                # Write/update notes
│   │   ├── search.py                # sqlite-vec semantic search
│   │   ├── indexer.py               # Filesystem watcher + re-index
│   │   └── templates/
│   │       ├── service.md
│   │       ├── incident.md
│   │       ├── pattern.md
│   │       └── runbook.md
│   │
│   ├── discovery/
│   │   ├── topology.py              # Service + infra discovery
│   │   ├── baselines.py             # Metric baseline calculation
│   │   ├── history.py               # Historical incident ingestion
│   │   └── scheduler.py             # Recurring tasks
│   │
│   ├── compression/
│   │   ├── budget_manager.py        # Token counting + thresholds
│   │   ├── rule_compressors.py      # Log dedup, metric downsample
│   │   ├── llm_compressor.py        # Haiku summarization
│   │   └── vault_eviction.py        # Write cold context to vault
│   │
│   ├── llm/
│   │   ├── router.py                # Model selection logic
│   │   └── client.py                # LiteLLM HTTP wrapper
│   │
│   ├── integrations/
│   │   ├── composio.py              # Composio client setup
│   │   └── composio_tools.py        # Composio → Tool interface mapping
│   │
│   ├── config/
│   │   ├── schema.py                # Config validation (Pydantic)
│   │   └── defaults.py              # Default config values
│   │
│   └── main.py                     # Entrypoint (FastAPI app)
│
├── config/
│   ├── config.yaml                  # Main config
│   └── litellm-config.yaml          # LiteLLM proxy config
│
├── vault/                           # Obsidian vault (Git-tracked, Docker volume)
│   ├── _index.md
│   ├── services/
│   ├── infrastructure/
│   ├── incidents/
│   ├── patterns/
│   ├── runbooks/
│   └── agent-notes/
│
├── tests/
│   ├── test_agent_core.py
│   ├── test_adapters.py
│   └── test_compression.py
│
├── docker-compose.yaml              # Full stack (agent + LiteLLM + OTel + Grafana)
├── Dockerfile
├── pyproject.toml                   # uv / pip dependencies
└── README.md
```

---

## 6. Configuration

```yaml
# config.yaml
agent:
  name: "sre-agent"
  max_steps: 50
  step_timeout_seconds: 60
  default_severity: P3

observability:
  backend: grafana               # "grafana" | "datadog" | "elastic"
  grafana:
    loki_url: http://loki:3100
    prometheus_url: http://prometheus:9090
    tempo_url: http://tempo:3200
    alertmanager_url: http://alertmanager:9093

vault:
  path: ./vault
  git_auto_commit: true
  embedding_model: "all-MiniLM-L6-v2"   # for sqlite-vec

composio:
  api_key: ${COMPOSIO_API_KEY}
  tools:
    - SLACK
    - PAGERDUTY
    - GITHUB
    - LINEAR

llm:
  proxy_url: http://litellm:4000        # LiteLLM proxy
  default_model: sre-standard
  severity_override:
    P0: sre-powerful
    P1: sre-powerful

approval:
  channel: "#sre-agent-approvals"        # Slack channel
  reversible_timeout_seconds: 300        # 5 min
  destructive_timeout_seconds: 0         # never auto-approve

discovery:
  enabled: true
  initial_lookback_days: 90
  baseline_recalc_cron: "0 3 * * *"      # daily 3 AM
  topology_refresh_cron: "0 4 * * *"     # daily 4 AM
```

---

## 7. Docker Compose (Dev Stack)

```yaml
# docker-compose.yaml
services:
  # --- Observability Stack ---
  otel-collector:
    image: otel/opentelemetry-collector-contrib:latest
    ports: [4317:4317, 4318:4318]
    volumes: [./config/otel-collector.yaml:/etc/otel-collector.yaml]

  prometheus:
    image: prom/prometheus:latest
    ports: [9090:9090]

  loki:
    image: grafana/loki:latest
    ports: [3100:3100]

  tempo:
    image: grafana/tempo:latest
    ports: [3200:3200]

  alertmanager:
    image: prom/alertmanager:latest
    ports: [9093:9093]

  grafana:
    image: grafana/grafana:latest
    ports: [3000:3000]

  # --- Agent Stack ---
  litellm:
    image: ghcr.io/berriai/litellm:main-latest
    ports: [4000:4000]
    volumes: [./config/litellm-config.yaml:/app/config.yaml]
    environment:
      - ANTHROPIC_API_KEY=${ANTHROPIC_API_KEY}
      - OPENAI_API_KEY=${OPENAI_API_KEY}

  sre-agent:
    build: .
    depends_on: [litellm, loki, prometheus, tempo, alertmanager]
    volumes:
      - ./vault:/app/vault
      - ./config:/app/config
    environment:
      - COMPOSIO_API_KEY=${COMPOSIO_API_KEY}
```

---

## 8. Implementation Order (Phases)

### Phase 1 — Foundation (Week 1-2)
1. Project scaffolding (pyproject.toml, Dockerfile, docker-compose)
2. Config schema + loader (Pydantic validation)
3. Tool interface + registry
4. LiteLLM client + model router
5. Agent core loop (basic: trigger → reason → tool_call → done)

### Phase 2 — Observability + Vault (Week 3-4)
6. ObservabilityBackend interface
7. GrafanaAdapter (Loki + Prometheus + Tempo)
8. Observe tools (get_logs, get_metrics, get_traces, get_alerts)
9. Vault reader/writer with templates
10. Vault semantic search (sqlite-vec)

### Phase 3 — Discovery + Memory (Week 5-6)
11. Discovery: topology discovery
12. Discovery: baseline calculation
13. Discovery: historical incident ingestion
14. Discovery scheduler (cron)
15. Vault indexer (fs watcher)

### Phase 4 — Compression + Actions (Week 7-8)
16. Token budget manager
17. Rule-based compressors (logs, metrics, kubectl)
18. LLM compressor (Haiku)
19. Vault eviction + recall
20. Composio integration + notify tools
21. Approval gate (Slack interactive messages)

### Phase 5 — Act + Kubernetes (Week 9-10)
22. Kubernetes tools (restart, scale, rollback)
23. Database tools (show locks, kill query)
24. Sandbox tool (Composio)
25. Runbook executor
26. Diagnose tools (correlate, diff, anomaly)

### Phase 6 — Polish + Deploy (Week 11-12)
27. Docker compose full stack
28. README + setup documentation
29. Example vault with demo data
30. Integration tests (mock Grafana backend)
31. Alert webhook receiver (Alertmanager → Agent trigger)

---

## 9. Key Design Principles

1. **No black boxes.** Every piece of knowledge the agent has is a `.md` file you can read.
2. **No platform lock-in.** Adapter pattern for observability, LiteLLM for models, Composio for integrations.
3. **No agent framework.** The core loop is ~500 LOC we fully own and understand.
4. **Tiered trust.** Read is free, safe is auto, reversible has a timeout, destructive needs a human.
5. **Compression over truncation.** Never throw away context — compress it or move it to vault.
6. **Git tracks everything.** Agent edits and human edits have full audit trail.
7. **Day 1 useful.** Discovery phase bootstraps the vault so the agent isn't blind on first alert.

---

## 10. Out of Scope (for now)

- Web UI / Dashboard (use Obsidian + Grafana)
- Multi-agent orchestration (single agent first)
- Custom DSL for runbooks (use Markdown + code blocks)
- Billing / multi-tenancy (single-tenant self-hosted first)
- Mobile app
- SLO tracking / error budget management

---

## 11. Python Dependencies

```toml
# pyproject.toml
[project]
name = "sre-agent"
version = "0.1.0"
requires-python = ">=3.12"

dependencies = [
    # Core
    "fastapi>=0.115",
    "uvicorn>=0.32",
    "pydantic>=2.9",
    "pydantic-settings>=2.6",
    "httpx>=0.28",

    # LLM
    "litellm>=1.55",
    "anthropic>=0.40",
    "tiktoken>=0.8",

    # Integrations
    "composio-core>=0.7",

    # Memory / Vault
    "sqlite-vec>=0.1",
    "sentence-transformers>=3.3",
    "watchfiles>=1.0",

    # Scheduling
    "apscheduler>=3.10",

    # Utils
    "pyyaml>=6.0",
    "gitpython>=3.1",
    "structlog>=24.4",
    "rich>=13.9",
]

[dependency-groups]
dev = [
    "pytest>=8.3",
    "pytest-asyncio>=0.24",
    "respx>=0.22",              # httpx mocking
    "ruff>=0.8",
]
```
