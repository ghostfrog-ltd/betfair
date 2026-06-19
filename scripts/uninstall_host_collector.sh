#!/usr/bin/env bash
set -euo pipefail

LABEL="com.ghostfrog.exchange-radar.collector"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_VALUE="$(id -u)"

launchctl bootout "gui/$UID_VALUE" "$PLIST" >/dev/null 2>&1 || true
rm -f "$PLIST"

echo "Stopped and removed LaunchAgent $LABEL"
echo "Runtime files remain in $HOME/.exchange-radar"
