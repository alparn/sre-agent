# Observability Adapters

Adapters isolate SRE Agent from a specific observability vendor. The current
implementation targets the Grafana stack: Prometheus, Loki, Tempo, and
Alertmanager.

## Supported

| Signal | Backend |
|--------|---------|
| Metrics | Prometheus |
| Logs | Loki |
| Traces | Tempo |
| Alerts | Alertmanager |

## Planned

- Datadog
- AWS CloudWatch
- Elastic
- Splunk
- Jaeger

## Adding an Adapter

1. Implement the adapter interface in `src/adapters/interface.py`
2. Register the adapter in `src/adapters/factory.py`
3. Add configuration fields in `src/config/schema.py`
4. Add unit tests in `tests/test_adapters.py`
5. Document setup and permissions

Adapters should never receive raw provider secrets from code. Read credentials
from the environment or a secret manager.
