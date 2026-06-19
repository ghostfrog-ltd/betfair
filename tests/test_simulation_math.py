"""Tests for deterministic simulated betting maths."""

from __future__ import annotations

import unittest

from exchange_radar.pipelines.fitness.nodes import _max_drawdown
from exchange_radar.pipelines.paper_trading.nodes import (
    shadow_stake_from_exposure,
    simulated_profit_loss,
)


class SimulationMathTest(unittest.TestCase):
    """Verify paper-trading formulas used by settlement and fitness."""

    def test_back_win_and_loss(self) -> None:
        """BACK settlement should win odds profit and lose stake."""

        self.assertEqual(simulated_profit_loss("BACK", 10, 4.0, "WINNER"), ("won", 30.0))
        self.assertEqual(simulated_profit_loss("BACK", 10, 4.0, "LOSER"), ("lost", -10.0))

    def test_lay_win_and_loss(self) -> None:
        """LAY settlement should win stake and lose liability."""

        self.assertEqual(simulated_profit_loss("LAY", 10, 4.0, "LOSER"), ("won", 10.0))
        self.assertEqual(simulated_profit_loss("LAY", 10, 4.0, "WINNER"), ("lost", -30.0))

    def test_shadow_lay_stake_from_liability(self) -> None:
        """Shadow LAY exposure is stored as liability and converted to stake."""

        self.assertEqual(shadow_stake_from_exposure("LAY", 3.0, 10.0), 5.0)

    def test_max_drawdown(self) -> None:
        """Drawdown should measure peak-to-trough cumulative P/L."""

        self.assertEqual(_max_drawdown([10.0, -4.0, -9.0, 3.0]), 13.0)


if __name__ == "__main__":
    unittest.main()
