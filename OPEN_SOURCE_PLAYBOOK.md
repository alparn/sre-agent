# Open-Source Playbook for Cursor Agent

Du bist ein Agent der dieses SRE-Agent-Projekt für Open Source vorbereitet. Nutze dieses Dokument als Checkliste und Referenz für alle Aufgaben.

---

## 1. README.md — Struktur & Regeln

Eine README ist die Landing Page deines Projekts. Sie entscheidet in 30 Sekunden ob jemand bleibt oder geht.

### Pflicht-Sektionen (in dieser Reihenfolge)

```markdown
# Projektname

> Ein-Satz-Pitch: Was es tut + für wen + warum es besser ist.
> Beispiel: "Self-hosted AI agent that investigates production incidents
> using an Obsidian-powered memory — no vendor lock-in, no black boxes."

<!-- Badges: Build Status, License, Version, Discord/Slack, Stars -->

![Hero Image oder Architecture Diagram oder Terminal GIF]

## Why <Projektname>?

- 3-5 Bullet Points die das Problem + deine Lösung beschreiben
- Jeder Punkt beantwortet: "Warum nicht einfach X nehmen?"
- Vergleichstabelle vs. Konkurrenz (HolmesGPT, MS SRE Agent, Lucas)

## Features

- Kurze Feature-Liste mit Emojis oder Icons
- Gruppiert nach Kategorien (Core, Integrations, Memory, Safety)
- Jedes Feature max. 1 Zeile

## Quickstart

### Prerequisites
- Exakte Versionen (Python >=3.12, Docker >=24.0)
- Benötigte API Keys + wo man sie bekommt

### Installation (3 Wege, aufsteigend nach Komplexität)

#### Option 1: Docker (empfohlen)
```bash
# Max 5 Befehle von git clone bis laufender Agent
```

#### Option 2: From Source
```bash
# Schritt-für-Schritt mit uv/pip
```

#### Option 3: Helm Chart (Kubernetes)
```bash
# Für Production Deployments
```

### First Incident (in unter 2 Minuten)
```bash
# Ein konkretes Beispiel das sofort funktioniert
# Nutze die Demo-Stack Infrastruktur
curl -X POST http://localhost:8000/webhook -d '...'
# Zeige erwarteten Output
```

## Architecture

- Ein klares Diagramm (Mermaid oder PNG)
- OBSERVE → REASON → ACT → LEARN Loop erklären
- Adapter Pattern + Vault + Compression visuell zeigen
- Max 1 Absatz Text pro Komponente

## Configuration

- Vollständiges kommentiertes config.yaml Beispiel
- Tabelle mit allen Environment Variables
- Links zu Detail-Docs für jeden Abschnitt

## Integrations

| Category | Supported | Planned |
|----------|-----------|---------|
| Metrics  | Prometheus | Datadog, CloudWatch |
| Logs     | Loki | Elastic, Splunk |
| Traces   | Tempo | Jaeger |
| Alerts   | Alertmanager | PagerDuty, OpsGenie |
| LLMs     | Anthropic, OpenAI, Ollama | Gemini |
| Chat     | Slack | Teams, Discord |

## How It Works

- Schritt-für-Schritt eines echten Incidents
- Zeige Agent-Reasoning, Tool-Calls, Vault-Einträge
- Collapsible Details für lange Outputs

## Contributing

> Verweis auf CONTRIBUTING.md

## License

> Apache-2.0 oder MIT — kurzer Satz + Link
```

### Regeln für gute READMEs

1. **Kein Wall-of-Text** — Nutze Diagramme, Tabellen, Code-Blöcke, Badges
2. **Copy-Paste-fähig** — Jeder Befehl muss funktionieren wenn man ihn kopiert
3. **Zeitangaben** — "Get started in 2 minutes", "First incident in 5 minutes"
4. **GIF/Video** — Ein Terminal-Recording das den Agent in Aktion zeigt (asciinema oder VHS)
5. **Keine Marketing-Sprache** — Technisch, ehrlich, konkret
6. **Mobile-friendly** — Keine Zeilen > 100 Zeichen in Tabellen
7. **Internationalisierung** — README auf Englisch, optionale README.de.md

