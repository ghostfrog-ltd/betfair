# DEVELOPMENT.md

## Working Rules

- Read `start.txt` and the Reliability Stack before significant changes.
- Keep root-level documentation current.
- Add new application code under `exchange_radar/`.
- Use Pydantic models for structured data that crosses module boundaries.
- Use LangGraph for orchestrated workflows.
- Use FastAPI for HTTP data APIs.
- Use Slack for the human-facing operating surface.
- Do not build dashboard UI unless a future decision-log entry changes that direction.
- Keep live betting disabled unless a future decision-log entry explicitly approves it.

## Collector Status

The verified unattended collector currently runs from:

```text
$HOME/.exchange-radar
```

It is managed by launchd as:

```text
com.ghostfrog.exchange-radar.collector
```

The source repository has installer scripts:

```sh
scripts/install_host_collector.sh
scripts/uninstall_host_collector.sh
```

After changing collector code or dependencies, reinstall the host collector and verify:

```sh
launchctl print gui/$(id -u)/com.ghostfrog.exchange-radar.collector
tail -n 30 ~/.exchange-radar/logs/collector.log
```

Then confirm PostgreSQL scan rows and snapshot counts have advanced.

## Entry Points

Use the root `main.py` convenience entrypoint for local commands:

```sh
python main.py init-db
python main.py collect-once
python main.py collect-loop
python main.py detect-once
python main.py shadow-once
python main.py summaries-once
python main.py api
python main.py slack-test
```

Implementation belongs under `exchange_radar/`; `main.py` should remain a thin wrapper only.

## Code Comment Standard

Use docstrings for public modules, classes, functions, graph nodes, and FastAPI route handlers. Use inline comments only when they explain safety gates, external API behaviour, unusual market-data handling, or other non-obvious decisions.
