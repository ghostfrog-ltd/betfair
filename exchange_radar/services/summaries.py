"""Slack operational summaries for collector health and paper trading."""

from __future__ import annotations

from datetime import datetime
from zoneinfo import ZoneInfo

from exchange_radar.core.config import (
    load_notification_settings,
)
from exchange_radar.core.database import get_connection
from exchange_radar.services.slack import SlackError, SlackNotifier


def maybe_send_operational_summaries() -> int:
    """Send due hourly health and daily paper-trading summaries."""

    sent = 0
    if _send_hourly_health_if_due():
        sent += 1
    if _send_daily_paper_summary_if_due():
        sent += 1
    return sent


def _send_hourly_health_if_due() -> bool:
    """Send one collector health summary per configured hour bucket."""

    settings = load_notification_settings()
    now = _local_now()
    interval = max(settings.health_interval_minutes, 1)
    minute_bucket = (now.minute // interval) * interval
    bucket = now.replace(minute=minute_bucket, second=0, microsecond=0)
    dedupe_key = f"collector-health:{bucket.isoformat()}"

    if _notification_exists(dedupe_key):
        return False

    stats = _collector_health_stats()
    message = (
        "*Exchange Radar collector health*\n"
        f"Latest scan: #{stats['latest_id']} {stats['latest_status']} "
        f"({stats['latest_snapshots']} snapshots)\n"
        f"Last hour: {stats['success_last_hour']} successful scans, "
        f"{stats['failed_last_hour']} failed scans\n"
        f"Totals: {stats['markets']} markets, {stats['runners']} runners, "
        f"{stats['snapshots']} snapshots\n"
        f"Alerts last hour: {stats['alerts_last_hour']}\n"
        f"Paper trades today: {stats['paper_trades_today']}\n"
        f"{_strategy_summary_text()}"
    )
    return _send_logged("collector_health", dedupe_key, message)


def _send_daily_paper_summary_if_due() -> bool:
    """Send one paper-trading summary per local day after the configured hour."""

    settings = load_notification_settings()
    now = _local_now()
    if now.hour < settings.daily_summary_hour:
        return False

    dedupe_key = f"paper-summary:{now.date().isoformat()}"
    if _notification_exists(dedupe_key):
        return False

    stats = _paper_summary_stats()
    pnl = stats["settled_pnl"]
    pnl_text = f"{pnl:.2f}" if pnl is not None else "N/A"
    message = (
        "*Exchange Radar daily paper-trading summary*\n"
        f"Date: {now.date().isoformat()}\n"
        f"New paper trades: {stats['created_today']}\n"
        f"Open paper trades: {stats['open_trades']}\n"
        f"Settled today: {stats['settled_today']}\n"
        f"Simulated P/L today: {pnl_text}\n"
        "Note: results remain simulated until a future live phase is approved."
    )
    return _send_logged("daily_paper_summary", dedupe_key, message)


def _send_logged(notification_type: str, dedupe_key: str, message: str) -> bool:
    """Send Slack message and record the outcome in notification_log."""

    try:
        SlackNotifier().send_text(message)
        _insert_notification(notification_type, dedupe_key, message, "sent")
        return True
    except SlackError as exc:
        _insert_notification(notification_type, dedupe_key, message, "failed", str(exc)[:300])
        return False


def _notification_exists(dedupe_key: str) -> bool:
    """Return whether a notification dedupe key has already been used."""

    with get_connection() as conn:
        row = conn.execute(
            "SELECT 1 FROM notification_log WHERE dedupe_key = %s",
            (dedupe_key,),
        ).fetchone()
    return row is not None


def _insert_notification(
    notification_type: str,
    dedupe_key: str,
    message: str,
    status: str,
    error_summary: str = None,
) -> None:
    """Persist notification outcome, ignoring duplicate races."""

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO notification_log (
                notification_type,
                dedupe_key,
                message,
                status,
                error_summary
            )
            VALUES (%s, %s, %s, %s, %s)
            ON CONFLICT (dedupe_key) DO NOTHING
            """,
            (notification_type, dedupe_key, message, status, error_summary),
        )
        conn.commit()


def _collector_health_stats() -> dict:
    """Load collector health metrics for Slack status summaries."""

    with get_connection() as conn:
        latest = conn.execute(
            """
            SELECT id, status, snapshots_written
            FROM scan_runs
            ORDER BY id DESC
            LIMIT 1
            """
        ).fetchone()
        counts = conn.execute(
            """
            SELECT
                (SELECT count(*) FROM markets) AS markets,
                (SELECT count(*) FROM runners) AS runners,
                (SELECT count(*) FROM odds_snapshots) AS snapshots,
                (SELECT count(*) FROM alerts WHERE created_at >= now() - interval '1 hour') AS alerts_last_hour,
                (SELECT count(*) FROM paper_trades WHERE created_at::date = now()::date) AS paper_trades_today,
                (SELECT count(*) FROM scan_runs WHERE status = 'success' AND started_at >= now() - interval '1 hour') AS success_last_hour,
                (SELECT count(*) FROM scan_runs WHERE status = 'failed' AND started_at >= now() - interval '1 hour') AS failed_last_hour
            """
        ).fetchone()

    return {
        "latest_id": latest["id"] if latest else "none",
        "latest_status": latest["status"] if latest else "none",
        "latest_snapshots": latest["snapshots_written"] if latest else 0,
        **counts,
    }


def _paper_summary_stats() -> dict:
    """Load daily paper-trading metrics."""

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                count(*) FILTER (WHERE created_at::date = now()::date) AS created_today,
                count(*) FILTER (WHERE settled_at IS NULL) AS open_trades,
                count(*) FILTER (WHERE settled_at::date = now()::date) AS settled_today,
                sum(simulated_profit_loss) FILTER (WHERE settled_at::date = now()::date) AS settled_pnl
            FROM paper_trades
            """
        ).fetchone()
    return row


