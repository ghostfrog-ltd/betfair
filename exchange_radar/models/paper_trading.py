"""Pydantic contracts for simulated trade settlement.

These models describe read-only settlement results. They never represent real
orders or real-money Betfair account state.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import BaseModel


class SettlementResult(BaseModel):
    """A deterministic simulated settlement for one runner decision."""

    market_id: int
    runner_id: int
    runner_status: str
    outcome: str
    exit_price: Optional[float]
    simulated_profit_loss: float


class SettlementSummary(BaseModel):
    """Counts produced by one settlement pipeline run."""

    markets_checked: int = 0
    closed_markets: int = 0
    paper_trades_settled: int = 0
    shadow_decisions_settled: int = 0
