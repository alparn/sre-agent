# Approval Gates

Approval gates prevent the agent from making risky production changes without a
human decision.

## Action Tiers

| Tier | Examples | Default |
|------|----------|---------|
| Read-only | Query metrics, search logs, read vault | Auto-approved |
| Low-risk | Write incident notes, notify Slack | Auto-approved |
| Production-changing | Restart pod, scale deployment | Human approval |
| Destructive | Kill database query, rollback deployment | Human approval |

## Recommended Production Policy

Start conservative:

```yaml
approval:
  require_human_for:
    - restart_pod
    - scale_deployment
    - rollback_deployment
    - db_kill_query
    - run_runbook
```

Then relax policies only after reviewing audit logs and runbook safety.

## Auditability

Approval decisions should be included in incident summaries and postmortems so
operators can reconstruct what the agent proposed and what humans approved.
