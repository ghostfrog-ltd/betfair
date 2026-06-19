"""Nodes for deterministic strategy fitness scoring.

Fitness is an evidence summary for simulated shadow strategies. It is not live
betting approval; the future execution gate remains separately blocked.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Dict, List

from exchange_radar.core.config import load_fitness_settings
from exchange_radar.core.database import get_connection
from exchange_radar.models.strategy import StrategyFitness


def score_settled_strategies() -> List[StrategyFitness]:
    """Score every strategy/version with at least one settled decision."""

    strategy_keys = _load_strategy_keys()
    scores = [_score_strategy(key["strategy_name"], key["strategy_version"]) for key in strategy_keys]
    persisted_scores = [score for score in scores if score is not None]
    _persist_fitness_scores(persisted_scores)
    return persisted_scores


def _load_strategy_keys() -> List[dict]:
    """Load strategy/version pairs that have settled shadow decisions."""

    with get_connection() as conn:
        return list(
            conn.execute(
                """
                SELECT DISTINCT strategy_name, strategy_version
                FROM shadow_decisions
                WHERE settled_at IS NOT NULL
                    AND simulated_profit_loss IS NOT NULL
                ORDER BY strategy_name, strategy_version
                """
            )
        )


def _score_strategy(strategy_name: str, strategy_version: str) -> StrategyFitness:
    """Calculate deterministic fitness metrics for one strategy/version."""

    settings = load_fitness_settings()
    rows = _load_settled_decisions(strategy_name, strategy_version)
    sample_size = len(rows)
    total_pnl = sum(float(row["simulated_profit_loss"]) for row in rows)
    total_exposure = sum(float(row["proposed_exposure"]) for row in rows)
    return_on_exposure = total_pnl / total_exposure if total_exposure > 0 else 0.0
    hit_rate = (
        sum(1 for row in rows if float(row["simulated_profit_loss"]) > 0) / sample_size
        if sample_size
        else 0.0
    )
    max_drawdown = _max_drawdown([float(row["simulated_profit_loss"]) for row in rows])
    sample_factor = min(sample_size / max(settings.min_sample_size, 1), 1.0)
    profit_component = _clamp(0.5 + return_on_exposure, 0.0, 1.0)
    drawdown_component = 1.0 - _clamp(
        max_drawdown / max(total_exposure, 1.0),
        0.0,
        1.0,
    )
    closing_line_value = 0.0
    fitness_score = sample_factor * (
        0.5 * profit_component + 0.3 * hit_rate + 0.2 * drawdown_component
    )
    approved = (
        sample_size >= settings.min_sample_size
        and total_pnl > 0
        and return_on_exposure > 0
        and max_drawdown <= settings.max_drawdown_fraction * max(total_exposure, 1.0)
        and fitness_score >= settings.approval_score_threshold
    )

    score_components: Dict[str, object] = {
        "min_sample_size": settings.min_sample_size,
        "sample_factor": round(sample_factor, 6),
        "profit_component": round(profit_component, 6),
        "drawdown_component": round(drawdown_component, 6),
        "approval_score_threshold": settings.approval_score_threshold,
        "max_drawdown_fraction": settings.max_drawdown_fraction,
        "closing_line_value_note": "placeholder_until_closing_price_capture",
        "live_betting_approval": False,
    }

    return StrategyFitness(
        strategy_name=strategy_name,
        strategy_version=strategy_version,
        evaluation_started_at=rows[0]["settled_at"] if rows else None,
        evaluation_ended_at=rows[-1]["settled_at"] if rows else None,
        sample_size=sample_size,
        simulated_profit_loss=round(total_pnl, 2),
        return_on_exposure=round(return_on_exposure, 6),
        max_drawdown=round(max_drawdown, 2),
        hit_rate=round(hit_rate, 6),
        closing_line_value=closing_line_value,
        fitness_score=round(fitness_score, 6),
        approved_for_execution_candidate=approved,
        score_components=score_components,
    )


def _load_settled_decisions(strategy_name: str, strategy_version: str) -> List[dict]:
    """Load settled decisions in settlement order for fitness metrics."""

    with get_connection() as conn:
        return list(
            conn.execute(
                """
                SELECT
                    proposed_exposure,
                    simulated_profit_loss,
                    settled_at
                FROM shadow_decisions
                WHERE strategy_name = %s
                    AND strategy_version = %s
                    AND settled_at IS NOT NULL
                    AND simulated_profit_loss IS NOT NULL
                ORDER BY settled_at, id
                """,
                (strategy_name, strategy_version),
            )
        )


def _persist_fitness_scores(scores: List[StrategyFitness]) -> None:
    """Persist fitness score history for audit and Slack summaries."""

    if not scores:
        return

    with get_connection() as conn:
        for score in scores:
            conn.execute(
                """
                INSERT INTO strategy_fitness_scores (
                    strategy_name,
                    strategy_version,
                    evaluation_started_at,
                    evaluation_ended_at,
                    sample_size,
                    simulated_profit_loss,
                    return_on_exposure,
                    max_drawdown,
                    hit_rate,
                    closing_line_value,
                    fitness_score,
                    approved_for_execution_candidate,
                    score_components
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
                """,
                (
                    score.strategy_name,
                    score.strategy_version,
                    score.evaluation_started_at,
                    score.evaluation_ended_at,
                    score.sample_size,
                    Decimal(str(score.simulated_profit_loss)),
                    Decimal(str(score.return_on_exposure)),
                    Decimal(str(score.max_drawdown)),
                    Decimal(str(score.hit_rate)),
                    Decimal(str(score.closing_line_value)),
                    Decimal(str(score.fitness_score)),
                    score.approved_for_execution_candidate,
                    json.dumps(score.score_components),
                ),
            )
        conn.commit()


def _max_drawdown(pnls: List[float]) -> float:
    """Calculate maximum cumulative P/L drawdown."""

    peak = 0.0
    running = 0.0
    max_drawdown = 0.0
    for pnl in pnls:
        running += pnl
        peak = max(peak, running)
        max_drawdown = max(max_drawdown, peak - running)
    return max_drawdown


def _clamp(value: float, minimum: float, maximum: float) -> float:
    """Clamp a floating point value to a closed interval."""

    return max(minimum, min(maximum, value))
