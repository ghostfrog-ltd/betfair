"""Nodes for running and persisting shadow strategy decisions."""

from __future__ import annotations

import json
from typing import List

from exchange_radar.core.config import load_detection_settings, load_risk_settings
from exchange_radar.core.database import get_connection
from exchange_radar.models.signals import MovementSignal
from exchange_radar.models.strategy import ShadowDecision
from exchange_radar.strategies.market_movement import enabled_strategies


def run_shadow_strategies(signals: List[MovementSignal]) -> List[ShadowDecision]:
    """Run all enabled strategies against movement signals."""

    detection_settings = load_detection_settings()
    risk_settings = load_risk_settings()
    decisions: List[ShadowDecision] = []

    for signal in signals:
        for strategy in enabled_strategies():
            decisions.extend(strategy.decide(signal, detection_settings, risk_settings))

    return decisions


def persist_shadow_decisions(decisions: List[ShadowDecision]) -> int:
    """Persist shadow decisions and return the inserted count."""

    inserted = 0
    with get_connection() as conn:
        for decision in decisions:
            row = conn.execute(
                """
                INSERT INTO shadow_decisions (
                    strategy_name,
                    strategy_version,
                    market_id,
                    runner_id,
                    side,
                    entry_price,
                    proposed_exposure,
                    rule_flags
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                ON CONFLICT DO NOTHING
                RETURNING id
                """,
                (
                    decision.strategy_name,
                    decision.strategy_version,
                    decision.market_id,
                    decision.runner_id,
                    decision.side,
                    decision.entry_price,
                    decision.proposed_exposure,
                    json.dumps(decision.rule_flags),
                ),
            ).fetchone()
            if row:
                inserted += 1
        conn.commit()

    return inserted
