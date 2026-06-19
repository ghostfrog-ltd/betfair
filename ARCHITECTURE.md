# ARCHITECTURE.md

## Project Shape

Exchange Radar is a Python project for collecting betting exchange market data, detecting market movement, paper-trading signals, and eventually supporting tightly controlled live execution if the system proves itself.

The root of the repository should remain mostly for documentation, reliability-stack files, environment examples, repository metadata, operational scripts, and the thin `main.py` entrypoint. Application code should live under the `exchange_radar` package.

## Technology Standards

- Python: project language.
- PostgreSQL: operational source of truth.
- Pydantic: data contracts, validation, API schemas, and pipeline state models.
- LangGraph: pipeline orchestration.
- FastAPI: machine-readable HTTP API surfaces for services or future frontends.
- Slack: primary human-facing operating surface for alerts, status, and summaries.
- Betfair delayed Exchange API: current read-only data provider.

## Target Package Layout

```text
exchange_radar/
  api/
    routes/
    schemas/
  core/
    config.py
    database.py
  models/
    market.py
    runner.py
    snapshot.py
    alert.py
    paper_trade.py
  providers/
    base.py
    betfair/
  pipelines/
    collection/
    detection/
    strategy_shadowing/
    fitness/
    alerting/
    paper_trading/
    execution/
  strategies/
  services/
    slack.py
tests/
```

## Operating Surface

Exchange Radar is not dashboard-first. Slack is the primary interface for human inspection, status, and operational warnings. FastAPI can expose data to other tools or a future frontend, but dashboard UI is not part of the MVP.

## Pipeline Rule

Each pipeline should own its own folder. A pipeline folder should contain the graph definition, graph state model, node functions, pipeline-specific rules, and tests where practical.

Example:

```text
exchange_radar/pipelines/collection/
  graph.py
  models.py
  nodes.py
  README.md
```

## Strategy And Fitness Rule

Exchange Radar should not rely on a single betting idea. Strategies run in shadow mode first, producing simulated decisions from the same market data. The fitness pipeline scores strategies using paper-trade outcomes, closing-line value, drawdown, sample size, hit rate, and risk-adjusted return.

Future live execution may only consider bets proposed by the fitness-approved strategy selection layer, and even then only after the separate live-execution decision gate is approved.

## Documentation Rule

Major workflows need root-level documentation before or alongside implementation. Public modules, classes, functions, graph nodes, and API routes need docstrings. Comments should explain safety gates, external API quirks, and non-obvious decisions.

## Current Migration Note

The first collector was built as root-level modules to get real Betfair data flowing quickly. It has now been migrated into `exchange_radar/providers/betfair` and `exchange_radar/pipelines/collection`. After changing collector code, reinstall and verify the host runtime.
