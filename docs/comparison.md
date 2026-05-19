# Comparison

This page compares SRE Agent with adjacent open-source and vendor-backed
incident investigation tools.

| Capability | SRE Agent | HolmesGPT | Microsoft SRE Agent | Lucas |
|------------|-----------|-----------|---------------------|-------|
| Self-hosted | Yes | Yes | Partial | Yes |
| Local Markdown memory | Yes | No | No | No |
| Explicit approval gates | Yes | Partial | Yes | Partial |
| LiteLLM model routing | Yes | No | No | No |
| Grafana stack demo | Yes | Yes | No | Partial |
| Extensible observability adapters | Yes | Yes | Partial | Partial |
| Obsidian-compatible knowledge base | Yes | No | No | No |

## When to Use SRE Agent

Use SRE Agent when you want:

- A transparent agent loop
- Self-hosted incident automation
- Grafana stack support
- Local Markdown memory
- Human approval before remediation

## When Not to Use SRE Agent

Do not use SRE Agent as the first line of defense for production remediation
without reviewing approval policies, tool permissions, and runbooks.
