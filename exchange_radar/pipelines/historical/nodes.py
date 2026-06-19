"""Import Betfair historical stream files into Exchange Radar tables.

The importer is read-only with respect to Betfair. It processes downloaded
Historical Data files from disk and writes normalized markets, runners, and
odds snapshots into the local PostgreSQL research database.
"""

from __future__ import annotations

import bz2
import json
import tarfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional, TextIO

from pydantic import BaseModel

from exchange_radar.core.database import get_connection


HORSE_RACING_EVENT_TYPE_ID = "7"


class HistoricalImportSummary(BaseModel):
    """Summary of historical files and snapshots imported from disk."""

    files_seen: int = 0
    files_imported: int = 0
    markets_seen: int = 0
    markets_imported: int = 0
    runners_seen: int = 0
    snapshots_written: int = 0
    results_written: int = 0
    lines_read: int = 0


@dataclass
class RunnerPriceState:
    """Latest known historical stream price state for one runner."""

    best_back_price: Optional[float] = None
    best_lay_price: Optional[float] = None
    last_traded_price: Optional[float] = None
    total_matched: Optional[float] = None


@dataclass
class HistoricalMarketState:
    """Mutable state accumulated while reading one Betfair stream file."""

    market_id: str
    event_name: str = "Historical event"
    market_name: str = "Historical market"
    market_type: str = ""
    event_type_id: str = ""
    start_time: Optional[datetime] = None
    settled_time: Optional[datetime] = None
    status: str = "DISCOVERED"
    total_matched: Optional[float] = None
    database_id: Optional[int] = None
    runner_names: dict[str, str] = None
    runner_sort_priority: dict[str, Optional[int]] = None
    runner_statuses: dict[str, str] = None
    runner_prices: dict[str, RunnerPriceState] = None
    runner_database_ids: dict[str, int] = None
    imported: bool = False

    def __post_init__(self) -> None:
        """Initialize mutable dictionaries for runner metadata and prices."""

        if self.runner_names is None:
            self.runner_names = {}
        if self.runner_sort_priority is None:
            self.runner_sort_priority = {}
        if self.runner_statuses is None:
            self.runner_statuses = {}
        if self.runner_prices is None:
            self.runner_prices = {}
        if self.runner_database_ids is None:
            self.runner_database_ids = {}


def import_historical_path(
    source_path: Path,
    market_type: str = "WIN",
    event_type_id: str = HORSE_RACING_EVENT_TYPE_ID,
    max_files: Optional[int] = None,
) -> HistoricalImportSummary:
    """Import historical Betfair stream files from a file, archive, or folder."""

    summary = HistoricalImportSummary()
    with get_connection() as conn:
        for name, handle in _iter_stream_handles(source_path):
            summary.files_seen += 1
            if max_files is not None and summary.files_imported >= max_files:
                break

            file_summary = _import_stream_file(
                conn=conn,
                name=name,
                handle=handle,
                market_type=market_type,
                event_type_id=event_type_id,
            )
            conn.commit()
            summary.files_imported += 1
            summary.markets_seen += file_summary.markets_seen
            summary.markets_imported += file_summary.markets_imported
            summary.runners_seen += file_summary.runners_seen
            summary.snapshots_written += file_summary.snapshots_written
            summary.results_written += file_summary.results_written
            summary.lines_read += file_summary.lines_read

    return summary


def import_historical_results_path(
    source_path: Path,
    max_files: Optional[int] = None,
) -> HistoricalImportSummary:
    """Import settled runner statuses from downloaded historical stream files."""

    summary = HistoricalImportSummary()
    with get_connection() as conn:
        for name, handle in _iter_stream_handles(source_path):
            summary.files_seen += 1
            if max_files is not None and summary.files_imported >= max_files:
                break

            file_summary = _import_results_file(conn, name, handle)
            conn.commit()
            summary.files_imported += 1
            summary.markets_seen += file_summary.markets_seen
            summary.runners_seen += file_summary.runners_seen
            summary.results_written += file_summary.results_written
            summary.lines_read += file_summary.lines_read

    return summary


