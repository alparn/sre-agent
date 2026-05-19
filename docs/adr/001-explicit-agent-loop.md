# ADR 001: Use an Explicit Agent Loop

## Status

Accepted

## Context

Incident automation must be auditable. Operators need to understand what the
agent observed, why it chose a tool, and which actions require approval.

## Decision

SRE Agent uses an explicit `OBSERVE -> REASON -> ACT -> LEARN` loop instead of
hiding control flow inside a generic agent framework.

## Consequences

- Easier debugging and test coverage
- Clearer incident timelines
- More boilerplate in the core loop
- Adapter and tool boundaries must remain disciplined
