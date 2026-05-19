# Configuration

SRE Agent uses YAML files for runtime behavior and environment variables for
secrets.

## Files

| File | Purpose |
|------|---------|
| `config/config.yaml` | Default local configuration |
| `config/demo-config.yaml` | Demo stack configuration |
| `config/litellm-config.yaml` | LiteLLM model aliases |
| `.env.example` | Safe environment variable template |

## Environment Variables

| Variable | Required | Description |
|----------|----------|-------------|
| `ANTHROPIC_API_KEY` | one LLM key required | Anthropic API key for LiteLLM |
| `OPENAI_API_KEY` | one LLM key required | OpenAI API key for LiteLLM |
| `COMPOSIO_API_KEY` | yes | External integrations through Composio |
| `GRAFANA_ADMIN_USER` | no | Local Grafana username |
| `GRAFANA_ADMIN_PASSWORD` | no | Local Grafana password |
| `GRAFANA_PORT` | no | Host port for Grafana |
| `SRE_AGENT_CONFIG_PATH` | no | Override config file path |

## Secrets

Do not commit `.env` or provider credentials. Use `.env.example` to document
required variables and load real values from a local `.env`, Docker secrets,
Kubernetes Secrets, or a cloud secret manager.

## Production Guidance

- Disable anonymous Grafana access outside local demos
- Use scoped service accounts for observability backends
- Require approval for every `act` tool until policies are validated
- Keep vault data on encrypted storage if it may contain incident details
