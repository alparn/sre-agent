# Runbooks

Runbooks are repeatable operational procedures that the agent can recommend or
execute behind an approval gate.

## Runbook Format

Runbooks live in the vault as Markdown files. A good runbook includes:

- Purpose
- Preconditions
- Required permissions
- Exact commands or tool calls
- Rollback procedure
- Verification steps
- Known failure modes

## Safety Checklist

- Commands are idempotent where possible
- Destructive actions are clearly labeled
- Verification does not rely only on successful command exit codes
- Rollback steps are tested
- Secrets are referenced by name, not embedded

## Example

```markdown
# Restart API Pods

## Preconditions

- Error rate is elevated for `api`
- The deployment is healthy except for stuck pods

## Action

Request approval to restart pods matching `app=api`.

## Verification

- Prometheus 5xx rate decreases
- Loki stops showing repeated startup failures
- Kubernetes deployment returns to ready state
```
