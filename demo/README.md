# Local End-to-End Demo

This demo runs the SRE agent against a fault-injectable FastAPI service named
`api`. The service emits:

- Prometheus metrics from `/metrics`
- Loki log events through `/loki/api/v1/push`
- OTLP traces through the OpenTelemetry Collector
- Alertmanager-compatible incidents through the agent's `/webhook/alertmanager`

## Start

From the repository root:

```bash
ANTHROPIC_API_KEY=... \
COMPOSIO_API_KEY=demo-key \
docker compose -f docker-compose.yaml -f demo/docker-compose.demo.yaml up --build
```

Useful URLs:

- SRE agent: http://localhost:8000/health
- Demo service: http://localhost:8001/health
- Prometheus: http://localhost:9090
- Alertmanager: http://localhost:9093
- Grafana: http://localhost:3001

## Run an Incident

In another terminal:

```bash
uv run python scripts/run_demo_incident.py
```

The runner resets the demo service, enables failures on `/checkout`, generates
failing traffic, sends an Alertmanager-shaped webhook to the agent, prints the
returned `IncidentReport`, and resets the demo service again.

## Manual Fault Injection

Enable errors:

```bash
curl -X POST http://localhost:8001/admin/failure-mode \
  -H 'content-type: application/json' \
  -d '{"enabled":true,"error_status":500,"latency_ms":250,"message":"token validation failed"}'
```

Generate traffic:

```bash
for i in $(seq 1 20); do curl -s -o /dev/null -w "%{http_code}\n" http://localhost:8001/checkout; done
```

Reset:

```bash
curl -X POST http://localhost:8001/admin/reset
```

Prometheus also evaluates `DemoApiHighErrorRate` from `config/demo-alerts.yaml`
and Alertmanager forwards firing alerts to the SRE agent.
