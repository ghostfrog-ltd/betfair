# Exchange Radar

Exchange Radar is a Betfair Exchange market intelligence project. It starts as a local scanner, Slack alerting system, and paper-trading lab for horse racing markets.

The long-term goal may include controlled real-money betting, but the project must earn that right. Version 1 must collect market data, detect interesting price and volume movement, alert for human inspection, and record simulated paper trades before any real-money automation is considered.

## Reliability Stack

This repository follows the `agentic-blueprint` Reliability Stack pattern:

- `AGENTS.md`: roles, operating rules, and collaboration protocol.
- `CONSTRAINTS.md`: hard guardrails, especially around real-money betting and credentials.
- `DECISION_LOG.md`: durable record of architectural choices and overrides.
- `SKILL.md`: verified project workflows agents should follow.
- `SCHEMA.md`: persistence contracts for markets, snapshots, alerts, and paper trades.
- `PROGRESS.txt`: lightweight session and project state tracking.

Agents working in this repository should read `start.txt` and the Reliability Stack before making design or code changes.

Additional root documentation:

- `ARCHITECTURE.md`: target package layout and technology standards.
- `DEVELOPMENT.md`: working rules, collector runtime notes, and comment/docstring standards.
- `SLACK.md`: Slack operating-surface rules and planned environment variables.
- `STRATEGIES.md`: shadow strategy and fitness-gate design.

## MVP Scope

Version 1 focuses on:

- Betfair API read-only integration.
- Upcoming horse racing market discovery.
- Odds snapshot collection.
- Steam, drift, and volume spike detection.
- Slack alerts that say "inspect this market".
- Paper trading every alert with fake stakes.
- Slack status/performance summaries instead of a dashboard-first UI.

Real-money order placement is a future phase, not a v1 feature. It is out of scope until the evidence base, risk limits, tests, and safety gates are explicitly approved in `DECISION_LOG.md`.

## Local Database

The local project database is PostgreSQL database `exchange_radar`.

Configuration is loaded from `.env`:

- `POSTGRES_HOST`
- `POSTGRES_PORT`
- `POSTGRES_USER`
- `POSTGRES_PASSWORD`

The app derives its project database URL from those values and defaults to `exchange_radar`. Set `EXCHANGE_RADAR_DB` or `EXCHANGE_RADAR_DATABASE_URL` only if you need to override that default.

Initialize tables with:

```sh
python main.py init-db
```

Run the FastAPI data API, if needed, with:

```sh
python main.py api
```

Test Slack delivery with:

```sh
python main.py slack-test
```

Run one Betfair collection tick with:

```sh
.venv/bin/python main.py collect-once
```

Run a continuous foreground collector with:

```sh
.venv/bin/python main.py collect-loop
```

Run detection, Slack signal alerting, and due summaries without collecting first:

```sh
.venv/bin/python main.py detect-once
```

Run only due operational summaries:

```sh
.venv/bin/python main.py summaries-once
```

Run continuous collection in the background with:

```sh
scripts/start_collector.sh
```

Stop it with:

```sh
scripts/stop_collector.sh
```

On macOS, you can also run the collector in a normal Terminal window with:

```sh
scripts/run_collector.command
```

For the proper persistent macOS background collector, install the host runtime:

```sh
scripts/install_host_collector.sh
```

Remove it with:

```sh
scripts/uninstall_host_collector.sh
```

This copies the collector runtime to `$HOME/.exchange-radar` because macOS may block `launchd` from reading project files and virtualenvs on `/Volumes/Bob`.
