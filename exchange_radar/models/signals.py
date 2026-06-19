"""Pydantic models for detected market movement signals."""

from __future__ import annotations

from datetime import datetime
from typing import Dict

from pydantic import BaseModel


class MovementSignal(BaseModel):
    """A deterministic market movement signal ready for alerting."""

    market_id: int
    runner_id: int
    event_name: str
    market_name: str
    runner_name: str
    alert_type: str
    side: str
    price_from: float
    price_to: float
    probability_from: float
    probability_to: float
    total_matched_from: float
    total_matched_to: float
    spread: float
    seconds_to_start: int
    snapshots: int
    signal_strength: float
    rule_flags: Dict[str, object]
    latest_snapshot_at: datetime

    def dedupe_key(self) -> str:
        """Return a stable key for duplicate suppression."""

        return f"{self.alert_type}:{self.market_id}:{self.runner_id}"
