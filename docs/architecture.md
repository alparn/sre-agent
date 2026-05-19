# Architecture

SRE Agent is a self-hosted incident investigation service built around a small,
auditable loop instead of a hidden agent framework.

```mermaid
flowchart TB
    Webhook[Webhook / Alertmanager] --> API[FastAPI API]
    API --> Agent[SRE Agent Core]
    Agent --> Observe[Observe Tools]
    Agent --> Diagnose[Diagnose Tools]
    Agent --> Approval[Approval Gate]
    Approval --> Act[Act Tools]
    Agent --> Memory[Memory Tools]
    Memory --> Vault[Markdown Vault]
    Agent --> LLM[LiteLLM Router]

    Observe --> Prometheus[Prometheus]
    Observe --> Loki[Loki]
    Observe --> Tempo[Tempo]
    Act --> Kubernetes[Kubernetes]
    Act --> Database[Database]
    Act --> Runbooks[Runbooks]
```

## Loop

The agent loop is explicit:

1. `OBSERVE`: collect evidence from observability systems
2. `REASON`: decide the next tool call or final answer
3. `ACT`: execute safe actions or request approval for risky actions
4. `LEARN`: write durable knowledge to the Markdown vault

## Design Principles

- Transparent state machine over opaque framework behavior
- Typed tools with predictable inputs and outputs
- Adapter pattern for observability backends
- Local-first memory in plain Markdown
- Human approval for destructive actions
- Environment-based secret loading

## Main Packages

| Package | Purpose |
|---------|---------|
| `src/agent` | Agent loop, context, approval gate |
| `src/adapters` | Observability backend interfaces |
| `src/tools` | Observe, diagnose, act, memory, notify tools |
| `src/vault` | Markdown vault read/write/search |
| `src/compression` | Token budget and summarization |
| `src/discovery` | Topology and baseline discovery |
| `src/integrations` | External services via Composio |
