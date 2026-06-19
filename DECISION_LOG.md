# DECISION_LOG.md

## System Memory and Architectural Audit Trail

This log records significant project decisions so future agents do not rely on chat memory.

## Entry Format

### Decision Title
Date: YYYY-MM-DD

Decision:
- Clear statement of the choice made.

Why:
- Rationale.
- Risk being mitigated.
- Alternative considered.

## Baseline Decisions

### Adopt the Reliability Stack
Date: 2026-05-28

Decision:
- Exchange Radar will use `AGENTS.md`, `CONSTRAINTS.md`, `DECISION_LOG.md`, `SKILL.md`, `SCHEMA.md`, and `PROGRESS.txt` as project steering files.

Why:
- The project touches betting markets and external APIs, so agent work needs explicit guardrails.
- Durable steering files reduce reliance on ephemeral conversation context.
- The `ghostfrog-ltd/agentic-blueprint` structure gives the project an auditable working pattern.

### Start as Market Intelligence, Not Betting Automation
Date: 2026-05-28

Decision:
- Version 1 is a scanner, dashboard, alert system, and paper-trading lab.
- Real-money automated betting is excluded from v1, while remaining a possible future phase.

Why:
- `start.txt` defines the core principle: prove signals through hundreds or thousands of paper-traded alerts first.
- This protects capital and keeps early engineering focused on data quality, alert usefulness, and measurement.
- The alternative, building order placement early, creates unacceptable safety and evaluation risk.

### Accept Live Betting as a Future Goal, Not a Current Capability
Date: 2026-05-28

Decision:
- The long-term product direction may include a system that can place bets for the Architect.
- Development must still proceed in phases: data collection, signal detection, paper trading, audited evaluation, then controlled live execution only after explicit approval.

Why:
- The Architect clarified that automated betting is the eventual goal.
- Recording this now lets the architecture include provider boundaries, dry-run/live separation, audit logs, and future order lifecycle tables without prematurely implementing live betting.
- The safety risk is mitigated by keeping v1 strictly read-only and simulated.

### Use Local PostgreSQL From the Start
Date: 2026-05-28

Decision:
- Exchange Radar will use its own local PostgreSQL database named `exchange_radar`.
- The app will derive the project database connection from `.env` Postgres credentials, without committing secrets.

Why:
- The Architect added local Postgres credentials and requested a project-specific database.
- Starting on PostgreSQL aligns with the Reliability Stack preference for durable operational audit trails.
- The alternative, SQLite bootstrap, is no longer necessary for this environment.

### Focus First on Horse Racing Win Markets
Date: 2026-05-28

Decision:
- Initial scanning should target upcoming horse racing markets, with market type and start-time filters.

Why:
- Horse racing provides frequent events and a fast feedback loop for steam, drift, and volume alerts.
- Football can be added later after the movement and paper-trading pipeline is validated.

### Standardize on Python, LangGraph, Pydantic, and FastAPI
Date: 2026-05-28

Decision:
- Python remains the project language.
- LangGraph is the standard for orchestrated data, detection, alerting, paper-trading, and future execution pipelines.
- Pydantic is the standard for structured data models and validation.
- FastAPI is the standard for exposing data to web pages, dashboards, services, or frontends.

Why:
- The Architect specified these as project constraints.
- LangGraph gives future betting workflows explicit state transitions instead of hidden procedural chains.
- Pydantic gives us validated data contracts for high-stakes market and trade records.
- FastAPI pairs naturally with Pydantic and gives the project a cleaner API boundary than growing the bootstrap Flask dashboard.

### Move Application Code Into Tidy Subpackages
Date: 2026-05-28

Decision:
- Root-level documentation, `.env`, repository metadata, operational scripts, and a thin `main.py` entrypoint may stay in the root.
- Application code should move into a package layout with separate folders for API, core config/db, models, providers, pipelines, services, and tests.
- The collector has been migrated into the package layout and root Python implementation modules have been removed.

Why:
- The Architect requested a tidy folder structure where each pipeline can have its own folder.
- Subpackages reduce root clutter and make it easier to reason about provider, pipeline, API, and data-model boundaries.
- Keeping only `main.py` at root preserves a simple command entrypoint while preventing root-level application sprawl.

### Use Slack Instead of a Dashboard
Date: 2026-05-28