---

## 2. Repository-Struktur

### Pflicht-Dateien im Root

```
/
├── README.md                 # Landing Page (siehe oben)
├── LICENSE                   # Apache-2.0 oder MIT (Volltext)
├── CONTRIBUTING.md           # Wie man beiträgt
├── CODE_OF_CONDUCT.md        # Contributor Covenant v2.1
├── CHANGELOG.md              # Keep-a-Changelog Format
├── SECURITY.md               # Responsible Disclosure Policy
├── .github/
│   ├── ISSUE_TEMPLATE/
│   │   ├── bug_report.yml    # Strukturiertes Bug-Template
│   │   ├── feature_request.yml
│   │   └── config.yml        # Blank Issues erlauben ja/nein
│   ├── PULL_REQUEST_TEMPLATE.md
│   ├── FUNDING.yml           # GitHub Sponsors / Open Collective
│   ├── CODEOWNERS            # Wer reviewed was
│   └── workflows/
│       ├── ci.yml            # Lint + Test + Type-Check
│       ├── release.yml       # Semantic Versioning + PyPI/Docker
│       └── security.yml      # Dependabot + CodeQL
├── docs/                     # Erweiterte Dokumentation
│   ├── architecture.md
│   ├── configuration.md
│   ├── adapters.md
│   ├── vault.md
│   ├── compression.md
│   ├── approval-gates.md
│   └── runbooks.md
├── examples/                 # Standalone lauffähige Beispiele
│   ├── quickstart/
│   ├── custom-adapter/
│   └── slack-bot/
└── ...
```

### Regeln für Repo-Struktur

1. **Kein Geheimnis im Repo** — `.env.example` statt `.env`, kein API Key in Config
2. **`.gitignore` vollständig** — Python, Node, IDE, OS, .env, vault/agent-notes
3. **Monorepo vermeiden** — Kein Frontend, keine unrelated Tools im selben Repo
4. **Beispiele müssen laufen** — Jedes Example hat ein eigenes README + docker-compose

---

## 3. CONTRIBUTING.md — Inhalt

```markdown
# Contributing to <Projektname>

## Quick Start for Contributors

1. Fork + Clone
2. `uv sync` (oder `pip install -e ".[dev]"`)
3. `uv run pytest` — alle Tests müssen grün sein
4. Branch erstellen: `feat/mein-feature` oder `fix/mein-bugfix`

## Development Setup

- Python 3.12+
- uv (empfohlen) oder pip
- Docker + Docker Compose (für Integration Tests)
- Pre-commit Hooks: `pre-commit install`

## Code Style

- Formatter: ruff format
- Linter: ruff check
- Type Checker: mypy --strict
- Alle PRs müssen diese 3 Checks bestehen

## Commit Convention

Conventional Commits: `feat:`, `fix:`, `docs:`, `refactor:`, `test:`, `chore:`

## Pull Request Process

1. Branch von `main`
2. Schreibe Tests für neue Features
3. Update CHANGELOG.md unter `[Unreleased]`
4. PR-Template ausfüllen
5. Ein Maintainer reviewed innerhalb von 48h

## Where to Start

- Issues mit Label `good first issue` — einfache Einstiegspunkte
- Issues mit Label `help wanted` — komplexere Aufgaben
- `docs` Label — Dokumentation verbessern (niedrigste Einstiegshürde)

## Architecture Decision Records

Große Design-Entscheidungen werden als ADR in `docs/adr/` dokumentiert.
Template: docs/adr/000-template.md
```

---

## 4. Issue & PR Templates

### Bug Report Template (`.github/ISSUE_TEMPLATE/bug_report.yml`)

Pflichtfelder:
- Beschreibung des Bugs
- Reproduktionsschritte (1, 2, 3)
- Erwartetes vs. tatsächliches Verhalten
- Environment (OS, Python-Version, Docker-Version)
- Config (anonymisiert)
- Logs/Screenshots

### Feature Request Template

Pflichtfelder:
- Problem das gelöst wird
- Vorgeschlagene Lösung
- Alternativen die du betrachtet hast
- Bist du bereit einen PR zu erstellen?