def _strategy_summary_text() -> str:
    """Return a compact summary of shadow strategy activity."""

    with get_connection() as conn:
        rows = list(
            conn.execute(
                """
                SELECT
                    strategy_name,
                    strategy_version,
                    count(*) AS total_decisions,
                    count(*) FILTER (WHERE created_at >= now() - interval '1 hour') AS decisions_last_hour
                FROM shadow_decisions
                GROUP BY strategy_name, strategy_version
                ORDER BY total_decisions DESC, strategy_name
                LIMIT 5
                """
            )
        )

    if not rows:
        return "Shadow strategies: no decisions yet\nFitness status: collecting evidence"

    lines = ["Shadow strategies:"]
    for row in rows:
        lines.append(
            f"- {row['strategy_name']}:{row['strategy_version']} "
            f"{row['total_decisions']} total / {row['decisions_last_hour']} last hour"
        )
    lines.extend(_fitness_summary_lines())
    return "\n".join(lines)


def _fitness_summary_lines() -> list[str]:
    """Return latest persisted fitness scores for Slack health summaries."""

    with get_connection() as conn:
        rows = list(
            conn.execute(
                """
                SELECT DISTINCT ON (strategy_name, strategy_version)
                    strategy_name,
                    strategy_version,
                    sample_size,
                    simulated_profit_loss,
                    fitness_score,
                    approved_for_execution_candidate
                FROM strategy_fitness_scores
                ORDER BY strategy_name, strategy_version, created_at DESC
                LIMIT 5
                """
            )
        )

    if not rows:
        return ["Fitness status: collecting evidence; no settled score yet"]

    lines = ["Fitness scores:"]
    for row in rows:
        status = "candidate" if row["approved_for_execution_candidate"] else "blocked"
        lines.append(
            f"- {row['strategy_name']}:{row['strategy_version']} "
            f"score {float(row['fitness_score']):.3f}, "
            f"sample {row['sample_size']}, "
            f"P/L {float(row['simulated_profit_loss']):.2f}, "
            f"{status}"
        )
    return lines


def _local_now() -> datetime:
    """Return current time in configured operating timezone."""

    settings = load_notification_settings()
    return datetime.now(ZoneInfo(settings.timezone))