Decision:
- Exchange Radar will remove the dashboard as an MVP product surface.
- Slack will be the primary human-facing interface for alerts, status summaries, paper-trade updates, and safety warnings.
- FastAPI remains available for machine-readable data APIs, but not as a dashboard commitment.

Why:
- The Architect decided Slack is the better workflow surface.
- Slack keeps early work focused on data collection, signal quality, and alert usefulness instead of UI polish.
- Persisted PostgreSQL data remains the source of truth; Slack is the notification and inspection layer.

### Set Provisional Betting Risk Envelope
Date: 2026-05-28

Decision:
- The provisional future execution envelope is 10 active slots maximum.
- Each slot is limited to 10 currency units of exposure.
- Total active exposure is limited to 100 currency units.
- Starting bankroll is 100 currency units for simulation.
- Effective active slots are constrained by available bankroll divided by per-slot exposure. For example, if available bankroll falls to 90, only 9 slots are usable.
- GBP is the default currency unless configured otherwise.
- For `BACK` trades, exposure equals stake.
- For `LAY` trades, exposure equals liability, calculated as `stake * (odds - 1)`.
- Paper trading should simulate this envelope before any live betting exists.

Why:
- The Architect provided the initial risk limits.
- Slot and exposure caps give the future live system a deterministic safety boundary.
- Bankroll-aware slot sizing prevents the system from continuing to assume 10 open slots after losses reduce available capital.
- Treating LAY liability differently avoids a dangerous misunderstanding where a 10-unit lay stake can risk much more than 10 units.

### Use Shadow Strategies and a Fitness Gate
Date: 2026-05-28

Decision:
- Exchange Radar will run multiple betting/market strategies in shadow mode against the same collected market data.
- Each strategy must emit simulated decisions with a strategy name, version, rule flags, proposed side, exposure, and rationale summary.
- A fitness layer will score strategies from paper-trade outcomes and other quality metrics.
- Future live execution, if approved, may only accept candidates from the fitness-approved strategy selection layer.

Why:
- The Architect wants the system to compare a selection of algorithms rather than trust one detector.
- Shadow trading lets strategies compete on evidence without risking capital.
- A fitness gate creates an auditable promotion path from signal generation to potential future betting.
- The live-betting safety gate still applies; fitness approval alone is not permission to place real-money bets.

### Limit Human-Facing Movement Alerts to Steam
Date: 2026-05-29

Decision:
- Slack movement alerts should default to `STEAM` only.
- `DRIFT` and `VOLUME_SPIKE` signals should continue to be detected and used by shadow strategies, but should not create Slack alerts or alert-driven paper trades while they are too noisy.

Why:
- The Architect observed that drift and volume-spike alerts are currently spammy.
- Keeping the underlying signals preserves research data and fitness evidence without overwhelming the operator channel.
- The alternative, disabling detection entirely, would reduce useful strategy-shadowing evidence.

### Mute Human-Facing Movement Alerts
Date: 2026-05-29

Decision:
- Slack movement alerts should default to no enabled signal types.
- `STEAM`, `DRIFT`, and `VOLUME_SPIKE` signals should continue to be detected and used by shadow strategies, but should not create Slack alerts or alert-driven paper trades by default.

Why:
- The Architect requested that `STEAM` alerts also be disabled for now.
- The system can keep collecting market evidence and scoring strategies without making the operator channel noisy.
- Scheduled operational summaries remain useful while the strategy evidence base grows.

### Send Hourly Simulated Outcome Digests to Slack
Date: 2026-05-30

Decision:
- Exchange Radar should send hourly Slack digests summarizing settled simulated paper trades and shadow strategy decisions.
- Digests must include counts, win/loss/void split, simulated P/L by strategy, and open simulated position counts.
- Digests must be deduped by completed local-hour bucket through `notification_log` and must state that results are simulated and that no real Betfair orders were placed.
- Existing settled outcomes are not backfilled into Slack; digests start from the enablement watermark to avoid flooding the operator channel.

Why:
- The Architect requested Slack updates with outcomes of simulated bets.
- Per-outcome Slack alerts were too noisy and created spam risk.
- Outcome visibility makes paper/shadow trading easier to monitor without opening the database.
- Avoiding backfill protects Slack from thousands of historical/imported results while preserving the audit trail in PostgreSQL.

## Maintenance Rule

Any major change to safety posture, persistence strategy, external API behavior, alert semantics, or betting capability must add a new decision entry before implementation.