def _import_stream_file(
    conn,
    name: str,
    handle: TextIO,
    market_type: str,
    event_type_id: str,
) -> HistoricalImportSummary:
    """Import one newline-delimited historical stream file."""

    summary = HistoricalImportSummary(files_seen=1, files_imported=1)
    markets: dict[str, HistoricalMarketState] = {}
    target_market_type = market_type.upper()

    for raw_line in handle:
        line = raw_line.strip()
        if not line:
            continue
        summary.lines_read += 1

        message = json.loads(line)
        published_at = _published_at(message)
        for market_change in message.get("mc", []):
            market_id = str(market_change.get("id") or "")
            if not market_id:
                continue

            market = markets.get(market_id)
            if market is None:
                market = HistoricalMarketState(market_id)
                markets[market_id] = market
                summary.markets_seen += 1

            if "marketDefinition" in market_change:
                _apply_market_definition(market, market_change["marketDefinition"])
                summary.results_written += _upsert_historical_results(conn, market)

            if not _market_matches(market, target_market_type, event_type_id):
                continue

            if not market.imported:
                _upsert_historical_market(conn, market)
                _upsert_historical_runners(conn, market)
                market.imported = True
                summary.markets_imported += 1
                summary.runners_seen += len(market.runner_names)

            for runner_change in market_change.get("rc", []):
                if _apply_runner_change(market, runner_change):
                    if _insert_historical_snapshot(conn, market, runner_change, published_at):
                        summary.snapshots_written += 1

    return summary


def _iter_stream_handles(source_path: Path) -> Iterator[tuple[str, TextIO]]:
    """Yield text handles for historical JSON stream files under a path."""

    path = source_path.expanduser()
    if not path.exists():
        raise FileNotFoundError(f"Historical data path not found: {path}")

    if path.is_dir():
        for child in sorted(path.rglob("*")):
            if child.is_file() and _looks_like_stream_file(child):
                yield from _iter_stream_handles(child)
        return

    if tarfile.is_tarfile(path):
        with tarfile.open(path, "r:*") as archive:
            for member in archive:
                if not member.isfile() or not _looks_like_stream_name(member.name):
                    continue
                member_handle = archive.extractfile(member)
                if member_handle is None:
                    continue
                with member_handle:
                    if member.name.endswith(".bz2"):
                        with bz2.open(member_handle, "rt", encoding="utf-8") as text:
                            yield member.name, text
                    else:
                        import io

                        with io.TextIOWrapper(member_handle, encoding="utf-8") as text:
                            yield member.name, text
        return

    if path.suffix == ".bz2":
        with bz2.open(path, "rt", encoding="utf-8") as handle:
            yield str(path), handle
        return

    with path.open("r", encoding="utf-8") as handle:
        yield str(path), handle


def _looks_like_stream_file(path: Path) -> bool:
    """Return whether a path looks like a Betfair historical stream file."""

    return _looks_like_stream_name(path.name)


def _looks_like_stream_name(name: str) -> bool:
    """Return whether a filename should be considered for import."""

    filename = Path(name).name
    return filename.startswith("1.") and filename.endswith((".bz2", ".json", ".ndjson"))


def _published_at(message: dict[str, Any]) -> datetime:
    """Return the stream publish timestamp as an aware UTC datetime."""

    published_time = message.get("pt")
    if published_time is None:
        return datetime.now(timezone.utc)
    return datetime.fromtimestamp(int(published_time) / 1000, tz=timezone.utc)


def _apply_market_definition(
    market: HistoricalMarketState, definition: dict[str, Any]
) -> None:
    """Apply Betfair market metadata from a stream marketDefinition update."""

    market.market_type = str(definition.get("marketType") or market.market_type or "")
    market.event_type_id = str(definition.get("eventTypeId") or market.event_type_id or "")
    market.market_name = (
        definition.get("name")
        or definition.get("marketName")
        or market.market_name
    )
    venue = definition.get("venue")
    event_name = definition.get("eventName") or definition.get("eventId")
    if venue and event_name:
        market.event_name = f"{venue} {event_name}"
    else:
        market.event_name = venue or event_name or market.event_name

    if definition.get("marketTime"):
        market.start_time = _parse_betfair_time(definition["marketTime"])
    if definition.get("settledTime"):
        market.settled_time = _parse_betfair_time(definition["settledTime"])

    market.status = str(definition.get("status") or market.status or "DISCOVERED")
    market.total_matched = _optional_float(
        definition.get("totalMatched") or definition.get("totalAvailable")
    )

    for runner in definition.get("runners", []):
        selection_id = str(runner.get("id") or runner.get("selectionId") or "")
        if not selection_id:
            continue
        market.runner_names[selection_id] = (
            runner.get("name")
            or runner.get("runnerName")
            or f"Runner {selection_id}"
        )
        sort_priority = runner.get("sortPriority")
        market.runner_sort_priority[selection_id] = (
            int(sort_priority) if sort_priority is not None else None
        )
        if runner.get("status"):
            market.runner_statuses[selection_id] = str(runner["status"])


