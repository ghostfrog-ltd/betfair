"""Tests for replay and live shadow-strategy diagnostics."""

from __future__ import annotations

from datetime import datetime, timezone
import unittest

from exchange_radar.pipelines.diagnostics.live import (
    LiveStrategyComparisonReport,
    parse_strategy_key,
)
from exchange_radar.pipelines.diagnostics.pocket import (
    Contribution,
    calculate_concentration,
    minimum_candidacy_warnings,
    temporal_halves,
)
from exchange_radar.pipelines.diagnostics.performance import (
    PerformanceBucket,
    diagnostic_dimension_keys,
    format_bucket_lines,
    meeting_from_event_name,
    race_type_from_market_name,
    record_bucket,
    volume_band,
)


class DiagnosticsTest(unittest.TestCase):
    """Verify diagnostic grouping and report calculations."""

    def test_meeting_from_event_name_removes_dates_and_duplicate_venue(self) -> None:
        """Meeting labels should be stable across live and historical imports."""

        self.assertEqual(
            meeting_from_event_name("Gold Coast (AUS) 20th Jun"),
            "Gold Coast (AUS)",
        )
        self.assertEqual(
            meeting_from_event_name("Townsville Townsville (AUS) 25th May"),
            "Townsville (AUS)",
        )

    def test_race_type_from_market_name_extracts_common_types(self) -> None:
        """Race-type labels should come from deterministic market-name parsing."""

        self.assertEqual(race_type_from_market_name("R6 1300m Mdn"), "Mdn")
        self.assertEqual(race_type_from_market_name("R5 1100m CL2"), "CL2")
        self.assertEqual(race_type_from_market_name("R8 1720m Pace M"), "Pace")

    def test_diagnostic_keys_cover_required_dimensions(self) -> None:
        """One decision should produce all required diagnostic dimensions."""

        keys = diagnostic_dimension_keys(
            strategy_key="steam_follow:v1",
            event_name="Ascot 19th Jun",
            market_name="R3 1200m Hcap",
            entry_price=7.2,
            seconds_to_start=1200,
            runner_count=12,
            total_matched=750.0,
        )

        self.assertEqual(keys["meeting"], "Ascot")
        self.assertEqual(keys["race_type"], "Hcap")
        self.assertEqual(keys["market_type"], "WIN (inferred)")
        self.assertEqual(keys["time_to_off"], "15-30m")
        self.assertEqual(keys["odds_band"], "6.0-9.99")
        self.assertEqual(keys["runner_count"], "12 runners")
        self.assertEqual(keys["volume_band"], "500-1,999")

    def test_performance_bucket_tracks_risk_metrics_and_distinct_counts(self) -> None:
        """Buckets should expose sample, P/L, returns, drawdown, and counts."""

        bucket = PerformanceBucket()
        bucket.record("won", 20.0, 10.0, market_id=1, runner_id=10)
        bucket.record("lost", -10.0, 10.0, market_id=1, runner_id=11)
        bucket.record("lost", -10.0, 10.0, market_id=2, runner_id=12)
        bucket.record("won", 5.0, 10.0, market_id=2, runner_id=12)

        self.assertEqual(bucket.decisions, 4)
        self.assertEqual(bucket.settled_market_count, 2)
        self.assertEqual(bucket.settled_runner_count, 3)
        self.assertAlmostEqual(bucket.win_rate, 0.5)
        self.assertAlmostEqual(bucket.average_return, 0.125)
        self.assertAlmostEqual(bucket.max_drawdown, 20.0)
        self.assertAlmostEqual(bucket.worst_loss_cluster, -20.0)

    def test_record_bucket_and_format_lines_include_required_metrics(self) -> None:
        """Formatted diagnostics should include the acceptance metrics."""

        buckets = {}
        record_bucket(
            buckets,
            "steam_follow:v1 / Hcap",
            outcome="lost",
            pnl=-10.0,
            exposure=10.0,
            market_id=1,
            runner_id=2,
        )
        line = format_bucket_lines(buckets)[0]

        self.assertIn("sample 1", line)
        self.assertIn("P/L -10.00", line)
        self.assertIn("win 0.0%", line)
        self.assertIn("avg return -100.0%", line)
        self.assertIn("max DD 10.00", line)
        self.assertIn("markets 1", line)
        self.assertIn("runners 1", line)

    def test_live_report_delta_mentions_different_sample_sizes(self) -> None:
        """The live comparison report should avoid implying paired samples."""

        report = LiveStrategyComparisonReport(
            strategy_key="steam_follow_mid_odds_6_10:v1",
            baseline_key="steam_follow:v1",
            start=None,
            end=None,
            target_first_seen=None,
        )
        report.by_strategy["steam_follow_mid_odds_6_10:v1"] = PerformanceBucket()
        report.by_strategy["steam_follow:v1"] = PerformanceBucket()
        report.by_strategy["steam_follow_mid_odds_6_10:v1"].record(
            "lost",
            -10.0,
            10.0,
            market_id=1,
            runner_id=1,
        )
        report.by_strategy["steam_follow:v1"].record(
            "won",
            20.0,
            10.0,
            market_id=2,
            runner_id=2,
        )

        text = report.to_text()

        self.assertIn("target minus baseline", text)
        self.assertIn("sample sizes differ", text)
        self.assertIn("No paper trading", text)

    def test_parse_strategy_key_requires_name_and_version(self) -> None:
        """CLI strategy keys should be explicit and auditable."""

        self.assertEqual(parse_strategy_key("steam_follow:v1"), ("steam_follow", "v1"))
        with self.assertRaises(ValueError):
            parse_strategy_key("steam_follow")

    def test_volume_band_handles_missing_and_large_values(self) -> None:
        """Volume buckets should not invent precision when data is absent."""

        self.assertEqual(volume_band(None), "unknown volume")
        self.assertEqual(volume_band(0), "0/no volume")
        self.assertEqual(volume_band(12000), "10,000+")

    def test_concentration_marks_top_heavy_profit_as_fragile(self) -> None:
        """Pocket profit should be fragile when one market dominates net P/L."""

        contributions = []
        for index, pnl in enumerate([60.0, 20.0, 10.0, 10.0], start=1):
            item = Contribution(key=str(index), label=f"market {index}")
            item.pnl = pnl
            contributions.append(item)

        concentration = calculate_concentration(contributions)

        self.assertAlmostEqual(concentration.percentages[1], 0.6)
        self.assertAlmostEqual(concentration.percentages[3], 0.9)
        self.assertTrue(concentration.is_fragile)

    def test_temporal_halves_split_by_created_time(self) -> None:
        """Temporal validation should compare first and second decision halves."""

        rows = [
            _row(1, "2026-06-01T10:00:00+00:00", -10.0),
            _row(2, "2026-06-01T11:00:00+00:00", -10.0),
            _row(3, "2026-06-01T12:00:00+00:00", 20.0),
            _row(4, "2026-06-01T13:00:00+00:00", 20.0),
        ]

        first, second = temporal_halves(rows)

        self.assertEqual(first.decisions, 2)
        self.assertEqual(second.decisions, 2)
        self.assertEqual(first.pnl, -20.0)
        self.assertEqual(second.pnl, 40.0)

    def test_minimum_candidacy_warnings_are_diagnostic_fragile_unstable(self) -> None:
        """Warnings should block treating a tiny concentrated pocket as real."""

        pocket = PerformanceBucket()
        pocket.record("won", 60.0, 10.0, market_id=1, runner_id=1)
        pocket.record("lost", -10.0, 10.0, market_id=2, runner_id=2)
        first_half = PerformanceBucket()
        first_half.record("lost", -10.0, 10.0, market_id=2, runner_id=2)
        second_half = PerformanceBucket()
        second_half.record("won", 60.0, 10.0, market_id=1, runner_id=1)
        contributions = []
        item = Contribution(key="1", label="market 1")
        item.pnl = 60.0
        contributions.append(item)
        item = Contribution(key="2", label="market 2")
        item.pnl = -10.0
        contributions.append(item)
        concentration = calculate_concentration(contributions)
        week_1 = PerformanceBucket()
        week_1.record("lost", -10.0, 10.0, market_id=2, runner_id=2)
        week_2 = PerformanceBucket()
        week_2.record("won", 60.0, 10.0, market_id=1, runner_id=1)

        warnings = minimum_candidacy_warnings(
            pocket=pocket,
            concentration=concentration,
            first_half=first_half,
            second_half=second_half,
            weekly_buckets={"2026-W22": week_1, "2026-W23": week_2},
        )

        self.assertTrue(any("diagnostic only" in warning for warning in warnings))
        self.assertTrue(any("fragile" in warning for warning in warnings))
        self.assertTrue(any("only one half" in warning for warning in warnings))
        self.assertTrue(any("only one weekly" in warning for warning in warnings))


def _row(row_id: int, created_at: str, pnl: float) -> dict:
    outcome = "won" if pnl > 0 else "lost"
    return {
        "id": row_id,
        "created_at": datetime.fromisoformat(created_at).astimezone(timezone.utc),
        "outcome": outcome,
        "simulated_profit_loss": pnl,
        "proposed_exposure": 10.0,
        "market_id": row_id,
        "runner_id": row_id + 100,
    }


if __name__ == "__main__":
    unittest.main()
