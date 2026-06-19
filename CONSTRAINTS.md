# CONSTRAINTS.md

## Hard Guardrails

These rules override convenience, speed, and speculative product ideas.

## Universal Hard Nos

- No real-money automated betting in v1.
- No Betfair order placement, order cancellation, funds movement, or account-changing API calls without explicit human approval and a logged `DECISION_LOG.md` override.
- No hidden or accidental live mode. If live betting is ever added, dry-run must remain the default.
- No credentials in source control, logs, screenshots, test fixtures, or chat transcripts.
- No alert wording that presents a signal as a guaranteed bet or profit opportunity.
- No black-box trading logic. Every alert must map to named rules and persisted inputs.
- No silent fallback from a failed persistence layer during collection, detection, alerting, or paper-trade creation.
- No unattended scheduler that can call state-modifying external APIs unless the operation has a deterministic safety gate.

## V1 Market Safety

- Betfair API access must be read-only for market catalogue and market book data.
- Slack alerts are allowed only as inspection prompts.
- Paper trades must use fake stakes and be clearly stored as simulated results.
- Every strategy/algorithm must shadow-trade first. No strategy may skip directly to live execution.
- Strategy outputs must be stored with enough inputs, rule flags, and version data to calculate fitness later.
- Fitness may only promote strategies to a future execution candidate after statistically meaningful paper-trading evidence.
- Liquidity, spread, time-to-start, and snapshot-count filters must exist before any movement alert can fire.
- Results and profit/loss claims must be marked as simulated until a human approves a later phase.

## Future Live Betting Gate

Controlled live betting is an accepted possible future direction, but it is blocked until the project proves signal quality and operational safety.

Provisional risk envelope:

- Maximum active slots: 10.
- Maximum stake or liability per slot: 10 currency units.
- Maximum total active exposure: 100 currency units.
- Starting bankroll for simulation: 100 currency units.
- Effective slots are limited by available bankroll. Example: if available bankroll is 90 and per-slot exposure is 10, only 9 slots may be active.
- Default currency: GBP unless explicitly configured otherwise.
- For `BACK`, exposure is the stake.
- For `LAY`, exposure is liability, calculated as `stake * (odds - 1)`, not the stake alone.

Before any real-money functionality exists, the project must have:

- a new `DECISION_LOG.md` entry approving the phase change;
- paper-trading evidence over a meaningful sample size;
- a strategy fitness gate that has been tested against historical/shadow-trade results;
- a rule that only the fitness-approved strategy selection layer can propose real bets;
- a maximum stake and maximum daily exposure;
- maximum open positions and maximum per-market exposure;
- an explicit dry-run/live mode switch that defaults to dry-run;
- tests proving live calls cannot run accidentally;
- audit tables for every proposed, blocked, submitted, matched, cancelled, and settled order;
- a human-controlled kill switch;
- a clear rule for when the system must stop trading after losses, API errors, or abnormal market data.

## Data and Audit Constraints

- Store raw market identifiers, runner identifiers, timestamps, prices, volume, spread, rule flags, and alert outputs.
- New structured data crossing module, API, pipeline, provider, or persistence boundaries must use Pydantic models.
- Database writes must be fed from validated structures rather than loose untyped dictionaries where practical.
- Store structured summaries rather than model chain-of-thought.
- SQLite is acceptable for local v1 bootstrap, but schema boundaries must remain PostgreSQL-compatible.
- PostgreSQL is required before multi-user, hosted, unattended, or real-money operation.

## Technology Constraints

- Python is the project language.
- LangGraph is the standard framework for orchestrated pipelines.
- Pydantic is the standard for typed data models, validation, and API schemas.
- FastAPI is the standard choice for any HTTP API surface that exposes project data to web pages, dashboards, other services, or future frontends.
- A dashboard is not part of the MVP operating surface. Slack is the primary human-facing interface.
- FastAPI may expose machine-readable data later, but it should not grow into a dashboard without a new decision-log entry.

## Repository Layout Constraints

- Root-level files are for project documentation, reliability-stack files, environment/config examples, repository metadata, and operational scripts.
- Application code must live in subfolders under a Python package, not continue accumulating as root-level modules.
- Pipelines should be grouped by pipeline folder. A pipeline folder should own its graph, nodes, models, prompts/rules if any, and tests where practical.
- Provider integrations should live behind provider interfaces so Betfair, mock, BETDAQ, or Smarkets can be swapped without changing detectors or paper trading.
- API code should live in an API subpackage and expose Pydantic response/request models.
- Slack integration code should live behind a service boundary so alerts can be tested without sending real messages.

## Documentation and Comments

- Public modules, classes, and functions must have docstrings that explain purpose, inputs, outputs, and important safety constraints.
- Comments should explain non-obvious decisions, external API quirks, and safety gates.
- Avoid noisy comments that restate obvious code.
- Major workflows must have root-level documentation before or alongside implementation.

## Conflict Resolution

If a request conflicts with this file:

1. Stop the risky action.
2. Cite the relevant constraint.
3. Ask the Architect for an explicit override.
4. Record approved overrides in `DECISION_LOG.md` before implementation.
