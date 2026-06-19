# HISTORICAL_DATA.md

## Goal

Use downloaded Betfair Historical Data files to accelerate Exchange Radar
research before any real-money betting is considered.

## Human Step

The Architect should download a small first sample from:

- https://historicdata.betfair.com

Recommended first sample:

- Sport: Horse Racing
- Market type: WIN
- Tier: Advanced if available
- Date range: 1-2 recent weeks
- File type: Market

Place downloaded `.tar`, `.tar.bz2`, `.bz2`, `.json`, or `.ndjson` files under:

```bash
historical_data/
```

The `historical_data/` folder is ignored by Git and must not contain committed
data files.

## Import Command

Import all supported files under the folder:

```bash
.venv/bin/python main.py import-historical historical_data
```

Limit an initial smoke test to a small number of files:

```bash
.venv/bin/python main.py import-historical historical_data --max-files 5
```

The importer writes only to local PostgreSQL research tables:

- `markets`
- `runners`
- `odds_snapshots`
- `historical_runner_results` when using the results import command

It does not call Betfair, place orders, send alerts, or mutate any betting
account state.

## Current Scope

The first importer handles Betfair stream-style market files and normalizes:

- market metadata from `marketDefinition`;
- runner metadata from `marketDefinition.runners`;
- runner prices and volume from runner change (`rc`) messages;
- stream publish time into historical `odds_snapshots.created_at`;
- seconds-to-start for detector/replay compatibility.

Next step after import is a replay command that runs detector and strategy
logic across historical windows without using live Betfair data.

## Results Import

After importing snapshots, import settled runner statuses for replay:

```bash
.venv/bin/python main.py import-historical-results historical_data
```

## Replay Command

Run a capped replay:

```bash
.venv/bin/python main.py replay-historical --max-signals 50000
```

Run a date window:

```bash
.venv/bin/python main.py replay-historical --start 2026-03-01 --end 2026-04-01 --max-signals 500000
```

Current replay behavior:

- uses imported PostgreSQL snapshots and results only;
- uses `last_traded_price` when BASIC data has no best-back/lay ladder;
- bypasses the live liquidity floor because BASIC files do not provide the same liquidity fields;
- reports average closing-line value from the final available pre-start runner
  price as a price-quality diagnostic;
- splits replay evidence by strategy, month, odds band, and time-to-start so
  fragile pockets are easier to spot;
- remains simulated only and never calls Betfair or places orders.
