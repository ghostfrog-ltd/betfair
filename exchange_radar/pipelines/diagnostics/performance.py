"""Shared performance diagnostics for simulated strategy evidence.

The helpers in this module aggregate already-simulated replay and shadow
decisions. They do not send alerts, create paper trades, or alter strategy
fitness/execution candidacy.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import re
from typing import Optional


@dataclass
class PerformanceBucket:
    """Aggregated simulated performance for one diagnostic grouping."""

    decisions: int = 0
    won: int = 0
    lost: int = 0
    void: int = 0
    pnl: float = 0.0
    exposure: float = 0.0
    closing_line_value_sum: float = 0.0
    closing_line_value_count: int = 0
    market_ids: set[int] = field(default_factory=set)
    runner_ids: set[int] = field(default_factory=set)
    pnl_series: list[float] = field(default_factory=list)

    def record(
        self,
        outcome: str,
        pnl: float,
        exposure: float,
        closing_line_value: Optional[float] = None,
        market_id: Optional[int] = None,
        runner_id: Optional[int] = None,
    ) -> None:
        """Add one settled simulated decision to the bucket."""

        normalized_outcome = (outcome or "").lower()
        pnl = float(pnl)
        exposure = float(exposure or 0)

        self.decisions += 1
        if normalized_outcome == "won":
            self.won += 1
        elif normalized_outcome == "lost":
            self.lost += 1
        elif normalized_outcome == "void":
            self.void += 1
        self.pnl += pnl
        self.exposure += exposure
        self.pnl_series.append(pnl)

        if closing_line_value is not None:
            self.closing_line_value_sum += float(closing_line_value)
            self.closing_line_value_count += 1
        if market_id is not None:
            self.market_ids.add(int(market_id))
        if runner_id is not None:
            self.runner_ids.add(int(runner_id))

    @property
    def hit_rate(self) -> float:
        """Return winning decision rate across the full sample."""

        return self.won / self.decisions if self.decisions else 0.0

    @property
    def win_rate(self) -> float:
        """Return winning rate excluding void decisions."""

        settled = self.won + self.lost
        return self.won / settled if settled else 0.0

    @property
    def return_on_exposure(self) -> float:
        """Return simulated P/L divided by proposed exposure."""

        return self.pnl / self.exposure if self.exposure else 0.0

    @property
    def average_return(self) -> float:
        """Return the average simulated return on exposure."""

        return self.return_on_exposure

    @property
    def average_closing_line_value(self) -> float:
        """Return average CLV as favorable implied-probability movement."""

        if not self.closing_line_value_count:
            return 0.0
        return self.closing_line_value_sum / self.closing_line_value_count

    @property
    def max_drawdown(self) -> float:
        """Return maximum cumulative P/L drawdown for the bucket."""

        peak = 0.0
        running = 0.0
        drawdown = 0.0
        for pnl in self.pnl_series:
            running += pnl
            peak = max(peak, running)
            drawdown = max(drawdown, peak - running)
        return drawdown

    @property
    def worst_loss_cluster(self) -> float:
        """Return the worst consecutive negative-P/L cluster."""

        current = 0.0
        worst = 0.0
        for pnl in self.pnl_series:
            if pnl < 0:
                current += pnl
                worst = min(worst, current)
            else:
                current = 0.0
        return worst

    @property
    def settled_market_count(self) -> int:
        """Return the number of distinct settled markets in the bucket."""

        return len(self.market_ids)

    @property
    def settled_runner_count(self) -> int:
        """Return the number of distinct settled runners in the bucket."""

        return len(self.runner_ids)


def diagnostic_dimension_keys(
    *,
    strategy_key: str,
    event_name: str,
    market_name: str,
    entry_price: float,
    seconds_to_start: Optional[int],
    runner_count: Optional[int],
    total_matched: Optional[float],
) -> dict[str, str]:
    """Return normalized diagnostic dimension labels for one decision."""

    meeting = meeting_from_event_name(event_name)
    race_type = race_type_from_market_name(market_name)
    market_type = market_type_from_market_name(market_name)
    time_band = time_to_off_bucket(seconds_to_start)
    odds = odds_band(entry_price)
    runners = runner_count_label(runner_count)
    volume = volume_band(total_matched)

    return {
        "strategy": strategy_key,
        "meeting": meeting,
        "race_type": race_type,
        "market_type": market_type,
        "time_to_off": time_band,
        "odds_band": odds,
        "runner_count": runners,
        "volume_band": volume,
        "strategy_meeting": f"{strategy_key} / {meeting}",
        "strategy_race_type": f"{strategy_key} / {race_type}",
        "strategy_market_type": f"{strategy_key} / {market_type}",
        "strategy_time_to_off": f"{strategy_key} / {time_band}",
        "strategy_odds_band": f"{strategy_key} / {odds}",
        "strategy_runner_count": f"{strategy_key} / {runners}",
        "strategy_volume_band": f"{strategy_key} / {volume}",
    }


def record_bucket(
    buckets: dict[str, PerformanceBucket],
    key: str,
    *,
    outcome: str,
    pnl: float,
    exposure: float,
    market_id: Optional[int],
    runner_id: Optional[int],
    closing_line_value: Optional[float] = None,
) -> None:
    """Record one decision into a named bucket map."""

    buckets.setdefault(key, PerformanceBucket()).record(
        outcome,
        pnl,
        exposure,
        closing_line_value,
        market_id,
        runner_id,
    )


def meeting_from_event_name(event_name: str) -> str:
    """Infer a meeting label from stored Betfair event text."""

    value = _collapse_spaces(event_name or "")
    value = re.sub(r"\s+\d{1,2}(?:st|nd|rd|th)?\s+[A-Za-z]{3,9}$", "", value)
    value = _dedupe_repeated_venue(value)
    return value or "unknown meeting"


def race_type_from_market_name(market_name: str) -> str:
    """Infer a coarse race type from the stored market name."""

    value = _collapse_spaces(market_name or "")
    value = re.sub(r"^R\d+\s+", "", value, flags=re.IGNORECASE)
    value = re.sub(r"\b\d+(?:\.\d+)?\s*(?:m|f|y|yds?|km)\b", "", value, flags=re.IGNORECASE)
    value = _collapse_spaces(value).strip(" -")

    patterns = [
        (r"\b(?:Hcap|Handicap)\b", "Hcap"),
        (r"\b(?:Mdn|Maiden)\b", "Mdn"),
        (r"\bCL\s*(\d+)\b", "CL\\1"),
        (r"\bClass\s*(\d+)\b", "Class \\1"),
        (r"\b([2345]yo)\b", "\\1"),
        (r"\bPace\b", "Pace"),
        (r"\bTrot\b", "Trot"),
        (r"\b(?:Hurdle|Hrd)\b", "Hurdle"),
        (r"\b(?:Chase|Chs)\b", "Chase"),
        (r"\b(?:Nov|Novice)\b", "Novice"),
        (r"\b(?:NHF|Bumper)\b", "NHF"),
        (r"\b(?:Stks|Stakes)\b", "Stakes"),
        (r"\b(?:Claim|Claiming)\b", "Claiming"),
    ]
    for pattern, label in patterns:
        match = re.search(pattern, value, flags=re.IGNORECASE)
        if match:
            return match.expand(label)

    return value or "unknown race type"


def market_type_from_market_name(market_name: str) -> str:
    """Return the market type label available to diagnostics.

    The current collector and historical importer both request horse-racing WIN
    markets, but the persistence schema does not store Betfair `marketType`.
    """

    _ = market_name
    return "WIN (inferred)"


def odds_band(price: float) -> str:
    """Return a coarse odds band for diagnostics."""

    price = float(price)
    if price < 4:
        return "3.0-3.99"
    if price < 6:
        return "4.0-5.99"
    if price < 10:
        return "6.0-9.99"
    return "10.0-15.0"


def time_to_off_bucket(seconds_to_start: Optional[int]) -> str:
    """Return a coarse time-to-off bucket for diagnostics."""

    if seconds_to_start is None:
        return "unknown time-to-off"

    minutes = int(seconds_to_start) / 60
    if minutes < 5:
        return "0-5m"
    if minutes < 15:
        return "5-15m"
    if minutes < 30:
        return "15-30m"
    return "30-60m"


def runner_count_label(runner_count: Optional[int]) -> str:
    """Return an exact runner-count label."""

    if runner_count is None:
        return "unknown runners"
    count = int(runner_count)
    suffix = "runner" if count == 1 else "runners"
    return f"{count} {suffix}"


def volume_band(total_matched: Optional[float]) -> str:
    """Return a liquidity/volume band for matched volume where available."""

    if total_matched is None:
        return "unknown volume"

    value = float(total_matched)
    if value <= 0:
        return "0/no volume"
    if value < 100:
        return "1-99"
    if value < 500:
        return "100-499"
    if value < 2000:
        return "500-1,999"
    if value < 10000:
        return "2,000-9,999"
    return "10,000+"


def format_bucket_lines(
    buckets: dict[str, PerformanceBucket],
    *,
    limit: int = 12,
    include_clv: bool = False,
) -> list[str]:
    """Format diagnostic buckets, showing strongest and weakest pockets."""

    if not buckets:
        return ["- none"]

    sorted_items = sorted(
        buckets.items(),
        key=lambda item: (item[1].pnl, item[1].decisions),
        reverse=True,
    )
    selected_items: list[Optional[tuple[str, PerformanceBucket]]]
    if limit > 0 and len(sorted_items) > limit:
        head_count = max(limit // 2, 1)
        tail_count = max(limit - head_count, 1)
        selected_items = [
            *sorted_items[:head_count],
            None,
            *sorted_items[-tail_count:],
        ]
    else:
        selected_items = list(sorted_items)

    lines = []
    omitted = max(len(sorted_items) - max(limit, 0), 0)
    for item in selected_items:
        if item is None:
            lines.append(f"- ... {omitted} bucket(s) omitted ...")
            continue
        key, bucket = item
        lines.append(_format_bucket_line(key, bucket, include_clv=include_clv))
    return lines


def _format_bucket_line(
    key: str,
    bucket: PerformanceBucket,
    *,
    include_clv: bool,
) -> str:
    line = (
        f"- {key}: sample {bucket.decisions}, "
        f"W/L/V {bucket.won}/{bucket.lost}/{bucket.void}, "
        f"P/L {bucket.pnl:+.2f}, "
        f"win {bucket.win_rate:.1%}, "
        f"avg return {bucket.average_return:.1%}, "
        f"max DD {bucket.max_drawdown:.2f}, "
        f"worst cluster {bucket.worst_loss_cluster:.2f}, "
        f"markets {bucket.settled_market_count}, "
        f"runners {bucket.settled_runner_count}"
    )
    if include_clv:
        line += f", avg CLV {bucket.average_closing_line_value:+.2%}"
    return line


def _collapse_spaces(value: str) -> str:
    return re.sub(r"\s+", " ", value).strip()


def _dedupe_repeated_venue(value: str) -> str:
    country = ""
    country_match = re.search(r"\s+(\([A-Z]{2,4}\))$", value)
    if country_match:
        country = f" {country_match.group(1)}"
        value = value[: country_match.start()].strip()

    words = value.split()
    if len(words) % 2 == 0 and words:
        midpoint = len(words) // 2
        if words[:midpoint] == words[midpoint:]:
            value = " ".join(words[:midpoint])

    return f"{value}{country}".strip()
