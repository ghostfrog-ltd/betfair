"""Anti-overfit validation for diagnostic strategy pockets.

The report in this module reads settled shadow-decision evidence only. It never
creates paper trades, sends Slack alerts, or changes execution-candidate rules.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from statistics import median
from typing import Optional

from exchange_radar.core.database import get_connection
from exchange_radar.pipelines.diagnostics.live import (
    DEFAULT_BASELINE_STRATEGY,
    DEFAULT_TARGET_STRATEGY,
    LIVE_OUT_OF_SAMPLE_FLOOR,
    parse_strategy_key,
)
from exchange_radar.pipelines.diagnostics.performance import (
    PerformanceBucket,
    diagnostic_dimension_keys,
    format_bucket_lines,
    record_bucket,
)


DEFAULT_MIN_VOLUME = 2000.0
DEFAULT_MAX_VOLUME = 10000.0
MIN_DIAGNOSTIC_SAMPLE = 300
FRAGILE_TOP_1_THRESHOLD = 0.50
FRAGILE_TOP_3_THRESHOLD = 0.80
RANDOM_BASELINE_NAMES = {
    "random",
    "random_baseline",
    "no_signal",
    "no_signal_baseline",
}


@dataclass
class Contribution:
    """Aggregated P/L contribution for one market or runner."""

    key: str
    label: str
    decisions: int = 0
    won: int = 0
    lost: int = 0
    void: int = 0
    pnl: float = 0.0

    def record(self, outcome: str, pnl: float) -> None:
        """Add one settled decision to this contribution."""

        self.decisions += 1
        normalized = (outcome or "").lower()
        if normalized == "won":
            self.won += 1
        elif normalized == "lost":
            self.lost += 1
        elif normalized == "void":
            self.void += 1
        self.pnl += float(pnl)


@dataclass
class ConcentrationCheck:
    """Profit concentration percentages by top market count."""

    total_profit: float
    percentages: dict[int, float]

    @property
    def is_fragile(self) -> bool:
        """Return whether profit is too concentrated in top markets."""

        return (
            self.percentages.get(1, 0.0) >= FRAGILE_TOP_1_THRESHOLD
            or self.percentages.get(3, 0.0) >= FRAGILE_TOP_3_THRESHOLD
        )


@dataclass
class ProfitShape:
    """Describe whether profit is broad-based or cluster-driven."""

    gross_profit: float
    gross_loss: float
    profitable_decisions: int
    losing_decisions: int
    average_win: float
    median_win: float
    largest_win: float
    largest_loss: float
    top_5_wins_share: float
    profitable_markets: int
    losing_markets: int

    def to_text(self) -> str:
        """Format profit-shape evidence for CLI output."""

        return (
            f"gross profit {self.gross_profit:+.2f}, gross loss {self.gross_loss:+.2f}, "
            f"profitable decisions {self.profitable_decisions}, losing decisions {self.losing_decisions}, "
            f"avg win {self.average_win:.2f}, median win {self.median_win:.2f}, "
            f"largest win {self.largest_win:.2f}, largest loss {self.largest_loss:.2f}, "
            f"top 5 wins share {self.top_5_wins_share:.1%}, "
            f"profitable markets {self.profitable_markets}, losing markets {self.losing_markets}"
        )


@dataclass
class PocketValidationReport:
    """Human-readable anti-overfit validation for one diagnostic pocket."""

    strategy_key: str
    baseline_key: str
    min_volume: float
    max_volume: float
    start: Optional[datetime]
    end: Optional[str]
    diagnostic_limit: int = 12
    pocket: PerformanceBucket = field(default_factory=PerformanceBucket)
    same_strategy_outside: PerformanceBucket = field(default_factory=PerformanceBucket)
    baseline_same_band: PerformanceBucket = field(default_factory=PerformanceBucket)
    random_baseline: Optional[PerformanceBucket] = None
    random_baseline_key: Optional[str] = None
    no_signal_baseline_note: str = "not available: no persisted random/no-signal baseline strategy was found"
    by_date: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_week: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_meeting: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_race_type: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_time_to_off: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_odds_band: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_runner_count: dict[str, PerformanceBucket] = field(default_factory=dict)
    by_market_type: dict[str, PerformanceBucket] = field(default_factory=dict)
    market_contributions: dict[str, Contribution] = field(default_factory=dict)
    runner_contributions: dict[str, Contribution] = field(default_factory=dict)
    first_half: PerformanceBucket = field(default_factory=PerformanceBucket)
    second_half: PerformanceBucket = field(default_factory=PerformanceBucket)
    concentration: ConcentrationCheck = field(
        default_factory=lambda: ConcentrationCheck(0.0, {1: 0.0, 3: 0.0, 5: 0.0, 10: 0.0})
    )
    profit_shape: ProfitShape = field(
        default_factory=lambda: ProfitShape(0.0, 0.0, 0, 0, 0.0, 0.0, 0.0, 0.0, 0.0, 0, 0)
    )
    warnings: list[str] = field(default_factory=list)

    @property
    def volume_label(self) -> str:
        """Return the human label for the pocket volume band."""

        return f"{self.min_volume:,.0f}-{self.max_volume - 1:,.0f}"

    def to_text(self) -> str:
        """Format the pocket validation report for CLI output."""

        random_line = self.no_signal_baseline_note
        if self.random_baseline and self.random_baseline_key:
            random_line = _comparison_line(self.random_baseline_key, self.random_baseline)

        lines = [
            "Pocket anti-overfit validation",
            f"Strategy: {self.strategy_key}",
            f"Pocket: liquidity/volume {self.volume_label}",
            f"Broader baseline: {self.baseline_key}",
            f"Live floor: {LIVE_OUT_OF_SAMPLE_FLOOR}",
            f"Window: {self.start or 'no target decisions'} to {self.end or 'latest'}",
            "",
            "Minimum-candidacy warnings:",
            *(f"- {warning}" for warning in self.warnings),
            "",
            "Pocket summary:",
            _comparison_line(self.strategy_key, self.pocket),
            "",
            "Comparison controls:",
            _comparison_line(f"{self.strategy_key} outside {self.volume_label}", self.same_strategy_outside),
            _comparison_line(f"{self.baseline_key} inside {self.volume_label}", self.baseline_same_band),
            f"- random/no-signal baseline: {random_line}",
            "",
            "Profit shape:",
            f"- {self.profit_shape.to_text()}",
            "",
            "Market profit concentration:",
            *self._concentration_lines(),
            "",
            "Temporal stability:",
            _comparison_line("first half", self.first_half),
            _comparison_line("second half", self.second_half),
            "",
            "By date:",
            *format_bucket_lines(self.by_date, limit=self.diagnostic_limit),
            "",
            "By week:",
            *format_bucket_lines(self.by_week, limit=self.diagnostic_limit),
            "",
            "By meeting:",
            *format_bucket_lines(self.by_meeting, limit=self.diagnostic_limit),
            "",
            "By race type:",
            *format_bucket_lines(self.by_race_type, limit=self.diagnostic_limit),
            "",
            "By time-to-off bucket:",
            *format_bucket_lines(self.by_time_to_off, limit=self.diagnostic_limit),
            "",
            "By odds band:",
            *format_bucket_lines(self.by_odds_band, limit=self.diagnostic_limit),
            "",
            "By runner count:",
            *format_bucket_lines(self.by_runner_count, limit=self.diagnostic_limit),
            "",
            "By market type:",
            *format_bucket_lines(self.by_market_type, limit=self.diagnostic_limit),
            "",
            "Top markets by profit:",
            *format_contribution_lines(top_contributions(self.market_contributions, reverse=True)),
            "",
            "Top markets by loss:",
            *format_contribution_lines(top_contributions(self.market_contributions, reverse=False)),
            "",
            "Top runners by profit:",
            *format_contribution_lines(top_contributions(self.runner_contributions, reverse=True)),
            "",
            "Top runners by loss:",
            *format_contribution_lines(top_contributions(self.runner_contributions, reverse=False)),
            "",
            "Validation is diagnostic only. No paper trading, Slack inspection alerts, parameter tuning, or execution-candidate rules were changed.",
        ]
        return "\n".join(lines)

    def _concentration_lines(self) -> list[str]:
        if self.concentration.total_profit <= 0:
            return ["- not applicable: pocket net P/L is not positive"]
        return [
            (
                f"- top {count} market(s): {percentage:.1%} of net pocket profit"
            )
            for count, percentage in sorted(self.concentration.percentages.items())
        ]


def validate_volume_pocket(
    strategy_key: str = DEFAULT_TARGET_STRATEGY,
    baseline_key: str = DEFAULT_BASELINE_STRATEGY,
    min_volume: float = DEFAULT_MIN_VOLUME,
    max_volume: float = DEFAULT_MAX_VOLUME,
    start: Optional[str] = None,
    end: Optional[str] = None,
    diagnostic_limit: int = 12,
) -> PocketValidationReport:
    """Validate a live strategy volume pocket against overfit failure modes."""

    target_name, target_version = parse_strategy_key(strategy_key)
    baseline_name, baseline_version = parse_strategy_key(baseline_key)
    first_seen = _load_first_target_seen(target_name, target_version, start, end)
    report = PocketValidationReport(
        strategy_key=strategy_key,
        baseline_key=baseline_key,
        min_volume=min_volume,
        max_volume=max_volume,
        start=first_seen,
        end=end,
        diagnostic_limit=diagnostic_limit,
    )
    if first_seen is None:
        report.warnings.append("diagnostic only: no settled target decisions found")
        return report

    target_rows = _load_strategy_rows(target_name, target_version, first_seen, end)
    baseline_rows = _load_strategy_rows(baseline_name, baseline_version, first_seen, end)
    random_key, random_rows = _load_random_baseline_rows(first_seen, end)

    pocket_rows = [row for row in target_rows if _in_volume_pocket(row, min_volume, max_volume)]
    outside_rows = [row for row in target_rows if not _in_volume_pocket(row, min_volume, max_volume)]
    baseline_pocket_rows = [
        row for row in baseline_rows if _in_volume_pocket(row, min_volume, max_volume)
    ]

    _record_comparison_rows(report.pocket, pocket_rows)
    _record_comparison_rows(report.same_strategy_outside, outside_rows)
    _record_comparison_rows(report.baseline_same_band, baseline_pocket_rows)
    if random_rows:
        report.random_baseline_key = random_key
        report.random_baseline = PerformanceBucket()
        _record_comparison_rows(
            report.random_baseline,
            [row for row in random_rows if _in_volume_pocket(row, min_volume, max_volume)],
        )

    for row in pocket_rows:
        _record_pocket_row(report, row)

    report.concentration = calculate_concentration(report.market_contributions.values())
    report.first_half, report.second_half = temporal_halves(pocket_rows)
    report.profit_shape = profit_shape(pocket_rows, report.market_contributions.values())
    report.warnings = minimum_candidacy_warnings(
        pocket=report.pocket,
        concentration=report.concentration,
        first_half=report.first_half,
        second_half=report.second_half,
        weekly_buckets=report.by_week,
    )
    return report


def calculate_concentration(contributions) -> ConcentrationCheck:
    """Calculate top-market contribution percentages from grouped P/L."""

    contribution_list = list(contributions)
    total_profit = sum(item.pnl for item in contribution_list)
    sorted_pnls = sorted((item.pnl for item in contribution_list), reverse=True)
    percentages = {}
    for count in (1, 3, 5, 10):
        top_total = sum(sorted_pnls[:count])
        percentages[count] = top_total / total_profit if total_profit > 0 else 0.0
    return ConcentrationCheck(total_profit=total_profit, percentages=percentages)


def temporal_halves(rows: list[dict]) -> tuple[PerformanceBucket, PerformanceBucket]:
    """Split settled rows into first and second halves by decision time."""

    ordered = sorted(rows, key=lambda row: (row["created_at"], row["id"]))
    midpoint = len(ordered) // 2
    first = PerformanceBucket()
    second = PerformanceBucket()
    _record_comparison_rows(first, ordered[:midpoint])
    _record_comparison_rows(second, ordered[midpoint:])
    return first, second


def minimum_candidacy_warnings(
    *,
    pocket: PerformanceBucket,
    concentration: ConcentrationCheck,
    first_half: PerformanceBucket,
    second_half: PerformanceBucket,
    weekly_buckets: dict[str, PerformanceBucket],
) -> list[str]:
    """Return diagnostic-only, fragile, and unstable pocket warnings."""

    warnings = []
    if pocket.decisions < MIN_DIAGNOSTIC_SAMPLE:
        warnings.append(
            f"diagnostic only: settled sample {pocket.decisions} is below {MIN_DIAGNOSTIC_SAMPLE}"
        )
    if concentration.is_fragile:
        warnings.append(
            "fragile: profit is too concentrated in the top market contributors"
        )

    positive_halves = sum(1 for bucket in (first_half, second_half) if bucket.pnl > 0)
    if pocket.decisions and positive_halves <= 1:
        warnings.append("unstable: only one half of the sample is profitable")

    non_empty_weeks = [bucket for bucket in weekly_buckets.values() if bucket.decisions]
    positive_weeks = sum(1 for bucket in non_empty_weeks if bucket.pnl > 0)
    if len(non_empty_weeks) > 1 and positive_weeks <= 1:
        warnings.append("unstable: only one weekly period is profitable")

    if not warnings:
        warnings.append("diagnostic only: validation report is not execution approval")
    return warnings


def profit_shape(rows: list[dict], market_contributions) -> ProfitShape:
    """Return whether pocket profit is broad-based or cluster-driven."""

    pnls = [float(row["simulated_profit_loss"]) for row in rows]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl < 0]
    gross_profit = sum(wins)
    top_5_wins = sum(sorted(wins, reverse=True)[:5])
    market_items = list(market_contributions)
    return ProfitShape(
        gross_profit=gross_profit,
        gross_loss=sum(losses),
        profitable_decisions=len(wins),
        losing_decisions=len(losses),
        average_win=sum(wins) / len(wins) if wins else 0.0,
        median_win=median(wins) if wins else 0.0,
        largest_win=max(wins) if wins else 0.0,
        largest_loss=min(losses) if losses else 0.0,
        top_5_wins_share=top_5_wins / gross_profit if gross_profit > 0 else 0.0,
        profitable_markets=sum(1 for item in market_items if item.pnl > 0),
        losing_markets=sum(1 for item in market_items if item.pnl < 0),
    )


def top_contributions(
    contributions: dict[str, Contribution],
    *,
    reverse: bool,
    limit: int = 5,
) -> list[Contribution]:
    """Return top profit or loss contributors."""

    return sorted(
        contributions.values(),
        key=lambda item: (item.pnl, item.decisions),
        reverse=reverse,
    )[:limit]


def format_contribution_lines(contributions: list[Contribution]) -> list[str]:
    """Format top market/runner contribution lines."""

    if not contributions:
        return ["- none"]
    return [
        (
            f"- {item.label}: sample {item.decisions}, "
            f"W/L/V {item.won}/{item.lost}/{item.void}, P/L {item.pnl:+.2f}"
        )
        for item in contributions
    ]


def _record_pocket_row(report: PocketValidationReport, row: dict) -> None:
    """Record one target pocket row into all validation breakdowns."""

    keys = diagnostic_dimension_keys(
        strategy_key=report.strategy_key,
        event_name=row["event_name"],
        market_name=row["market_name"],
        entry_price=float(row["entry_price"]),
        seconds_to_start=row["seconds_to_start"],
        runner_count=row["runner_count"],
        total_matched=row["total_matched"],
    )
    date_key = row["created_at"].date().isoformat()
    year, week, _ = row["created_at"].isocalendar()
    week_key = f"{year}-W{week:02d}"
    for bucket_map, key in (
        (report.by_date, date_key),
        (report.by_week, week_key),
        (report.by_meeting, keys["meeting"]),
        (report.by_race_type, keys["race_type"]),
        (report.by_time_to_off, keys["time_to_off"]),
        (report.by_odds_band, keys["odds_band"]),
        (report.by_runner_count, keys["runner_count"]),
        (report.by_market_type, keys["market_type"]),
    ):
        record_bucket(
            bucket_map,
            key,
            outcome=row["outcome"],
            pnl=row["simulated_profit_loss"],
            exposure=row["proposed_exposure"],
            market_id=row["market_id"],
            runner_id=row["runner_id"],
        )
    _record_contribution(report.market_contributions, _market_key(row), _market_label(row), row)
    _record_contribution(report.runner_contributions, _runner_key(row), _runner_label(row), row)


def _record_comparison_rows(bucket: PerformanceBucket, rows: list[dict]) -> None:
    """Record rows into one performance bucket."""

    for row in rows:
        bucket.record(
            row["outcome"],
            row["simulated_profit_loss"],
            row["proposed_exposure"],
            market_id=row["market_id"],
            runner_id=row["runner_id"],
        )


def _record_contribution(
    contributions: dict[str, Contribution],
    key: str,
    label: str,
    row: dict,
) -> None:
    """Record one decision into a market or runner contribution."""

    contributions.setdefault(key, Contribution(key=key, label=label)).record(
        row["outcome"],
        row["simulated_profit_loss"],
    )


def _load_first_target_seen(
    strategy_name: str,
    strategy_version: str,
    start: Optional[str],
    end: Optional[str],
) -> Optional[datetime]:
    """Return the first settled target decision in the live window."""

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT min(created_at) AS first_seen
            FROM shadow_decisions
            WHERE strategy_name = %s
                AND strategy_version = %s
                AND created_at >= %s::timestamptz
                AND (%s::timestamptz IS NULL OR created_at >= %s::timestamptz)
                AND (%s::timestamptz IS NULL OR created_at < %s::timestamptz)
                AND settled_at IS NOT NULL
                AND simulated_profit_loss IS NOT NULL
            """,
            (
                strategy_name,
                strategy_version,
                LIVE_OUT_OF_SAMPLE_FLOOR,
                start,
                start,
                end,
                end,
            ),
        ).fetchone()
    return row["first_seen"] if row else None


