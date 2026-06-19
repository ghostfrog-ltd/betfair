"""Base interfaces and helpers for shadow strategies."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import List

from exchange_radar.core.config import DetectionSettings, RiskSettings
from exchange_radar.models.signals import MovementSignal
from exchange_radar.models.strategy import ShadowDecision


class ShadowStrategy(ABC):
    """Interface for simulated strategies that never place live bets."""

    name: str
    version: str

    @abstractmethod
    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return zero or more simulated decisions for a signal."""


def decision_from_signal(
    signal: MovementSignal,
    strategy_name: str,
    strategy_version: str,
    side: str,
    proposed_exposure: float,
    extra_flags: dict,
) -> ShadowDecision:
    """Create a validated shadow decision from a movement signal."""

    return ShadowDecision(
        strategy_name=strategy_name,
        strategy_version=strategy_version,
        market_id=signal.market_id,
        runner_id=signal.runner_id,
        side=side,
        entry_price=signal.price_to,
        proposed_exposure=proposed_exposure,
        rule_flags={
            **signal.rule_flags,
            **extra_flags,
            "source_alert_type": signal.alert_type,
            "source_signal_strength": signal.signal_strength,
        },
    )
