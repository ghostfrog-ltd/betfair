"""Live persisted shadow-decision diagnostics.

Reports in this module read settled `shadow_decisions` rows only. They do not
create paper trades, send Slack alerts, or affect strategy fitness approval.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from exchange_radar.core.database import get_connection
from exchange_radar.pipelines.diagnostics.performance import (
    PerformanceBucket,
    diagnostic_dimension_keys,
    format_bucket_lines,
    record_bucket,
)


LIVE_OUT_OF_SAMPLE_FLOOR = "2026-05-28 00:00:00+01"
DEFAULT_TARGET_STRATEGY = "steam_follow_mid_odds_6_10:v1"
DEFAULT_BASELINE_STRATEGY = "steam_follow:v1"


@dataclass
class LiveStrategyComparisonReport:
    """Human-readable comparison of live out-of-sample shadow evidence."""

    strategy_key: str
    baseline_key: str
    start: Optional[datetime]
    end: Optional[str]
    target_first_seen: Optional[datetime]
    decisions_seen: int = 0
    diagnostic_limit: int = 12
    by_strategy: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_meeting: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_race_type: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_market_type: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_time_to_off: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_odds_band: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_runner_count: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_strategy_volume_band: dict[str, PerformanceBucket] = field(default_factory=dict)

    def to_text(self) -> str:
        """Format the comparison report for CLI output."""

        lines = [
            "Live out-of-sample strategy comparison",
            f"Target: {self.strategy_key}",
            f"Broader baseline: {self.baseline_key}",
            f"Live floor: {LIVE_OUT_OF_SAMPLE_FLOOR}",
            f"Window: {self.start or 'no target decisions'} to {self.end or 'latest'}",
            f"Settled persisted decisions read: {self.decisions_seen}",
            "",
            "By strategy:",
            *format_bucket_lines(self.by_strategy, limit=self.diagnostic_limit),
            *self._delta_lines(),
            "",
            "By strategy and meeting:",
            *format_bucket_lines(self.by_strategy_meeting, limit=self.diagnostic_limit),
            "",
            "By strategy and race type:",
            *format_bucket_lines(self.by_strategy_race_type, limit=self.diagnostic_limit),
            "",
            "By strategy and market type:",
            *format_bucket_lines(self.by_strategy_market_type, limit=self.diagnostic_limit),
            "",
            "By strategy and time-to-off bucket:",
            *format_bucket_lines(self.by_strategy_time_to_off, limit=self.diagnostic_limit),
            "",
            "By strategy and odds band:",
            *format_bucket_lines(self.by_strategy_odds_band, limit=self.diagnostic_limit),
            "",
            "By strategy and runner count:",
            *format_bucket_lines(self.by_strategy_runner_count, limit=self.diagnostic_limit),
            "",
            "By strategy and liquidity/volume band:",
            *format_bucket_lines(self.by_strategy_volume_band, limit=self.diagnostic_limit),
            "",
            "Results are simulated shadow decisions only. No paper trading, Slack inspection alerts, or execution-candidate rules were changed.",
        ]
        return "\n".join(lines)

    def _delta_lines(self) -> list[str]:
        target = self.by_strategy.get(self.strategy_key)
        baseline = self.by_strategy.get(self.baseline_key)
        if target is None or baseline is None:
            return []
        return [
            (
                f"- target minus baseline: P/L {target.pnl - baseline.pnl:+.2f}, "
                f"avg return {target.average_return - baseline.average_return:+.1%}; "
                "sample sizes differ because the baseline accepts the broader signal set"
            )
        ]


def compare_live_strategies(
    strategy_key: str = DEFAULT_TARGET_STRATEGY,
    baseline_key: str = DEFAULT_BASELINE_STRATEGY,
    start: Optional[str] = None,
    end: Optional[str] = None,
    diagnostic_limit: int = 12,
) -> LiveStrategyComparisonReport:
    """Compare a target strategy against a broader baseline using live rows."""

    target_name, target_version = parse_strategy_key(strategy_key)
    baseline_name, baseline_version = parse_strategy_key(baseline_key)
    target_first_seen = _load_target_first_seen(target_name, target_version, start, end)
    effective_start = target_first_seen
    report = LiveStrategyComparisonReport(
        strategy_key=strategy_key,
        baseline_key=baseline_key,
        start=effective_start,
        end=end,
        target_first_seen=target_first_seen,
        diagnostic_limit=diagnostic_limit,
    )
    if effective_start is None:
        return report

    rows = _load_live_decision_rows(
        target_name=target_name,
        target_version=target_version,
        baseline_name=baseline_name,
        baseline_version=baseline_version,
        start=effective_start,
        end=end,
    )
    for row in rows:
        _record_live_row(report, row)
    return report


def parse_strategy_key(strategy_key: str) -> tuple[str, str]:
    """Split a `name:version` strategy key."""

    if ":" not in strategy_key:
        raise ValueError("Strategy keys must use name:version format")
    name, version = strategy_key.split(":", 1)
    if not name or not version:
        raise ValueError("Strategy keys must use name:version format")
    return name, version


def _load_target_first_seen(
    strategy_name: str,
    strategy_version: str,
    start: Optional[str],
    end: Optional[str],
) -> Optional[datetime]:
    """Return the first target decision in the requested live window."""

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT min(created_at) AS first_seen
            FROM shadow_decisions
            WHERE strategy_name = %s
                AND strategy_version = %s
                AND created_at >= %s::timestamptz
                AND (%s::timestamptz IS NULL OR created_at >= %s::timestamptz)
                AND (%s::timestamptz IS NULL OR created_at < %s::timestamptz)
                AND settled_at IS NOT NULL
                AND simulated_profit_loss IS NOT NULL
            """,
            (
                strategy_name,
                strategy_version,
                LIVE_OUT_OF_SAMPLE_FLOOR,
                start,
                start,
                end,
                end,
            ),
        ).fetchone()
    return row["first_seen"] if row else None