def _load_strategy_rows(
    strategy_name: str,
    strategy_version: str,
    start: datetime,
    end: Optional[str],
) -> list[dict]:
    """Load settled shadow decisions with diagnostic context."""

    with get_connection() as conn:
        return list(
            conn.execute(
                """
                SELECT
                    sd.id,
                    sd.strategy_name,
                    sd.strategy_version,
                    sd.market_id,
                    sd.runner_id,
                    sd.side,
                    sd.entry_price::float AS entry_price,
                    sd.proposed_exposure::float AS proposed_exposure,
                    sd.outcome,
                    sd.simulated_profit_loss::float AS simulated_profit_loss,
                    sd.created_at,
                    sd.settled_at,
                    m.betfair_market_id,
                    m.event_name,
                    m.market_name,
                    m.start_time,
                    m.total_matched::float AS market_total_matched,
                    r.runner_name,
                    rc.runner_count,
                    coalesce(
                        os.seconds_to_start,
                        (sd.rule_flags->>'seconds_to_start')::integer
                    ) AS seconds_to_start,
                    coalesce(os.total_matched, m.total_matched)::float AS total_matched
                FROM shadow_decisions sd
                JOIN markets m ON m.id = sd.market_id
                JOIN runners r ON r.id = sd.runner_id
                JOIN LATERAL (
                    SELECT count(*)::integer AS runner_count
                    FROM runners rr
                    WHERE rr.market_id = sd.market_id
                ) rc ON true
                LEFT JOIN LATERAL (
                    SELECT
                        latest.total_matched,
                        latest.seconds_to_start
                    FROM odds_snapshots latest
                    WHERE latest.runner_id = sd.runner_id
                        AND latest.created_at <= sd.created_at
                    ORDER BY latest.created_at DESC
                    LIMIT 1
                ) os ON true
                WHERE sd.strategy_name = %s
                    AND sd.strategy_version = %s
                    AND sd.created_at >= %s::timestamptz
                    AND (%s::timestamptz IS NULL OR sd.created_at < %s::timestamptz)
                    AND sd.created_at >= %s::timestamptz
                    AND sd.settled_at IS NOT NULL
                    AND sd.simulated_profit_loss IS NOT NULL
                ORDER BY sd.created_at, sd.id
                """,
                (
                    strategy_name,
                    strategy_version,
                    start,
                    end,
                    end,
                    LIVE_OUT_OF_SAMPLE_FLOOR,
                ),
            )
        )


