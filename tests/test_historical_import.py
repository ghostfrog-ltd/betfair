"""Tests for Betfair historical stream parsing helpers."""

from __future__ import annotations

import unittest

from exchange_radar.pipelines.historical.nodes import (
    HistoricalMarketState,
    _apply_market_definition,
    _apply_runner_change,
    _market_matches,
    _published_at,
)
from exchange_radar.pipelines.historical.replay import (
    ReplayBucket,
    _closing_line_value,
)


class HistoricalImportTest(unittest.TestCase):
    """Verify historical stream messages normalize into importer state."""

    def test_market_definition_sets_horse_racing_win_metadata(self) -> None:
        """Market definitions should provide market and runner metadata."""

        market = HistoricalMarketState("1.234")
        _apply_market_definition(
            market,
            {
                "eventTypeId": "7",
                "marketType": "WIN",
                "marketTime": "2026-01-01T12:00:00.000Z",
                "venue": "Kempton",
                "name": "Winner",
                "status": "OPEN",
                "runners": [
                    {"id": 111, "name": "Midnight Runner", "sortPriority": 1}
                ],
            },
        )

        self.assertTrue(_market_matches(market, "WIN", "7"))
        self.assertEqual(market.event_name, "Kempton")
        self.assertEqual(market.market_name, "Winner")
        self.assertEqual(market.runner_names["111"], "Midnight Runner")

    def test_runner_change_tracks_latest_prices(self) -> None:
        """Runner changes should update best prices, last traded price, and volume."""

        market = HistoricalMarketState("1.234")
        market.runner_names["111"] = "Midnight Runner"

        changed = _apply_runner_change(
            market,
            {
                "id": 111,
                "batb": [[0, 5.5, 12.0]],
                "batl": [[0, 5.6, 20.0]],
                "ltp": 5.55,
                "tv": 1500.0,
            },
        )

        self.assertTrue(changed)
        state = market.runner_prices["111"]
        self.assertEqual(state.best_back_price, 5.5)
        self.assertEqual(state.best_lay_price, 5.6)
        self.assertEqual(state.last_traded_price, 5.55)
        self.assertEqual(state.total_matched, 1500.0)

    def test_published_at_reads_epoch_milliseconds(self) -> None:
        """Stream publish time should be converted from epoch milliseconds."""

        published_at = _published_at({"pt": 1766988791945})

        self.assertEqual(published_at.isoformat(), "2025-12-29T06:13:11.945000+00:00")

    def test_closing_line_value_direction(self) -> None:
        """CLV should be positive when the closing price moves in our favor."""

        self.assertAlmostEqual(_closing_line_value("BACK", 8.0, 6.0), 0.0416666667)
        self.assertAlmostEqual(_closing_line_value("LAY", 4.0, 5.0), 0.05)
        self.assertLess(_closing_line_value("BACK", 6.0, 8.0), 0)

    def test_replay_bucket_averages_closing_line_value(self) -> None:
        """Replay buckets should average only available CLV observations."""

        bucket = ReplayBucket()
        bucket.record("won", 10.0, 10.0, 0.04)
        bucket.record("lost", -10.0, 10.0, None)
        bucket.record("lost", -10.0, 10.0, -0.02)

        self.assertEqual(bucket.decisions, 3)
        self.assertAlmostEqual(bucket.average_closing_line_value, 0.01)


if __name__ == "__main__":
    unittest.main()
