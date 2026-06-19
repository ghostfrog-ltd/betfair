"""Tests for Slack simulated outcome digest formatting."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
import unittest
from zoneinfo import ZoneInfo

from exchange_radar.services.outcomes import _format_digest_message


class OutcomeAlertTest(unittest.TestCase):
    """Verify simulated outcome digests stay factual and concise."""

    def test_format_digest_message(self) -> None:
        """Digest messages should summarize strategy results, not list every bet."""

        london = ZoneInfo("Europe/London")
        message = _format_digest_message(
            datetime(2026, 5, 30, 9, 0, tzinfo=london),
            datetime(2026, 5, 30, 10, 0, tzinfo=london),
            {
                "total_settled": 12,
                "won": 4,
                "lost": 8,
                "void": 0,
                "pnl": Decimal("-42.50"),
                "strategies": [
                    {
                        "strategy": "steam_follow:v1",
                        "settled": 12,
                        "won": 4,
                        "lost": 8,
                        "pnl": Decimal("-42.50"),
                    }
                ],
                "open_positions": [
                    {"strategy": "volume_spike_back_baseline:v1", "open": 3}
                ],
            },
        )

        self.assertIn("hourly simulated outcome digest", message)
        self.assertIn("Settled: 12 | W/L/V: 4/8/0 | Simulated P/L: -42.50", message)
        self.assertIn("steam_follow:v1: 12 settled, W/L 4/8, P/L -42.50", message)
        self.assertIn("volume_spike_back_baseline:v1: 3 open", message)
        self.assertIn("No real Betfair orders were placed", message)


if __name__ == "__main__":
    unittest.main()