def _load_live_decision_rows(
    *,
    target_name: str,
    target_version: str,
    baseline_name: str,
    baseline_version: str,
    start: datetime,
    end: Optional[str],
) -> list[dict]:
    """Load settled live shadow decisions with diagnostic context."""

    with get_connection() as conn:
        return list(
            conn.execute(
                """
                SELECT
                    sd.id,
                    sd.strategy_name,
                    sd.strategy_version,
                    sd.market_id,
                    sd.runner_id,
                    sd.side,
                    sd.entry_price::float AS entry_price,
                    sd.proposed_exposure::float AS proposed_exposure,
                    sd.outcome,
                    sd.simulated_profit_loss::float AS simulated_profit_loss,
                    sd.created_at,
                    sd.settled_at,
                    m.event_name,
                    m.market_name,
                    m.total_matched::float AS market_total_matched,
                    rc.runner_count,
                    coalesce(
                        os.seconds_to_start,
                        (sd.rule_flags->>'seconds_to_start')::integer
                    ) AS seconds_to_start,
                    coalesce(os.total_matched, m.total_matched)::float AS total_matched
                FROM shadow_decisions sd
                JOIN markets m ON m.id = sd.market_id
                JOIN LATERAL (
                    SELECT count(*)::integer AS runner_count
                    FROM runners rr
                    WHERE rr.market_id = sd.market_id
                ) rc ON true
                LEFT JOIN LATERAL (
                    SELECT
                        latest.total_matched,
                        latest.seconds_to_start
                    FROM odds_snapshots latest
                    WHERE latest.runner_id = sd.runner_id
                        AND latest.created_at <= sd.created_at
                    ORDER BY latest.created_at DESC
                    LIMIT 1
                ) os ON true
                WHERE (
                        (sd.strategy_name = %s AND sd.strategy_version = %s)
                        OR (sd.strategy_name = %s AND sd.strategy_version = %s)
                    )
                    AND sd.created_at >= %s::timestamptz
                    AND (%s::timestamptz IS NULL OR sd.created_at < %s::timestamptz)
                    AND sd.created_at >= %s::timestamptz
                    AND sd.settled_at IS NOT NULL
                    AND sd.simulated_profit_loss IS NOT NULL
                ORDER BY sd.settled_at, sd.id
                """,
                (
                    target_name,
                    target_version,
                    baseline_name,
                    baseline_version,
                    start,
                    end,
                    end,
                    LIVE_OUT_OF_SAMPLE_FLOOR,
                ),
            )
        )


def _record_live_row(report: LiveStrategyComparisonReport, row: dict) -> None:
    """Record one live shadow decision into all comparison buckets."""

    strategy_key = f"{row['strategy_name']}:{row['strategy_version']}"
    keys = diagnostic_dimension_keys(
        strategy_key=strategy_key,
        event_name=row["event_name"],
        market_name=row["market_name"],
        entry_price=float(row["entry_price"]),
        seconds_to_start=row["seconds_to_start"],
        runner_count=row["runner_count"],
        total_matched=row["total_matched"],
    )
    report.decisions_seen += 1
    for bucket_map, key_name in (
        (report.by_strategy, "strategy"),
        (report.by_strategy_meeting, "strategy_meeting"),
        (report.by_strategy_race_type, "strategy_race_type"),
        (report.by_strategy_market_type, "strategy_market_type"),
        (report.by_strategy_time_to_off, "strategy_time_to_off"),
        (report.by_strategy_odds_band, "strategy_odds_band"),
        (report.by_strategy_runner_count, "strategy_runner_count"),
        (report.by_strategy_volume_band, "strategy_volume_band"),
    ):
        record_bucket(
            bucket_map,
            keys[key_name],
            outcome=row["outcome"],
            pnl=row["simulated_profit_loss"],
            exposure=row["proposed_exposure"],
            market_id=row["market_id"],
            runner_id=row["runner_id"],
        )
