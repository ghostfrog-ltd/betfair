"""Historical replay for deterministic movement strategies.

Replay uses already-imported Betfair Historical Data from PostgreSQL. It never
calls Betfair and never places real orders; it evaluates simulated strategy
decisions against stored historical runner results.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

from exchange_radar.core.config import load_detection_settings, load_risk_settings
from exchange_radar.core.database import get_connection
from exchange_radar.models.signals import MovementSignal
from exchange_radar.pipelines.diagnostics.performance import (
    PerformanceBucket as ReplayBucket,
    diagnostic_dimension_keys,
    format_bucket_lines,
    odds_band,
    record_bucket,
    time_to_off_bucket,
)
from exchange_radar.pipelines.detection.nodes import _signals_from_row
from exchange_radar.pipelines.paper_trading.nodes import (
    shadow_stake_from_exposure,
    simulated_profit_loss,
)
from exchange_radar.strategies.market_movement import enabled_strategies


@dataclass
class HistoricalReplaySummary:
    """Human-readable historical replay summary."""

    signals_seen: int = 0
    decisions_seen: int = 0
    skipped_unsettled: int = 0
    by_strategy: dict[str, ReplayBucket] = field(default_factory=dict)
    by_signal_type: dict[str, ReplayBucket] = field(default_factory=dict)
    by_odds_band: dict[str, ReplayBucket] = field(default_factory=dict)
    by_time_band: dict[str, ReplayBucket] = field(default_factory=dict)
    by_odds_time_band: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_month: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_odds_band: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_time_band: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_meeting: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_race_type: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_market_type: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_runner_count: dict[str, ReplayBucket] = field(default_factory=dict)
    by_strategy_volume_band: dict[str, ReplayBucket] = field(default_factory=dict)
    by_meeting: dict[str, ReplayBucket] = field(default_factory=dict)
    by_race_type: dict[str, ReplayBucket] = field(default_factory=dict)
    by_market_type: dict[str, ReplayBucket] = field(default_factory=dict)
    by_runner_count: dict[str, ReplayBucket] = field(default_factory=dict)
    by_volume_band: dict[str, ReplayBucket] = field(default_factory=dict)
    start: Optional[str] = None
    end: Optional[str] = None
    max_signals: int = 0
    diagnostic_limit: int = 12

    def to_text(self) -> str:
        """Format the replay summary for CLI output."""

        def bucket_lines(buckets: dict[str, ReplayBucket]) -> list[str]:
            return _format_bucket_lines(buckets, self.diagnostic_limit)

        lines = [
            "Historical replay summary",
            f"Window: {self.start or 'beginning'} to {self.end or 'end'}",
            f"Signals replayed: {self.signals_seen}",
            f"Simulated decisions: {self.decisions_seen}",
            f"Skipped decisions without settled result: {self.skipped_unsettled}",
            "",
            "By strategy:",
            *bucket_lines(self.by_strategy),
            "",
            "By strategy and month:",
            *bucket_lines(self.by_strategy_month),
            "",
            "By strategy and odds band:",
            *bucket_lines(self.by_strategy_odds_band),
            "",
            "By strategy and time-to-start:",
            *bucket_lines(self.by_strategy_time_band),
            "",
            "By strategy and meeting:",
            *bucket_lines(self.by_strategy_meeting),
            "",
            "By strategy and race type:",
            *bucket_lines(self.by_strategy_race_type),
            "",
            "By strategy and market type:",
            *bucket_lines(self.by_strategy_market_type),
            "",
            "By strategy and runner count:",
            *bucket_lines(self.by_strategy_runner_count),
            "",
            "By strategy and liquidity/volume band:",
            *bucket_lines(self.by_strategy_volume_band),
            "",
            "By signal type:",
            *bucket_lines(self.by_signal_type),
            "",
            "By odds band:",
            *bucket_lines(self.by_odds_band),
            "",
            "By time-to-start:",
            *bucket_lines(self.by_time_band),
            "",
            "By odds and time-to-start:",
            *bucket_lines(self.by_odds_time_band),
            "",
            "By meeting:",
            *bucket_lines(self.by_meeting),
            "",
            "By race type:",
            *bucket_lines(self.by_race_type),
            "",
            "By market type:",
            *bucket_lines(self.by_market_type),
            "",
            "By runner count:",
            *bucket_lines(self.by_runner_count),
            "",
            "By liquidity/volume band:",
            *bucket_lines(self.by_volume_band),
            "",
            "Replay results are simulated only. No real Betfair orders were placed.",
        ]
        return "\n".join(lines)


def run_historical_replay(
    start: Optional[str] = None,
    end: Optional[str] = None,
    max_signals: int = 50000,
    diagnostic_limit: int = 12,
) -> HistoricalReplaySummary:
    """Replay imported historical snapshots through enabled strategies."""

    detection_settings = load_detection_settings()
    risk_settings = load_risk_settings()
    strategies = enabled_strategies()
    last_signal_at: dict[tuple[str, int], datetime] = {}
    summary = HistoricalReplaySummary(
        start=start,
        end=end,
        max_signals=max_signals,
        diagnostic_limit=diagnostic_limit,
    )

    for row in _iter_historical_candidates(start, end, max_signals):
        signals = _signals_from_row(row, detection_settings)
        for signal in signals:
            dedupe_key = (signal.alert_type, signal.runner_id)
            previous_at = last_signal_at.get(dedupe_key)
            if previous_at is not None:
                elapsed = (signal.latest_snapshot_at - previous_at).total_seconds()
                if elapsed < detection_settings.alert_dedupe_minutes * 60:
                    continue
            last_signal_at[dedupe_key] = signal.latest_snapshot_at
            summary.signals_seen += 1

            for strategy in strategies:
                decisions = strategy.decide(signal, detection_settings, risk_settings)
                for decision in decisions:
                    outcome, pnl = _settle_replay_decision(
                        row,
                        decision.side,
                        decision.entry_price,
                        decision.proposed_exposure,
                    )
                    if outcome == "unknown":
                        summary.skipped_unsettled += 1
                        continue
                    closing_line_value = _closing_line_value(
                        decision.side,
                        decision.entry_price,
                        row.get("closing_price"),
                    )
                    _record_replay_decision(
                        summary,
                        signal,
                        strategy.name,
                        strategy.version,
                        decision.entry_price,
                        decision.proposed_exposure,
                        outcome,
                        pnl,
                        closing_line_value,
                        row.get("runner_count"),
                        row.get("total_matched_to"),
                    )

    return summary


def _iter_historical_candidates(
    start: Optional[str],
    end: Optional[str],
    max_signals: int,
) -> list[dict]:
    """Load historical runner snapshot windows eligible for signal checks.

    BASIC Betfair Historical Data does not include the same liquidity fields as
    live market books, so replay intentionally does not apply the live liquidity
    floor. Volume-spike strategies remain naturally muted when volume is absent.
    """

    settings = load_detection_settings()
    with get_connection() as conn:
        return list(
            conn.execute(
                """
                WITH latest AS (
                    SELECT
                        o.id AS snapshot_id,
                        o.market_id,
                        o.runner_id,
                        o.created_at,
                        coalesce(
                            o.best_back_price,
                            o.last_traded_price,
                            o.best_lay_price
                        )::float AS price_to,
                        o.implied_probability::float AS probability_to,
                        coalesce(o.total_matched, 0)::float AS total_matched_to,
                        coalesce(o.spread, 0)::float AS spread,
                        o.seconds_to_start,
                        m.event_name,
                        m.market_name,
                        r.runner_name,
                        h.runner_status
                    FROM odds_snapshots o
                    JOIN markets m ON m.id = o.market_id
                    JOIN runners r ON r.id = o.runner_id
                    JOIN historical_runner_results h ON h.runner_id = o.runner_id
                    WHERE o.created_at < timestamp with time zone '2026-05-28 00:00:00+01'
                        AND (%s::timestamptz IS NULL OR o.created_at >= %s::timestamptz)
                        AND (%s::timestamptz IS NULL OR o.created_at < %s::timestamptz)
                        AND coalesce(
                            o.best_back_price,
                            o.last_traded_price,
                            o.best_lay_price
                        ) IS NOT NULL
                        AND o.seconds_to_start BETWEEN %s AND %s
                        AND coalesce(
                            o.best_back_price,
                            o.last_traded_price,
                            o.best_lay_price
                        ) BETWEEN %s AND %s
                        AND coalesce(o.spread, 0) <= %s
                )
                SELECT
                    l.market_id,
                    l.runner_id,
                    l.event_name,
                    l.market_name,
                    l.runner_name,
                    f.price_from,
                    l.price_to,
                    (1 / f.price_from) AS probability_from,
                    (1 / l.price_to) AS probability_to,
                    f.total_matched_from,
                    l.total_matched_to,
                    l.spread,
                    l.seconds_to_start,
                    c.snapshots,
                    rc.runner_count,
                    close.closing_price,
                    l.created_at AS latest_snapshot_at,
                    l.runner_status
                FROM latest l
                JOIN LATERAL (
                    SELECT
                        coalesce(
                            f.best_back_price,
                            f.last_traded_price,
                            f.best_lay_price
                        )::float AS price_from,
                        coalesce(f.total_matched, 0)::float AS total_matched_from
                    FROM odds_snapshots f
                    WHERE f.runner_id = l.runner_id
                        AND f.created_at >= l.created_at - (%s::text)::interval
                        AND f.created_at < l.created_at
                        AND coalesce(
                            f.best_back_price,
                            f.last_traded_price,
                            f.best_lay_price
                        ) IS NOT NULL
                    ORDER BY f.created_at ASC
                    LIMIT 1
                ) f ON true
                JOIN LATERAL (
                    SELECT count(*) AS snapshots
                    FROM odds_snapshots c
                    WHERE c.runner_id = l.runner_id
                        AND c.created_at >= l.created_at - (%s::text)::interval
                        AND c.created_at <= l.created_at
                        AND coalesce(
                            c.best_back_price,
                            c.last_traded_price,
                            c.best_lay_price
                        ) IS NOT NULL
                ) c ON c.snapshots >= %s
                JOIN LATERAL (
                    SELECT count(*)::integer AS runner_count
                    FROM runners rr
                    WHERE rr.market_id = l.market_id
                ) rc ON true
                JOIN LATERAL (
                    SELECT
                        coalesce(
                            cp.best_back_price,
                            cp.last_traded_price,
                            cp.best_lay_price
                        )::float AS closing_price
                    FROM odds_snapshots cp
                    WHERE cp.runner_id = l.runner_id
                        AND cp.created_at >= l.created_at
                        AND cp.seconds_to_start >= 0
                        AND coalesce(
                            cp.best_back_price,
                            cp.last_traded_price,
                            cp.best_lay_price
                        ) IS NOT NULL
                    ORDER BY cp.seconds_to_start ASC, cp.created_at DESC
                    LIMIT 1
                ) close ON true
                ORDER BY l.created_at, l.runner_id
                LIMIT %s
                """,
                (
                    start,
                    start,
                    end,
                    end,
                    settings.min_seconds_to_start,
                    settings.max_seconds_to_start,
                    settings.min_odds,
                    settings.max_odds,
                    settings.max_spread,
                    f"{settings.lookback_minutes} minutes",
                    f"{settings.lookback_minutes} minutes",
                    settings.min_snapshots,
                    max(max_signals, 1),
                ),
            )
        )


def _settle_replay_decision(
    row: dict,
    side: str,
    entry_price: float,
    proposed_exposure: float,
) -> tuple[str, float]:
    """Settle one replay decision using historical runner status."""

    stake = shadow_stake_from_exposure(side, entry_price, proposed_exposure)
    return simulated_profit_loss(side, stake, entry_price, row["runner_status"])


def _closing_line_value(
    side: str,
    entry_price: float,
    closing_price: Optional[float],
) -> Optional[float]:
    """Return CLV as favorable implied-probability movement from entry to close."""

    if not closing_price or closing_price <= 0 or entry_price <= 0:
        return None

    entry_probability = 1 / entry_price
    closing_probability = 1 / closing_price
    if side == "BACK":
        return closing_probability - entry_probability
    if side == "LAY":
        return entry_probability - closing_probability
    return None


def _record_replay_decision(
    summary: HistoricalReplaySummary,
    signal: MovementSignal,
    strategy_name: str,
    strategy_version: str,
    entry_price: float,
    exposure: float,
    outcome: str,
    pnl: float,
    closing_line_value: Optional[float],
    runner_count: Optional[int],
    total_matched: Optional[float],
) -> None:
    """Record one replay decision in all summary buckets."""

    strategy_key = f"{strategy_name}:{strategy_version}"
    keys = diagnostic_dimension_keys(
        strategy_key=strategy_key,
        event_name=signal.event_name,
        market_name=signal.market_name,
        entry_price=entry_price,
        seconds_to_start=signal.seconds_to_start,
        runner_count=runner_count,
        total_matched=total_matched,
    )
    month_key = signal.latest_snapshot_at.strftime("%Y-%m")
    summary.decisions_seen += 1
    for bucket_map, key in (
        (summary.by_strategy, keys["strategy"]),
        (summary.by_strategy_month, f"{strategy_key} / {month_key}"),
        (summary.by_strategy_odds_band, keys["strategy_odds_band"]),
        (summary.by_strategy_time_band, keys["strategy_time_to_off"]),
        (summary.by_strategy_meeting, keys["strategy_meeting"]),
        (summary.by_strategy_race_type, keys["strategy_race_type"]),
        (summary.by_strategy_market_type, keys["strategy_market_type"]),
        (summary.by_strategy_runner_count, keys["strategy_runner_count"]),
        (summary.by_strategy_volume_band, keys["strategy_volume_band"]),
        (summary.by_signal_type, signal.alert_type),
        (summary.by_odds_band, keys["odds_band"]),
        (summary.by_time_band, keys["time_to_off"]),
        (summary.by_meeting, keys["meeting"]),
        (summary.by_race_type, keys["race_type"]),
        (summary.by_market_type, keys["market_type"]),
        (summary.by_runner_count, keys["runner_count"]),
        (summary.by_volume_band, keys["volume_band"]),
        (
            summary.by_odds_time_band,
            f"{keys['odds_band']} / {keys['time_to_off']}",
        ),
    ):
        record_bucket(
            bucket_map,
            key,
            outcome=outcome,
            pnl=pnl,
            exposure=exposure,
            closing_line_value=closing_line_value,
            market_id=signal.market_id,
            runner_id=signal.runner_id,
        )


def _odds_band(price: float) -> str:
    """Return a coarse odds band for replay diagnosis."""

    return odds_band(price)


def _time_band(seconds_to_start: int) -> str:
    """Return a coarse time-to-start band for replay diagnosis."""

    return time_to_off_bucket(seconds_to_start)


def _format_bucket_lines(buckets: dict[str, ReplayBucket], limit: int = 12) -> list[str]:
    """Format sorted replay buckets."""

    return format_bucket_lines(buckets, limit=limit, include_clv=True)