def _load_random_baseline_rows(start: datetime, end: Optional[str]) -> tuple[Optional[str], list[dict]]:
    """Load a random/no-signal baseline if the project has persisted one."""

    with get_connection() as conn:
        row = conn.execute(
            """
            SELECT strategy_name, strategy_version
            FROM shadow_decisions
            WHERE strategy_name = ANY(%s::text[])
                AND created_at >= %s::timestamptz
                AND (%s::timestamptz IS NULL OR created_at < %s::timestamptz)
                AND settled_at IS NOT NULL
                AND simulated_profit_loss IS NOT NULL
            ORDER BY strategy_name, strategy_version
            LIMIT 1
            """,
            (list(RANDOM_BASELINE_NAMES), start, end, end),
        ).fetchone()
    if not row:
        return None, []
    key = f"{row['strategy_name']}:{row['strategy_version']}"
    return key, _load_strategy_rows(row["strategy_name"], row["strategy_version"], start, end)


def _in_volume_pocket(row: dict, min_volume: float, max_volume: float) -> bool:
    value = row.get("total_matched")
    if value is None:
        return False
    return min_volume <= float(value) < max_volume


def _comparison_line(label: str, bucket: PerformanceBucket) -> str:
    return (
        f"- {label}: sample {bucket.decisions}, W/L/V {bucket.won}/{bucket.lost}/{bucket.void}, "
        f"P/L {bucket.pnl:+.2f}, win {bucket.win_rate:.1%}, "
        f"avg return {bucket.average_return:.1%}, max DD {bucket.max_drawdown:.2f}, "
        f"worst cluster {bucket.worst_loss_cluster:.2f}, "
        f"markets {bucket.settled_market_count}, runners {bucket.settled_runner_count}"
    )


def _market_key(row: dict) -> str:
    return str(row["market_id"])


def _runner_key(row: dict) -> str:
    return str(row["runner_id"])


def _market_label(row: dict) -> str:
    start = row["start_time"].strftime("%Y-%m-%d %H:%M") if row.get("start_time") else "unknown time"
    return (
        f"{row['betfair_market_id']} | {start} | "
        f"{row['event_name']} | {row['market_name']}"
    )


def _runner_label(row: dict) -> str:
    return f"{_market_label(row)} | {row['runner_name']}"