### PR Template

```markdown
## What

<!-- Was ändert dieser PR? -->

## Why

<!-- Welches Problem löst er? Issue-Link -->

## How

<!-- Technische Beschreibung der Änderung -->

## Testing

- [ ] Unit Tests hinzugefügt/aktualisiert
- [ ] Integration Tests bestehen
- [ ] Manuell getestet mit Demo-Stack

## Checklist

- [ ] `ruff check` + `ruff format` bestanden
- [ ] `mypy` bestanden
- [ ] CHANGELOG.md aktualisiert
- [ ] Dokumentation aktualisiert (falls nötig)
```

---

## 5. CI/CD Pipeline

### Minimum Viable CI (`.github/workflows/ci.yml`)

```yaml
# Trigger: push to main, alle PRs
# Jobs:
#   lint: ruff check + ruff format --check
#   typecheck: mypy --strict src/
#   test: pytest mit Coverage (Ziel: >80%)
#   security: CodeQL + pip-audit
#   docker: Build + Smoke-Test (docker compose up + health check)
```

### Release Pipeline (`.github/workflows/release.yml`)

```yaml
# Trigger: Git Tag v*.*.*
# Jobs:
#   test: Vollständige Test-Suite
#   publish-pypi: Build + Upload zu PyPI
#   publish-docker: Build + Push zu ghcr.io
#   release-notes: Auto-generiert aus CHANGELOG.md
```

### Dependabot

```yaml
# .github/dependabot.yml
# Wöchentliche Updates für pip + docker + github-actions
```

---

## 6. Lizenz-Entscheidung

| Lizenz | Erlaubt kommerzielle Nutzung | Copyleft | Empfehlung |
|--------|------------------------------|----------|------------|
| MIT | Ja | Nein | Maximale Adoption, kein Schutz |
| Apache-2.0 | Ja | Nein | **Empfohlen** — Patent-Grant schützt Contributors |
| AGPL-3.0 | Ja (mit Bedingungen) | Ja (Netzwerk) | SaaS-Schutz, schreckt Unternehmen ab |
| BSL 1.1 | Zeitverzögert | Ja (temporär) | Für Monetarisierung (wie HashiCorp) |

**Empfehlung: Apache-2.0** — Standard für CNCF-Projekte, patent-sicher, enterprise-freundlich.

---

## 7. Community & Adoption

### Launch-Checkliste

- [ ] README mit GIF/Video des Agents in Aktion
- [ ] Quickstart der in unter 5 Minuten funktioniert
- [ ] 3+ "good first issue" Labels erstellt
- [ ] Discord oder Slack Community erstellt
- [ ] Blog-Post / Twitter-Thread zur Ankündigung vorbereitet
- [ ] Hacker News / Reddit /r/devops / /r/sre Post geplant
- [ ] CNCF Landscape Submission vorbereitet (langfristig)

### Adoption-Treiber

1. **Demo-Video** — 2-Minuten-Video das einen echten Incident zeigt
2. **Playground** — GitHub Codespace oder Gitpod mit vorinstalliertem Demo-Stack
3. **Comparison Page** — `docs/comparison.md` mit ehrlichem Vergleich vs. HolmesGPT, MS SRE Agent
4. **Integrations-Docs** — Jede Integration hat eine eigene Seite mit Screenshots
5. **Changelog** — Regelmäßige Updates zeigen dass das Projekt lebt
6. **Response Time** — Issues innerhalb von 48h beantworten (auch wenn nur "acknowledged")

### Metriken die zählen

- Time-to-First-Incident (wie schnell kann ein neuer User einen Incident lösen)
- Contributor-zu-Maintainer-Ratio
- Issue Response Time
- Stars sind Vanity — Forks + Contributors sind real

---

## 8. Sicherheit

### SECURITY.md Inhalt

