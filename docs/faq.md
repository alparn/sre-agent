# FAQ

## Is SRE Agent production-ready?

It is currently early-stage. Use it for local demos, controlled environments,
and read-only investigations first. Enable production-changing actions only
after approval policies and permissions are reviewed.

## Does it require a specific LLM provider?

No. SRE Agent routes models through LiteLLM, so it can use Anthropic, OpenAI,
Ollama, and other providers supported by LiteLLM.

## Does it send vault data to a hosted service?

No. Vault data is stored locally as Markdown. The configured LLM provider may
receive prompt context during reasoning, so do not include raw credentials or
unredacted sensitive data in prompts.

## Can I add Datadog or CloudWatch?

Yes. Add a new observability adapter under `src/adapters/` and register it in
the adapter factory.

## Why is `.env` ignored?

`.env` may contain API keys. Use `.env.example` for documentation and keep real
values local or in a secret manager.
