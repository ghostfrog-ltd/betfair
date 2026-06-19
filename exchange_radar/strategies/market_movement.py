"""Initial deterministic shadow strategies for market movement."""

from __future__ import annotations

from typing import List

from exchange_radar.core.config import DetectionSettings, RiskSettings
from exchange_radar.models.signals import MovementSignal
from exchange_radar.models.strategy import ShadowDecision
from exchange_radar.strategies.base import ShadowStrategy, decision_from_signal


class SteamFollowStrategy(ShadowStrategy):
    """Back steam signals when odds shorten sharply."""

    name = "steam_follow"
    version = "v1"

    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return a BACK decision for steam signals."""

        if signal.alert_type != "STEAM":
            return []
        return [
            decision_from_signal(
                signal,
                self.name,
                self.version,
                "BACK",
                min(risk_settings.max_slot_exposure, risk_settings.starting_bankroll),
                {"strategy_family": "momentum"},
            )
        ]


class SteamFollowMidWindowStrategy(ShadowStrategy):
    """Back steam signals only in the historically stronger 15-30m window."""

    name = "steam_follow_mid_window"
    version = "v1"

    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return a BACK decision for steam signals 15-30 minutes before start."""

        if signal.alert_type != "STEAM":
            return []
        if not 900 <= signal.seconds_to_start < 1800:
            return []
        return [
            decision_from_signal(
                signal,
                self.name,
                self.version,
                "BACK",
                min(risk_settings.max_slot_exposure, risk_settings.starting_bankroll),
                {"strategy_family": "momentum", "time_window": "15-30m"},
            )
        ]


class SteamFollowMidOddsStrategy(ShadowStrategy):
    """Back steam only in the historically stronger 15-30m and 6-10 odds pocket."""

    name = "steam_follow_mid_odds_6_10"
    version = "v1"

    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return a BACK decision for steam signals in the 6-10 odds pocket."""

        if signal.alert_type != "STEAM":
            return []
        if not 900 <= signal.seconds_to_start < 1800:
            return []
        if not 6.0 <= signal.price_to < 10.0:
            return []
        return [
            decision_from_signal(
                signal,
                self.name,
                self.version,
                "BACK",
                min(risk_settings.max_slot_exposure, risk_settings.starting_bankroll),
                {
                    "strategy_family": "momentum",
                    "time_window": "15-30m",
                    "odds_band": "6.0-9.99",
                },
            )
        ]


class DriftLayStrategy(ShadowStrategy):
    """Lay drift signals only when liability fits one slot."""

    name = "drift_lay"
    version = "v1"

    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return a LAY decision for drift signals if liability fits."""

        if signal.alert_type != "DRIFT":
            return []

        liability_for_full_stake = risk_settings.max_slot_exposure * max(signal.price_to - 1, 0)
        if liability_for_full_stake > risk_settings.max_slot_exposure:
            return []

        return [
            decision_from_signal(
                signal,
                self.name,
                self.version,
                "LAY",
                liability_for_full_stake,
                {"strategy_family": "momentum", "liability_checked": True},
            )
        ]


class VolumeConfirmedMomentumStrategy(ShadowStrategy):
    """Trade only volume spikes that also have a clear price direction."""

    name = "volume_confirmed_momentum"
    version = "v1"

    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return a directional decision for volume-confirmed moves."""

        if signal.alert_type != "VOLUME_SPIKE":
            return []

        price_move_fraction = (signal.price_to - signal.price_from) / signal.price_from
        if price_move_fraction <= -detection_settings.steam_move_fraction / 2:
            return [
                decision_from_signal(
                    signal,
                    self.name,
                    self.version,
                    "BACK",
                    risk_settings.max_slot_exposure,
                    {
                        "strategy_family": "volume_confirmed_momentum",
                        "price_move_fraction": round(price_move_fraction, 4),
                    },
                )
            ]

        if price_move_fraction >= detection_settings.drift_move_fraction / 2:
            liability_for_full_stake = risk_settings.max_slot_exposure * max(
                signal.price_to - 1, 0
            )
            if liability_for_full_stake <= risk_settings.max_slot_exposure:
                return [
                    decision_from_signal(
                        signal,
                        self.name,
                        self.version,
                        "LAY",
                        liability_for_full_stake,
                        {
                            "strategy_family": "volume_confirmed_momentum",
                            "price_move_fraction": round(price_move_fraction, 4),
                            "liability_checked": True,
                        },
                    )
                ]

        return []


class VolumeSpikeBackBaselineStrategy(ShadowStrategy):
    """Naive baseline that backs every volume spike.

    This is intentionally simple. It gives the fitness pipeline a dumb benchmark
    to beat, not a strategy we trust.
    """

    name = "volume_spike_back_baseline"
    version = "v1"

    def decide(
        self,
        signal: MovementSignal,
        detection_settings: DetectionSettings,
        risk_settings: RiskSettings,
    ) -> List[ShadowDecision]:
        """Return a BACK decision for every volume-spike signal."""

        if signal.alert_type != "VOLUME_SPIKE":
            return []
        return [
            decision_from_signal(
                signal,
                self.name,
                self.version,
                "BACK",
                risk_settings.max_slot_exposure,
                {"strategy_family": "baseline", "baseline_warning": "naive"},
            )
        ]


def enabled_strategies() -> List[ShadowStrategy]:
    """Return the enabled v1 shadow strategies."""

    return [
        SteamFollowStrategy(),
        SteamFollowMidWindowStrategy(),
        SteamFollowMidOddsStrategy(),
        DriftLayStrategy(),
        VolumeConfirmedMomentumStrategy(),
        VolumeSpikeBackBaselineStrategy(),
    ]
