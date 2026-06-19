#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."
mkdir -p logs

PID_FILE="logs/collector.pid"
LOG_FILE="logs/collector.log"

if [[ -f "$PID_FILE" ]]; then
    existing_pid="$(cat "$PID_FILE")"
    if [[ -n "$existing_pid" ]] && kill -0 "$existing_pid" 2>/dev/null; then
        echo "Collector already running with PID $existing_pid"
        exit 0
    fi
fi

: "${BETFAIR_COLLECTION_INTERVAL_SECONDS:=60}"

nohup env BETFAIR_COLLECTION_INTERVAL_SECONDS="$BETFAIR_COLLECTION_INTERVAL_SECONDS" \
    .venv/bin/python -m exchange_radar.cli collect-loop >> "$LOG_FILE" 2>&1 &

collector_pid="$!"
echo "$collector_pid" > "$PID_FILE"
echo "Started collector with PID $collector_pid"
echo "Log: $LOG_FILE"
