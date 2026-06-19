# SLACK.md

## Slack Operating Surface

Exchange Radar will use Slack as the primary human-facing operating surface instead of a dashboard.

Slack should receive:

- movement alerts that ask for inspection;
- collector health/status summaries;
- paper-trade creation and settlement summaries;
- detector performance summaries;
- safety-gate warnings;
- future live-execution holds, blocks, and kill-switch notices.

## Current Cadence

- Signal alerts: immediately after each 60-second collection tick, when new detector rules pass and the alert type is enabled.
- Enabled signal alerts: none by default. `STEAM`, `DRIFT`, and `VOLUME_SPIKE` still run through detection and shadow strategy evaluation, but no longer create Slack alerts or alert-driven paper trades.
- Collector health summary: once per hour by default.
- Hourly health includes shadow strategy decision counts, last-hour activity, and latest persisted fitness scores when available.
- Simulated outcome digest: once per completed local hour when any simulated paper trades or shadow decisions settled in that hour.
- Daily paper-trading summary: once per day after 20:00 Europe/London by default.

## Initial Signal Rules

The first detector is intentionally conservative and deterministic.

Common filters:

- latest snapshot is less than 5 minutes old;
- at least 2 snapshots for the runner in the lookback window;
- lookback window is 30 minutes;
- race starts within 0 to 60 minutes;
- latest back odds are between 3.0 and 15.0;
- latest runner liquidity is at least 100.0;
- latest spread is at most 1.0;
- duplicate alerts for the same runner/type are suppressed for 30 minutes.

Signal types:

- `STEAM`: back price shortens by 15% or more.
- `DRIFT`: back price lengthens by 15% or more.
- `VOLUME_SPIKE`: runner traded volume increases by at least 200.0.

Paper trades:

- Every persisted alert creates a simulated paper trade.
- `STEAM` and `VOLUME_SPIKE` create simulated `BACK` trades.
- `DRIFT` creates simulated `LAY` trades.
- Default fake stake is 10.00.
- Maximum active slots: 10.
- Maximum exposure per slot: 10.00.
- Maximum total active exposure: 100.00.
- Starting bankroll: 100.00.
- Effective slots shrink with available bankroll. If bankroll is 90.00 and slot exposure is 10.00, only 9 slots are usable.
- `LAY` exposure is liability, calculated as `stake * (odds - 1)`.

Settlement and fitness:

- Settlement runs from read-only market-book status, not account orders.
- Closed markets update simulated `paper_trades` and settled `shadow_decisions`.
- Newly settled outcomes are summarized hourly with counts, win/loss/void split, simulated P/L by strategy, and open simulated positions.
- Individual simulated outcomes are not sent to Slack by default because they are too noisy.
- Existing settled outcomes before the outcome-digest watermark are intentionally not backfilled to Slack.
- Strategy fitness scores appear in hourly health after at least one shadow decision settles.
- A fitness score can mark a strategy as an execution candidate only after the configured sample-size, P/L, drawdown, and score thresholds pass.
- Execution-candidate status is still not live-betting approval.

## Required Environment Variables

Slack credentials must stay in `.env` or host runtime environment files, never source control.

Planned variables:

```env
SLACK_BOT_TOKEN=
SLACK_ALERT_CHANNEL=
SLACK_STATUS_CHANNEL=
SLACK_ENABLED=true
ALERT_ENABLED_TYPES=
SLACK_HEALTH_INTERVAL_MINUTES=60
SLACK_DAILY_SUMMARY_HOUR=20
RISK_CURRENCY=GBP
RISK_STARTING_BANKROLL=100.0
RISK_MAX_ACTIVE_SLOTS=10
RISK_MAX_SLOT_EXPOSURE=10.0
RISK_MAX_TOTAL_EXPOSURE=100.0
PAPER_TRADE_FAKE_STAKE=10.0
FITNESS_MIN_SAMPLE_SIZE=100
FITNESS_APPROVAL_SCORE_THRESHOLD=0.65
FITNESS_MAX_DRAWDOWN_FRACTION=0.25
```

## Message Rules

- Alerts must say "inspect", not "bet".
- Messages must include factual fields: event, market, runner, price movement, volume/liquidity, time to start, and rule flags.
- Slack send failures must not erase persisted alerts or paper trades.
- Live-betting messages, if that phase is ever approved, must clearly distinguish proposed, blocked, submitted, matched, cancelled, and settled states.
