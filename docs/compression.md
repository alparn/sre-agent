# Compression

Incident investigations can exceed the model context window. SRE Agent uses a
token budget pipeline to preserve useful evidence while keeping prompts bounded.

## Strategy

1. Prefer structured evidence over raw logs
2. Apply deterministic rule-based compression first
3. Use LLM summarization only when needed
4. Evict low-value vault context last

## What Should Survive Compression

- Alert name, severity, and affected service
- Timeline of deployments and failures
- Metric deltas and anomaly windows
- Trace bottlenecks
- Candidate root cause
- Actions already taken
- Approval decisions

## What Can Be Dropped

- Repeated log lines
- Duplicate stack traces
- Empty query results
- Long unchanged configuration blocks
- Low-confidence unrelated observations
