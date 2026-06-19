"""Hourly Slack digests for simulated bet outcomes.

Outcome digests report paper-trade and shadow-strategy results only. They never
represent real Betfair orders and are deduplicated by local-hour bucket through
`notification_log`.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from exchange_radar.core.config import load_notification_settings
from exchange_radar.core.database import get_connection
from exchange_radar.services.slack import SlackError, SlackNotifier


WATERMARK_DEDUPE_KEY = "simulated-outcomes-enabled"


def maybe_send_simulated_outcome_digest() -> int:
    """Send at most one Slack digest per completed local hour."""

    watermark = _outcome_watermark()
    bucket_start, bucket_end = _previous_hour_bucket()
    if bucket_end <= watermark:
        return 0

    dedupe_key = f"simulated-outcome-digest:{bucket_start.isoformat()}"
    if _notification_exists(dedupe_key):
        return 0

    stats = _load_digest_stats(bucket_start, bucket_end, watermark)
    if stats["total_settled"] == 0:
        _insert_notification(
            "simulated_outcome_digest",
            dedupe_key,
            _format_empty_digest(bucket_start, bucket_end),
            "skipped",
        )
        return 0

    message = _format_digest_message(bucket_start, bucket_end, stats)
    try:
        SlackNotifier().send_text(message)
    except SlackError as exc:
        _insert_notification(
            "simulated_outcome_digest",
            dedupe_key,
            message,
            "failed",
            str(exc)[:300],
        )
        return 0

    _insert_notification("simulated_outcome_digest", dedupe_key, message, "sent")
    return 1


def _previous_hour_bucket() -> tuple[datetime, datetime]:
    """Return the completed local hour used for outcome digesting."""

    settings = load_notification_settings()
    now = datetime.now(ZoneInfo(settings.timezone))
    bucket_end = now.replace(minute=0, second=0, microsecond=0)
    bucket_start = bucket_end - timedelta(hours=1)
    return bucket_start, bucket_end


def _outcome_watermark():
    """Return the timestamp from which simulated outcome digests are enabled."""

    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO notification_log (
                notification_type,
                dedupe_key,
                message,
                status
            )
            VALUES (
                'simulated_outcome_watermark',
                %s,
                'Simulated outcome digests enabled; older outcomes intentionally not backfilled.',
                'sent'
            )
            ON CONFLICT (dedupe_key) DO UPDATE SET dedupe_key = EXCLUDED.dedupe_key
            RETURNING created_at
            """,
            (WATERMARK_DEDUPE_KEY,),
        ).fetchone()
        conn.commit()
    return row["created_at"]


def _load_digest_stats(bucket_start, bucket_end, watermark) -> dict:
    """Load simulated outcome counts and P/L for one digest bucket."""

    lower_bound = max(bucket_start, watermark)
    with get_connection() as conn:
        totals = conn.execute(
            """
            WITH outcomes AS (
                SELECT
                    'alert paper trade' AS strategy,
                    outcome,
                    simulated_profit_loss
                FROM paper_trades
                WHERE settled_at >= %s AND settled_at < %s

                UNION ALL

                SELECT
                    strategy_name || ':' || strategy_version AS strategy,
                    outcome,
                    simulated_profit_loss
                FROM shadow_decisions
                WHERE settled_at >= %s AND settled_at < %s
            )
            SELECT
                count(*) AS total_settled,
                count(*) FILTER (WHERE outcome = 'won') AS won,
                count(*) FILTER (WHERE outcome = 'lost') AS lost,
                count(*) FILTER (WHERE outcome = 'void') AS void,
                coalesce(sum(simulated_profit_loss), 0) AS pnl
            FROM outcomes
            """,
            (lower_bound, bucket_end, lower_bound, bucket_end),
        ).fetchone()
        strategies = list(
            conn.execute(
                """
                WITH outcomes AS (
                    SELECT
                        'alert paper trade' AS strategy,
                        outcome,
                        simulated_profit_loss
                    FROM paper_trades
                    WHERE settled_at >= %s AND settled_at < %s

                    UNION ALL

                    SELECT
                        strategy_name || ':' || strategy_version AS strategy,
                        outcome,
                        simulated_profit_loss
                    FROM shadow_decisions
                    WHERE settled_at >= %s AND settled_at < %s
                )
                SELECT
                    strategy,
                    count(*) AS settled,
                    count(*) FILTER (WHERE outcome = 'won') AS won,
                    count(*) FILTER (WHERE outcome = 'lost') AS lost,
                    coalesce(sum(simulated_profit_loss), 0) AS pnl
                FROM outcomes
                GROUP BY strategy
                ORDER BY pnl DESC, settled DESC
                """,
                (lower_bound, bucket_end, lower_bound, bucket_end),
            )
        )
        open_rows = list(
            conn.execute(
                """
                SELECT strategy, count(*) AS open
                FROM (
                    SELECT 'alert paper trade' AS strategy
                    FROM paper_trades
                    WHERE settled_at IS NULL

                    UNION ALL

                    SELECT strategy_name || ':' || strategy_version AS strategy
                    FROM shadow_decisions
                    WHERE settled_at IS NULL
                ) open_positions
                GROUP BY strategy
                ORDER BY open DESC, strategy
                """
            )
        )

    return {
        "total_settled": totals["total_settled"],
        "won": totals["won"],
        "lost": totals["lost"],
        "void": totals["void"],
        "pnl": totals["pnl"],
        "strategies": strategies,
        "open_positions": open_rows,
    }


def _format_digest_message(bucket_start, bucket_end, stats: dict) -> str:
    """Format one hourly Slack digest for simulated outcomes."""

    lines = [
        "*Exchange Radar hourly simulated outcome digest*",
        f"Window: {bucket_start:%Y-%m-%d %H:%M} to {bucket_end:%H:%M}",
        (
            f"Settled: {stats['total_settled']} | "
            f"W/L/V: {stats['won']}/{stats['lost']}/{stats['void']} | "
            f"Simulated P/L: {_format_pnl(float(stats['pnl']))}"
        ),
        "By strategy:",
    ]
    for row in stats["strategies"]:
        lines.append(
            f"- {row['strategy']}: {row['settled']} settled, "
            f"W/L {row['won']}/{row['lost']}, P/L {_format_pnl(float(row['pnl']))}"
        )

    if stats["open_positions"]:
        lines.append("Open simulated positions:")
        for row in stats["open_positions"]:
            lines.append(f"- {row['strategy']}: {row['open']} open")

    lines.append("Simulated paper/shadow results only. No real Betfair orders were placed.")
    return "\n".join(lines)


def _format_empty_digest(bucket_start, bucket_end) -> str:
    """Return the skipped empty digest message stored for audit only."""

    return (
        "No simulated outcomes settled for "
        f"{bucket_start.isoformat()} to {bucket_end.isoformat()}"
    )


def _format_pnl(value: float) -> str:
    """Format simulated profit/loss with an explicit sign."""

    return f"{value:+.2f}"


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
    """Persist Slack digest status."""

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
