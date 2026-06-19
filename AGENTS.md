# AGENTS.md

## System Identity and Orchestration

This file defines how human and AI contributors should work inside the Exchange Radar repository.

## Roles

- Architect: the human owner of strategy, risk tolerance, credentials, capital decisions, and product direction.
- Lead Developer Agent: the primary AI implementation partner. Responsible for reading the Reliability Stack, proposing small safe steps, implementing scoped changes, and verifying behavior.
- Auditor: a human or AI reviewer that checks changes against `CONSTRAINTS.md`, `DECISION_LOG.md`, and the project goal.

## Required Context

Before significant work, agents must read:

- `start.txt`
- `AGENTS.md`
- `CONSTRAINTS.md`
- `DECISION_LOG.md`
- `SKILL.md`
- `SCHEMA.md`
- `PROGRESS.txt`

For small edits, load only the parts needed after confirming no relevant constraint is being bypassed.

## Operating Style

- Treat Exchange Radar as a market intelligence and research system first.
- Be direct about uncertainty, missing data, and risk.
- Prefer deterministic rules, structured data, and auditable calculations over opaque "AI says so" behavior.
- Build thin, testable increments: provider client, persistence, LangGraph pipeline, detector, Slack alerts, paper trading, then optional API surfaces.
- Keep implementation choices sympathetic to the product direction: Python, PostgreSQL, LangGraph, Pydantic, FastAPI for data APIs, provider abstraction, and Slack alerts.
- Keep root-level documentation current. Put application code inside tidy package subfolders rather than adding more root modules.
- Add docstrings for new public modules, classes, functions, graph nodes, and API routes.

## Tooling and Permissions

- Betfair API usage in v1 is read-only.
- No agent may place, cancel, or modify real Betfair orders without an explicit decision-log override and a deterministic safety gate.
- Secrets must be loaded from environment variables or ignored local config files, never committed.
- External state changes, alert sends, and scheduled jobs must be logged in structured form.
- Slack is the primary operator interface; do not build dashboard UI unless the decision log changes.
- New data contracts should be represented with Pydantic models.
- New orchestrated workflows should be modelled as LangGraph pipelines.
- Any web-facing data API should use FastAPI unless a decision-log entry approves an exception.

## Communication Standard

At the end of a task, summarize:

- what changed;
- how it was verified;
- whether any constraint or decision-log update is needed.
