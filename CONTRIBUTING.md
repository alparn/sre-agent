# Contributing to SRE Agent

Thank you for considering contributing to SRE Agent! Every contribution helps make incident response smarter and faster for everyone.

## Quick Start for Contributors

1. **Fork & Clone**

```bash
git clone https://github.com/<your-username>/sre-agent.git
cd sre-agent
```

2. **Install dependencies**

```bash
uv sync --group dev
```

3. **Run tests**

```bash
uv run pytest
```

4. **Create a branch**

```bash
git checkout -b feat/my-feature
# or: git checkout -b fix/my-bugfix
```

## Development Setup

| Requirement | Version |
|-------------|---------|
| Python | >= 3.12 |
| uv | latest |
| Docker + Compose | >= 24.0 |
| Pre-commit | latest (optional) |

### Environment

```bash
cp .env.example .env
# Fill in your API keys
```

### Running the Full Stack

```bash
docker compose up --build
```

### Running Integration Tests

```bash
docker compose -f docker-compose.yaml -f demo/docker-compose.demo.yaml up -d
uv run pytest tests/ -m integration
```

## Code Style

We use automated tooling to maintain consistency:

| Tool | Purpose | Command |
|------|---------|---------|
| ruff format | Code formatting | `uv run ruff format .` |
| ruff check | Linting | `uv run ruff check .` |
| mypy | Type checking | `uv run mypy --strict src/` |

All PRs must pass these three checks in CI.

## Commit Convention

We use [Conventional Commits](https://www.conventionalcommits.org/):

```
feat: add Datadog metrics adapter
fix: handle empty trace spans in correlator
docs: add Kubernetes deployment guide
refactor: extract base class for observability adapters
test: add integration tests for vault search
chore: bump litellm to 1.56
```

## Pull Request Process

1. Branch from `main`
2. Write tests for new features (aim for >80% coverage)
3. Update `CHANGELOG.md` under `[Unreleased]`
4. Fill out the PR template completely
5. A maintainer will review within 48 hours

### PR Size Guidelines

- **Small PRs** are reviewed faster and merged sooner
- Aim for < 400 lines changed per PR
- Split large features into incremental PRs

## Where to Start

| Label | Description |
|-------|-------------|
| `good first issue` | Simple, well-scoped tasks for newcomers |
| `help wanted` | More complex tasks where help is needed |
| `docs` | Documentation improvements (lowest barrier) |
| `adapter` | New observability backend integrations |
| `tool` | New agent tools |

## Writing an Adapter

See `docs/adapters/writing-adapters.md` for the full guide. In short:

1. Implement the `ObservabilityAdapter` interface in `src/adapters/`
2. Register it in `src/adapters/factory.py`
3. Add configuration schema in `src/config/schema.py`
4. Write tests in `tests/test_adapters.py`

## Writing a Tool

1. Create your tool function in the appropriate category under `src/tools/`
2. Register it in the category's `__init__.py`
3. Add it to `src/tools/registry.py`
4. Write unit tests

## Architecture Decision Records

Large design decisions are documented as ADRs in `docs/adr/`. Before proposing significant architectural changes, check existing ADRs and consider writing a new one.

## Code of Conduct

This project follows the [Contributor Covenant](CODE_OF_CONDUCT.md). By participating, you agree to uphold a welcoming, inclusive environment.

## Questions?

- Open a [Discussion](https://github.com/alparn/sre-agent/discussions)
- Check existing issues and PRs first
- Be specific in bug reports — include config, logs, and environment details
