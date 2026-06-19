"""Alerting workflow nodes for Slack and paper-trade creation."""

from __future__ import annotations

import json
from decimal import Decimal
from typing import List, Optional

from exchange_radar.core.config import (
    load_alert_settings,
    load_detection_settings,
    load_risk_settings,
)
from exchange_radar.core.database import get_connection
from exchange_radar.models.signals import MovementSignal
from exchange_radar.services.slack import SlackError, SlackNotifier


def process_signals(signals: List[MovementSignal]) -> int:
    """Persist new signal alerts, create paper trades, and notify Slack."""

    created = 0
    alert_settings = load_alert_settings()
    notifier = SlackNotifier()
    for signal in signals:
        if not _alert_type_enabled(signal.alert_type, alert_settings.enabled_types):
            continue

        if _recent_duplicate_exists(signal):
            continue

        message = _format_signal_message(signal)
        alert_id = _create_alert(signal, message)
        _create_paper_trade(alert_id, signal)

        try:
            notifier.send_text(message)
            _update_alert_status(alert_id, "sent")
        except SlackError as exc:
            _update_alert_status(alert_id, "failed", str(exc)[:300])

        created += 1

    return created


def _alert_type_enabled(alert_type: str, enabled_types: set[str]) -> bool:
    """Return whether a detector signal may create an operator alert."""

    return alert_type.upper() in enabled_types


def _recent_duplicate_exists(signal: MovementSignal) -> bool:
    """Check whether this runner/type has alerted inside the dedupe window."""

    settings = load_detection_settings()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT 1
            FROM alerts
            WHERE market_id = %s
                AND runner_id = %s
                AND alert_type = %s
                AND created_at >= now() - (%s::text)::interval
            LIMIT 1
            """,
            (
                signal.market_id,
                signal.runner_id,
                signal.alert_type,
                f"{settings.alert_dedupe_minutes} minutes",
            ),
        ).fetchone()
    return row is not None


def _create_alert(signal: MovementSignal, message: str) -> int:
    """Persist a signal alert before external notification."""

    with get_connection() as conn:
        row = conn.execute(
            """
            INSERT INTO alerts (
                market_id,
                runner_id,
                alert_type,
                message,
                signal_strength,
                price_from,
                price_to,
                probability_from,
                probability_to,
                rule_flags,
                notification_status
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb, 'pending')
            RETURNING id
            """,
            (
                signal.market_id,
                signal.runner_id,
                signal.alert_type,
                message,
                signal.signal_strength,
                signal.price_from,
                signal.price_to,
                signal.probability_from,
                signal.probability_to,
                json.dumps(signal.rule_flags),
            ),
        ).fetchone()
        conn.commit()
        return row["id"]


def _create_paper_trade(alert_id: int, signal: MovementSignal) -> None:
    """Create a simulated paper trade if it fits the active risk envelope."""

    detection_settings = load_detection_settings()
    risk_settings = load_risk_settings()
    fake_stake = min(detection_settings.fake_stake, risk_settings.max_slot_exposure)
    slot_exposure = _slot_exposure(signal.side, fake_stake, signal.price_to)

    if slot_exposure > risk_settings.max_slot_exposure:
        _record_paper_trade_block(alert_id, "slot_exposure_limit", slot_exposure)
        return

    if not _has_available_risk_slot(slot_exposure):
        _record_paper_trade_block(alert_id, "active_exposure_limit", slot_exposure)
        return

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO paper_trades (
                alert_id,
                market_id,
                runner_id,
                side,
                fake_stake,
                entry_price
            )
            VALUES (%s, %s, %s, %s, %s, %s)
            """,
            (
                alert_id,
                signal.market_id,
                signal.runner_id,
                signal.side,
                fake_stake,
                signal.price_to,
            ),
        )
        conn.commit()


def _has_available_risk_slot(new_exposure: float) -> bool:
    """Check active simulated slots and exposure before creating a paper trade."""

    risk_settings = load_risk_settings()
    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT
                count(*) AS open_slots,
                COALESCE(sum(
                    CASE
                        WHEN side = 'LAY' THEN fake_stake * GREATEST(entry_price - 1, 0)
                        ELSE fake_stake
                    END
                ), 0) AS open_exposure
            FROM paper_trades
            WHERE settled_at IS NULL
            """
        ).fetchone()
        pnl_row = conn.execute(
            """
            SELECT COALESCE(sum(simulated_profit_loss), 0) AS settled_pnl
            FROM paper_trades
            WHERE settled_at IS NOT NULL
            """
        ).fetchone()

    open_slots = int(row["open_slots"])
    open_exposure = float(row["open_exposure"])
    available_bankroll = risk_settings.starting_bankroll + float(pnl_row["settled_pnl"])
    effective_total_exposure = min(risk_settings.max_total_exposure, available_bankroll)
    effective_slots = min(
        risk_settings.max_active_slots,
        int(effective_total_exposure // risk_settings.max_slot_exposure),
    )

    if effective_slots <= 0:
        return False

    return (
        open_slots < effective_slots
        and open_exposure + new_exposure <= effective_total_exposure
    )


def _slot_exposure(side: str, stake: float, price: float) -> float:
    """Calculate simulated exposure, using liability for LAY trades."""

    if side == "LAY":
        return stake * max(price - 1, 0)
    return stake


def _record_paper_trade_block(alert_id: int, reason: str, exposure: float) -> None:
    """Record why a signal did not receive a paper-trade slot."""

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE alerts
            SET rule_flags = rule_flags || jsonb_build_object(
                'paper_trade_blocked', true,
                'paper_trade_block_reason', %s::text,
                'paper_trade_requested_exposure', %s::numeric
            )
            WHERE id = %s
            """,
            (reason, Decimal(str(round(exposure, 2))), alert_id),
        )
        conn.commit()


def _update_alert_status(
    alert_id: int, status: str, error_summary: Optional[str] = None
) -> None:
    """Update Slack notification status for an alert."""

    with get_connection() as conn:
        if error_summary:
            conn.execute(
                """
                UPDATE alerts
                SET notification_status = %s,
                    rule_flags = rule_flags || jsonb_build_object('slack_error', %s::text)
                WHERE id = %s
                """,
                (status, error_summary, alert_id),
            )
        else:
            conn.execute(
                "UPDATE alerts SET notification_status = %s WHERE id = %s",
                (status, alert_id),
            )
        conn.commit()


def _format_signal_message(signal: MovementSignal) -> str:
    """Render a Slack-safe inspection message for a signal."""

    probability_from = signal.probability_from * 100
    probability_to = signal.probability_to * 100
    minutes_to_start = max(signal.seconds_to_start, 0) // 60
    volume_delta = signal.total_matched_to - signal.total_matched_from

    return (
        f"*{signal.alert_type} ALERT - inspect this market*\n"
        f"Race: {signal.event_name} / {signal.market_name}\n"
        f"Runner: {signal.runner_name}\n"
        f"Price: {signal.price_from:.2f} -> {signal.price_to:.2f}\n"
        f"Implied probability: {probability_from:.1f}% -> {probability_to:.1f}%\n"
        f"Volume delta: {volume_delta:.2f}\n"
        f"Spread: {signal.spread:.2f}\n"
        f"Time to start: {minutes_to_start} minutes\n"
        f"Paper trade: {signal.side} {signal.price_to:.2f}\n"
        "Action: Inspect market"
    )
