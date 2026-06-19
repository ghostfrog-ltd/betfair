#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")/.."

PID_FILE="logs/collector.pid"

if [[ ! -f "$PID_FILE" ]]; then
    echo "Collector PID file not found."
    exit 0
fi

collector_pid="$(cat "$PID_FILE")"
if [[ -z "$collector_pid" ]] || ! kill -0 "$collector_pid" 2>/dev/null; then
    echo "Collector is not running."
    rm -f "$PID_FILE"
    exit 0
fi

kill "$collector_pid"
rm -f "$PID_FILE"
echo "Stopped collector with PID $collector_pid"