```markdown
# Security Policy

## Supported Versions

| Version | Supported |
|---------|-----------|
| 1.x.x  | Yes       |
| < 1.0   | No       |

## Reporting a Vulnerability

Email: security@<domain>.com
Do NOT open a public issue for security vulnerabilities.
We will acknowledge within 48 hours and provide a fix timeline within 7 days.

## Security Design

- Agent runs with least-privilege Kubernetes RBAC
- All destructive actions require human approval
- No secrets in code — all via environment variables
- LLM prompts never contain raw credentials
- Vault data stays local — no telemetry to external services
```

### Hardening-Checkliste

- [ ] Keine Secrets im Code oder Git-History
- [ ] `git-secrets` oder `trufflehog` in CI
- [ ] Dependabot + pip-audit aktiviert
- [ ] Container als non-root User
- [ ] Network Policies für Kubernetes Deployment
- [ ] RBAC Beispiel-Manifeste mitliefern

---

## 9. Dokumentation (docs/)

### Struktur

```
docs/
├── getting-started.md        # Erweiterte Version des Quickstart
├── architecture.md           # Detailliertes Architektur-Diagramm + Erklärung
├── configuration.md          # Jede Config-Option mit Default + Beschreibung
├── adapters/
│   ├── overview.md           # Wie das Adapter-Pattern funktioniert
│   ├── grafana.md            # Grafana-Stack Setup
│   └── writing-adapters.md   # Anleitung: eigenen Adapter schreiben
├── vault/
│   ├── overview.md           # Vault-Konzept + Warum Obsidian
│   ├── templates.md          # Verfügbare Note-Templates
│   └── customization.md      # Eigene Templates + Workflows
├── approval-gates.md         # Tier-System erklärt
├── compression.md            # Token-Budget-System erklärt
├── runbooks.md               # Runbook-Format + Beispiele
├── deployment/
│   ├── docker.md
│   ├── kubernetes.md
│   └── air-gapped.md         # On-Prem ohne Internet
├── comparison.md             # Ehrlicher Vergleich mit Konkurrenz
├── faq.md
└── adr/                      # Architecture Decision Records
    ├── 001-no-agent-framework.md
    ├── 002-obsidian-vault.md
    └── 003-adapter-pattern.md
```

### Regeln

1. **Jede Seite ist eigenständig** — Kein "wie oben beschrieben"
2. **Code-Beispiele die laufen** — Nie Pseudo-Code in Docs
3. **Versioniert** — Docs passen zur aktuellen Release-Version
4. **Suchbar** — MkDocs Material oder Docusaurus für Website

---

## 10. Branding & Naming

### Naming-Regeln

- Kurzer, merkbarer Name (1-2 Silben ideal)
- Prüfe: npm, PyPI, GitHub, Domain verfügbar?
- Kein generischer Name ("sre-agent" ist zu generisch)
- Vorschläge: Etwas das "Wächter", "Ermittler" oder "Memory" assoziiert

### Assets die du brauchst

- [ ] Logo (SVG + PNG, hell + dunkel)
- [ ] Social Preview Image (1280x640 für GitHub)
- [ ] Favicon (für Docs-Website)
- [ ] ASCII-Art Banner (für Terminal/README)
- [ ] Color Palette (für konsistentes Branding in Docs + Diagrammen)

---

## Zusammenfassung: Die 10 Gebote eines erfolgreichen OS-Repos

1. **README ist dein Pitch** — 30 Sekunden bis der Besucher versteht was es tut
2. **Quickstart muss funktionieren** — Copy-Paste, keine Annahmen, unter 5 Minuten
3. **Zeig, erzähl nicht** — GIF > Screenshot > Text
4. **Tests sind Vertrauen** — Grüne CI = "das Projekt wird gepflegt"
5. **Reagiere schnell** — 48h Issue-Response-Time oder das Projekt wirkt tot
6. **Good First Issues** — Ohne Einstiegspunkte kommt niemand
7. **Docs neben Code** — Veraltete Docs sind schlimmer als keine Docs
8. **Sei ehrlich** — Sag was fehlt, sag was geplant ist, sag wo du Hilfe brauchst
9. **Automatisiere alles** — CI, Releases, Changelogs, Security-Scans
10. **Bau Community** — Discord/Slack, regelmäßige Updates, feiere Contributors