def _market_matches(
    market: HistoricalMarketState, market_type: str, event_type_id: str
) -> bool:
    """Return whether a historical market should be imported."""

    if event_type_id and market.event_type_id and market.event_type_id != event_type_id:
        return False
    if market_type and market.market_type and market.market_type.upper() != market_type:
        return False
    return market.start_time is not None and bool(market.runner_names)


def _apply_runner_change(
    market: HistoricalMarketState, runner_change: dict[str, Any]
) -> bool:
    """Update one runner's latest prices from a stream runner change."""

    selection_id = str(runner_change.get("id") or "")
    if not selection_id or selection_id not in market.runner_names:
        return False

    state = market.runner_prices.setdefault(selection_id, RunnerPriceState())
    best_back = _ladder_best_price(runner_change.get("batb"))
    best_lay = _ladder_best_price(runner_change.get("batl"))
    last_traded = _optional_float(runner_change.get("ltp"))
    total_matched = _optional_float(runner_change.get("tv"))

    if best_back is not None:
        state.best_back_price = best_back
    if best_lay is not None:
        state.best_lay_price = best_lay
    if last_traded is not None:
        state.last_traded_price = last_traded
    if total_matched is not None:
        state.total_matched = total_matched

    return any(
        value is not None
        for value in (
            state.best_back_price,
            state.best_lay_price,
            state.last_traded_price,
        )
    )


def _upsert_historical_market(conn, market: HistoricalMarketState) -> int:
    """Insert or update a historical market row and store its database id."""

    row = conn.execute(
        """
        INSERT INTO markets (
            betfair_market_id,
            event_name,
            market_name,
            start_time,
            sport,
            status,
            total_matched
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s)
        ON CONFLICT (betfair_market_id) DO UPDATE SET
            event_name = EXCLUDED.event_name,
            market_name = EXCLUDED.market_name,
            start_time = EXCLUDED.start_time,
            sport = EXCLUDED.sport,
            status = EXCLUDED.status,
            total_matched = EXCLUDED.total_matched
        RETURNING id
        """,
        (
            market.market_id,
            market.event_name,
            market.market_name,
            market.start_time,
            "horse_racing" if market.event_type_id == HORSE_RACING_EVENT_TYPE_ID else "unknown",
            market.status,
            market.total_matched,
        ),
    ).fetchone()
    market.database_id = row["id"]
    return row["id"]


def _upsert_historical_runners(conn, market: HistoricalMarketState) -> None:
    """Insert or update historical runners for one market."""

    runner_database_ids = {}
    for selection_id, runner_name in market.runner_names.items():
        row = conn.execute(
            """
            INSERT INTO runners (
                market_id,
                betfair_selection_id,
                runner_name,
                sort_priority
            )
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (market_id, betfair_selection_id) DO UPDATE SET
                runner_name = EXCLUDED.runner_name,
                sort_priority = EXCLUDED.sort_priority
            RETURNING id
            """,
            (
                market.database_id,
                selection_id,
                runner_name,
                market.runner_sort_priority.get(selection_id),
            ),
        ).fetchone()
        runner_database_ids[selection_id] = row["id"]
    market.runner_database_ids = runner_database_ids


