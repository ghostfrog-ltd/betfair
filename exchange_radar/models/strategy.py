"""Pydantic models for shadow strategy decisions and fitness."""

from __future__ import annotations

from datetime import datetime
from typing import Dict, Optional

from pydantic import BaseModel


class ShadowDecision(BaseModel):
    """A simulated strategy decision produced without live execution."""

    strategy_name: str
    strategy_version: str
    market_id: int
    runner_id: int
    side: str
    entry_price: float
    proposed_exposure: float
    rule_flags: Dict[str, object]
    created_at: Optional[datetime] = None


class StrategyFitness(BaseModel):
    """Fitness score for a strategy/version over an evaluation window."""

    strategy_name: str
    strategy_version: str
    evaluation_started_at: Optional[datetime] = None
    evaluation_ended_at: Optional[datetime] = None
    sample_size: int
    simulated_profit_loss: float
    return_on_exposure: float
    max_drawdown: float
    hit_rate: float
    closing_line_value: float
    fitness_score: float
    approved_for_execution_candidate: bool
    score_components: Dict[str, object]
    created_at: Optional[datetime] = None
