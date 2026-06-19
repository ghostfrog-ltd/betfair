"""Detection nodes for market movement signals."""

from __future__ import annotations

from typing import List

from exchange_radar.core.config import DetectionSettings, load_detection_settings
from exchange_radar.core.database import get_connection
from exchange_radar.models.signals import MovementSignal


def detect_movement_signals(settings: DetectionSettings = None) -> List[MovementSignal]:
    """Detect steam, drift, and volume-spike signals from recent snapshots."""

    settings = settings or load_detection_settings()
    candidates = _load_candidates(settings)
    signals: List[MovementSignal] = []

    for row in candidates:
        signals.extend(_signals_from_row(row, settings))

    return signals


def _load_candidates(settings: DetectionSettings) -> list[dict]:
    """Load runner snapshot pairs eligible for deterministic signal checks."""

    with get_connection() as conn:
        return list(
            conn.execute(
                """
                WITH recent AS (
                    SELECT
                        o.*,
                        count(*) OVER (PARTITION BY o.runner_id) AS snapshot_count,
                        row_number() OVER (PARTITION BY o.runner_id ORDER BY o.created_at ASC) AS rn_first,
                        row_number() OVER (PARTITION BY o.runner_id ORDER BY o.created_at DESC) AS rn_last
                    FROM odds_snapshots o
                    WHERE o.created_at >= now() - (%s::text)::interval
                        AND o.best_back_price IS NOT NULL
                ),
                first_snapshot AS (
                    SELECT * FROM recent WHERE rn_first = 1
                ),
                latest_snapshot AS (
                    SELECT * FROM recent WHERE rn_last = 1
                )
                SELECT
                    m.id AS market_id,
                    r.id AS runner_id,
                    m.event_name,
                    m.market_name,
                    r.runner_name,
                    f.best_back_price::float AS price_from,
                    l.best_back_price::float AS price_to,
                    f.implied_probability::float AS probability_from,
                    l.implied_probability::float AS probability_to,
                    COALESCE(f.total_matched, 0)::float AS total_matched_from,
                    COALESCE(l.total_matched, 0)::float AS total_matched_to,
                    COALESCE(l.spread, 0)::float AS spread,
                    l.seconds_to_start,
                    l.snapshot_count AS snapshots,
                    l.created_at AS latest_snapshot_at
                FROM latest_snapshot l
                JOIN first_snapshot f ON f.runner_id = l.runner_id
                JOIN markets m ON m.id = l.market_id
                JOIN runners r ON r.id = l.runner_id
                WHERE l.snapshot_count >= %s
                    AND l.created_at >= now() - (%s::text)::interval
                    AND l.seconds_to_start BETWEEN %s AND %s
                    AND l.best_back_price BETWEEN %s AND %s
                    AND COALESCE(l.total_matched, 0) >= %s
                    AND COALESCE(l.spread, 0) <= %s
                """,
                (
                    f"{settings.lookback_minutes} minutes",
                    settings.min_snapshots,
                    f"{settings.active_snapshot_minutes} minutes",
                    settings.min_seconds_to_start,
                    settings.max_seconds_to_start,
                    settings.min_odds,
                    settings.max_odds,
                    settings.min_liquidity,
                    settings.max_spread,
                ),
            )
        )


def _signals_from_row(row: dict, settings: DetectionSettings) -> List[MovementSignal]:
    """Convert a candidate row into zero or more concrete signals."""

    signals: List[MovementSignal] = []
    price_from = float(row["price_from"])
    price_to = float(row["price_to"])
    if price_from <= 0 or price_to <= 0:
        return signals

    price_move_fraction = (price_to - price_from) / price_from
    probability_move = float(row["probability_to"] or 0) - float(row["probability_from"] or 0)
    volume_delta = float(row["total_matched_to"]) - float(row["total_matched_from"])

    base_flags = {
        "lookback_minutes": settings.lookback_minutes,
        "snapshots": int(row["snapshots"]),
        "spread": float(row["spread"]),
        "seconds_to_start": int(row["seconds_to_start"]),
        "volume_delta": round(volume_delta, 2),
    }

    if price_move_fraction <= -settings.steam_move_fraction:
        signals.append(
            _build_signal(
                row=row,
                alert_type="STEAM",
                side="BACK",
                signal_strength=abs(probability_move),
                rule_flags={
                    **base_flags,
                    "price_move_fraction": round(price_move_fraction, 4),
                    "threshold": settings.steam_move_fraction,
                },
            )
        )

    if price_move_fraction >= settings.drift_move_fraction:
        signals.append(
            _build_signal(
                row=row,
                alert_type="DRIFT",
                side="LAY",
                signal_strength=abs(probability_move),
                rule_flags={
                    **base_flags,
                    "price_move_fraction": round(price_move_fraction, 4),
                    "threshold": settings.drift_move_fraction,
                },
            )
        )

    if volume_delta >= settings.volume_spike_delta:
        signals.append(
            _build_signal(
                row=row,
                alert_type="VOLUME_SPIKE",
                side="BACK",
                signal_strength=volume_delta,
                rule_flags={
                    **base_flags,
                    "threshold": settings.volume_spike_delta,
                },
            )
        )

    return signals


def _build_signal(
    row: dict,
    alert_type: str,
    side: str,
    signal_strength: float,
    rule_flags: dict,
) -> MovementSignal:
    """Build a validated signal model from a database row."""

    return MovementSignal(
        market_id=row["market_id"],
        runner_id=row["runner_id"],
        event_name=row["event_name"],
        market_name=row["market_name"],
        runner_name=row["runner_name"],
        alert_type=alert_type,
        side=side,
        price_from=row["price_from"],
        price_to=row["price_to"],
        probability_from=row["probability_from"] or 0,
        probability_to=row["probability_to"] or 0,
        total_matched_from=row["total_matched_from"],
        total_matched_to=row["total_matched_to"],
        spread=row["spread"],
        seconds_to_start=row["seconds_to_start"],
        snapshots=row["snapshots"],
        signal_strength=signal_strength,
        rule_flags=rule_flags,
        latest_snapshot_at=row["latest_snapshot_at"],
    )
