#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
HOST_DIR="$HOME/.exchange-radar"
APP_DIR="$HOST_DIR/app"
VENV_DIR="$HOST_DIR/venv"
LOG_DIR="$HOST_DIR/logs"
LABEL="com.ghostfrog.exchange-radar.collector"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
UID_VALUE="$(id -u)"

mkdir -p "$APP_DIR" "$LOG_DIR" "$HOME/Library/LaunchAgents"

rm -rf "$APP_DIR/exchange_radar"
cp -R "$PROJECT_DIR/exchange_radar" "$APP_DIR/exchange_radar"
cp "$PROJECT_DIR/main.py" "$APP_DIR/main.py"
cp "$PROJECT_DIR/requirements.txt" "$APP_DIR/requirements.txt"
cp "$PROJECT_DIR/.env" "$APP_DIR/.env"

if [[ ! -x "$VENV_DIR/bin/python" ]]; then
    python3 -m venv "$VENV_DIR"
fi

"$VENV_DIR/bin/python" -m pip install -r "$APP_DIR/requirements.txt"

cat > "$PLIST" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>$LABEL</string>

  <key>WorkingDirectory</key>
  <string>$APP_DIR</string>

  <key>ProgramArguments</key>
  <array>
    <string>$VENV_DIR/bin/python</string>
    <string>-m</string>
    <string>exchange_radar.cli</string>
    <string>collect-loop</string>
  </array>

  <key>EnvironmentVariables</key>
  <dict>
    <key>BETFAIR_COLLECTION_INTERVAL_SECONDS</key>
    <string>60</string>
  </dict>

  <key>RunAtLoad</key>
  <true/>

  <key>KeepAlive</key>
  <true/>

  <key>StandardOutPath</key>
  <string>$LOG_DIR/collector.log</string>

  <key>StandardErrorPath</key>
  <string>$LOG_DIR/collector.err</string>
</dict>
</plist>
PLIST

launchctl bootout "gui/$UID_VALUE" "$PLIST" >/dev/null 2>&1 || true
launchctl bootstrap "gui/$UID_VALUE" "$PLIST"
launchctl enable "gui/$UID_VALUE/$LABEL"
launchctl kickstart -k "gui/$UID_VALUE/$LABEL"

echo "Installed host collector runtime at $HOST_DIR"
echo "Started LaunchAgent $LABEL"
echo "Logs: $LOG_DIR/collector.log and $LOG_DIR/collector.err"