def _upsert_historical_results(conn, market: HistoricalMarketState) -> int:
    """Persist settled historical runner statuses when available."""

    if market.status != "CLOSED" or not market.runner_statuses:
        return 0

    if market.database_id is None:
        row = conn.execute(
            "SELECT id FROM markets WHERE betfair_market_id = %s",
            (market.market_id,),
        ).fetchone()
        if row is None:
            return 0
        market.database_id = row["id"]

    settled_at = market.settled_time
    inserted = 0
    for selection_id, runner_status in market.runner_statuses.items():
        if runner_status not in {"WINNER", "LOSER", "REMOVED", "REMOVED_VACANT", "HIDDEN"}:
            continue
        runner_id = market.runner_database_ids.get(selection_id)
        if runner_id is None:
            row = conn.execute(
                """
                SELECT id
                FROM runners
                WHERE market_id = %s
                    AND betfair_selection_id = %s
                """,
                (market.database_id, selection_id),
            ).fetchone()
            if row is None:
                continue
            runner_id = row["id"]
            market.runner_database_ids[selection_id] = runner_id

        row = conn.execute(
            """
            INSERT INTO historical_runner_results (
                market_id,
                runner_id,
                runner_status,
                settled_at
            )
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (market_id, runner_id) DO UPDATE SET
                runner_status = EXCLUDED.runner_status,
                settled_at = EXCLUDED.settled_at
            RETURNING id
            """,
            (market.database_id, runner_id, runner_status, settled_at),
        ).fetchone()
        if row:
            inserted += 1

    return inserted


def _import_results_file(conn, name: str, handle: TextIO) -> HistoricalImportSummary:
    """Import settled runner statuses from one historical stream file."""

    summary = HistoricalImportSummary(files_seen=1, files_imported=1)
    markets: dict[str, HistoricalMarketState] = {}
    for raw_line in handle:
        line = raw_line.strip()
        if not line:
            continue
        summary.lines_read += 1
        message = json.loads(line)
        for market_change in message.get("mc", []):
            market_id = str(market_change.get("id") or "")
            if not market_id:
                continue
            market = markets.get(market_id)
            if market is None:
                market = HistoricalMarketState(market_id)
                markets[market_id] = market
                summary.markets_seen += 1
            if "marketDefinition" not in market_change:
                continue
            _apply_market_definition(market, market_change["marketDefinition"])
            before = summary.results_written
            summary.results_written += _upsert_historical_results(conn, market)
            if summary.results_written > before:
                summary.runners_seen += len(market.runner_statuses)

    return summary


def _insert_historical_snapshot(
    conn,
    market: HistoricalMarketState,
    runner_change: dict[str, Any],
    created_at: datetime,
) -> bool:
    """Insert one historical odds snapshot if it does not already exist."""

    selection_id = str(runner_change.get("id") or "")
    runner_id = market.runner_database_ids.get(selection_id)
    runner_state = market.runner_prices.get(selection_id)
    if runner_id is None or runner_state is None or market.start_time is None:
        return False

    spread = None
    if runner_state.best_back_price is not None and runner_state.best_lay_price is not None:
        spread = runner_state.best_lay_price - runner_state.best_back_price

    implied_probability_price = (
        runner_state.best_back_price
        or runner_state.last_traded_price
        or runner_state.best_lay_price
    )
    implied_probability = (
        1 / implied_probability_price if implied_probability_price else None
    )
    seconds_to_start = int((market.start_time - created_at).total_seconds())

    row = conn.execute(
        """
        INSERT INTO odds_snapshots (
            market_id,
            runner_id,
            best_back_price,
            best_lay_price,
            last_traded_price,
            total_matched,
            spread,
            implied_probability,
            seconds_to_start,
            created_at
        )
        SELECT %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
        WHERE NOT EXISTS (
            SELECT 1 FROM odds_snapshots
            WHERE runner_id = %s AND created_at = %s
        )
        RETURNING id
        """,
        (
            market.database_id,
            runner_id,
            runner_state.best_back_price,
            runner_state.best_lay_price,
            runner_state.last_traded_price,
            runner_state.total_matched or market.total_matched,
            spread,
            implied_probability,
            seconds_to_start,
            created_at,
            runner_id,
            created_at,
        ),
    ).fetchone()
    return row is not None


def _ladder_best_price(value: Any) -> Optional[float]:
    """Return the first price from Betfair stream ladder updates."""

    if not value:
        return None
    first = value[0]
    if isinstance(first, dict):
        return _optional_float(first.get("price"))
    if isinstance(first, (list, tuple)):
        if len(first) >= 2:
            return _optional_float(first[1])
        if len(first) == 1:
            return _optional_float(first[0])
    return None


def _optional_float(value: Any) -> Optional[float]:
    """Convert a stream field to float when present."""

    if value is None:
        return None
    return float(value)


def _parse_betfair_time(value: str) -> datetime:
    """Parse a Betfair UTC ISO timestamp."""

    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)
