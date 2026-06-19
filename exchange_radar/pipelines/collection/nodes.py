"""LangGraph nodes for collecting Betfair market snapshots."""

from __future__ import annotations

from datetime import datetime, timezone
from itertools import islice
from typing import Any, Optional

from exchange_radar.core.database import get_connection
from exchange_radar.models.collection import CollectionState, CollectionSummary
from exchange_radar.providers.betfair.client import BetfairClient, BetfairError


def start_scan_run(state: dict[str, Any]) -> dict[str, Any]:
    """Create a scan-run row before external collection begins."""

    current = CollectionState.model_validate(state)
    if current.scan_run_id is not None:
        return current.model_dump()

    with get_connection() as conn:
        row = conn.execute(
            "INSERT INTO scan_runs (status) VALUES ('running') RETURNING id"
        ).fetchone()
        conn.commit()

    current.scan_run_id = row["id"]
    return current.model_dump()


def fetch_market_data(state: dict[str, Any]) -> dict[str, Any]:
    """Fetch read-only Betfair catalogues and market books."""

    current = CollectionState.model_validate(state)
    client = BetfairClient()
    catalogues = client.list_upcoming_horse_racing_win_markets()
    market_ids = [market["marketId"] for market in catalogues]
    books, failed = _fetch_market_books(client, market_ids)

    current.catalogues = catalogues
    current.books = books
    current.market_books_failed = failed
    current.app_key_mode = client.settings.app_key_mode
    return current.model_dump()


def persist_snapshots(state: dict[str, Any]) -> dict[str, Any]:
    """Persist catalogues, runners, and odds snapshots into PostgreSQL."""

    current = CollectionState.model_validate(state)
    if current.scan_run_id is None:
        raise RuntimeError("Cannot persist collection tick without a scan_run_id")

    summary = _persist_collection_tick(current)
    current.summary = summary
    return current.model_dump()


def finish_scan_run(state: dict[str, Any]) -> dict[str, Any]:
    """Mark a successful collection tick complete."""

    current = CollectionState.model_validate(state)
    if current.scan_run_id is None or current.summary is None:
        raise RuntimeError("Cannot finish collection tick without a summary")

    _finish_scan_run(
        current.scan_run_id,
        status="success",
        markets_seen=current.summary.markets_seen,
        snapshots_written=current.summary.snapshots_written,
        error_summary=_success_error_summary(current.summary),
    )
    return current.model_dump()


def mark_scan_failed(scan_run_id: int, exc: Exception) -> None:
    """Mark a scan run failed without leaking credentials or session tokens."""

    _finish_scan_run(scan_run_id, status="failed", error_summary=_safe_error(exc))


def _persist_collection_tick(state: CollectionState) -> CollectionSummary:
    """Normalize and write Betfair collection data to PostgreSQL."""

    catalogue_by_market_id = {market["marketId"]: market for market in state.catalogues}
    books_by_market_id = {book["marketId"]: book for book in state.books}
    now = datetime.now(timezone.utc)
    runners_seen = 0
    snapshots_written = 0

    with get_connection() as conn:
        for market_id, catalogue in catalogue_by_market_id.items():
            book = books_by_market_id.get(market_id, {})
            market_db_id = _upsert_market(conn, catalogue, book)
            runner_ids = _upsert_runners(conn, market_db_id, catalogue.get("runners", []))
            runners_seen += len(runner_ids)

            for runner_book in book.get("runners", []):
                selection_id = str(runner_book.get("selectionId"))
                runner_db_id = runner_ids.get(selection_id)
                if not runner_db_id:
                    continue

                if _insert_snapshot(
                    conn,
                    market_db_id=market_db_id,
                    runner_db_id=runner_db_id,
                    market_start_time=_parse_betfair_time(catalogue["marketStartTime"]),
                    runner_book=runner_book,
                    market_total_matched=book.get("totalMatched"),
                    now=now,
                ):
                    snapshots_written += 1

        conn.commit()

    return CollectionSummary(
        scan_run_id=state.scan_run_id or 0,
        markets_seen=len(state.catalogues),
        markets_with_books=len(state.books),
        market_books_failed=state.market_books_failed,
        runners_seen=runners_seen,
        snapshots_written=snapshots_written,
        app_key_mode=state.app_key_mode,
    )


def _fetch_market_books(client: BetfairClient, market_ids: list[str]) -> tuple[list[dict], int]:
    """Fetch market books with conservative fallbacks for Betfair batch errors."""

    books = []
    failed = 0
    batch_size = max(client.settings.market_book_batch_size, 1)

    for chunk in _chunks(market_ids, batch_size):
        try:
            books.extend(client.list_market_books(chunk))
            continue
        except BetfairError:
            pass

        for market_id in chunk:
            try:
                books.extend(client.list_market_books([market_id]))
            except BetfairError:
                try:
                    books.extend(
                        client.list_market_books([market_id], include_traded_volume=False)
                    )
                except BetfairError:
                    failed += 1

    return books, failed


def _upsert_market(conn, catalogue: dict, book: dict) -> int:
    """Insert or update a market row and return its local ID."""

    event = catalogue.get("event", {})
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
            catalogue["marketId"],
            event.get("name") or "Unknown event",
            catalogue.get("marketName") or "Unknown market",
            _parse_betfair_time(catalogue["marketStartTime"]),
            "horse_racing",
            book.get("status") or "DISCOVERED",
            book.get("totalMatched"),
        ),
    ).fetchone()
    return row["id"]


def _upsert_runners(conn, market_db_id: int, runners: list[dict]) -> dict[str, int]:
    """Insert or update runners for a market."""

    runner_ids = {}
    for runner in runners:
        selection_id = str(runner["selectionId"])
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
                market_db_id,
                selection_id,
                runner.get("runnerName") or "Unknown runner",
                runner.get("sortPriority"),
            ),
        ).fetchone()
        runner_ids[selection_id] = row["id"]

    return runner_ids


def _insert_snapshot(
    conn,
    market_db_id: int,
    runner_db_id: int,
    market_start_time: datetime,
    runner_book: dict,
    market_total_matched: Optional[float],
    now: datetime,
) -> bool:
    """Insert a single odds snapshot if the runner has price data."""

    ex = runner_book.get("ex", {})
    best_back_price = _first_price(ex.get("availableToBack", []))
    best_lay_price = _first_price(ex.get("availableToLay", []))
    last_traded_price = runner_book.get("lastPriceTraded")

    if best_back_price is None and best_lay_price is None and last_traded_price is None:
        return False

    spread = None
    if best_back_price is not None and best_lay_price is not None:
        spread = best_lay_price - best_back_price

    implied_probability_price = best_back_price or last_traded_price or best_lay_price
    implied_probability = None
    if implied_probability_price:
        implied_probability = 1 / implied_probability_price

    seconds_to_start = int((market_start_time - now).total_seconds())
    runner_total_matched = _runner_total_matched(ex.get("tradedVolume", []))

    conn.execute(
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
            seconds_to_start
        )
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """,
        (
            market_db_id,
            runner_db_id,
            best_back_price,
            best_lay_price,
            last_traded_price,
            runner_total_matched if runner_total_matched is not None else market_total_matched,
            spread,
            implied_probability,
            seconds_to_start,
        ),
    )
    return True


def _finish_scan_run(
    scan_run_id: int,
    status: str,
    markets_seen: int = 0,
    snapshots_written: int = 0,
    error_summary: Optional[str] = None,
) -> None:
    """Update a scan-run row with completion or failure details."""

    with get_connection() as conn:
        conn.execute(
            """
            UPDATE scan_runs
            SET finished_at = now(),
                status = %s,
                markets_seen = %s,
                snapshots_written = %s,
                error_summary = %s
            WHERE id = %s
            """,
            (status, markets_seen, snapshots_written, error_summary, scan_run_id),
        )
        conn.commit()


def _first_price(price_levels: list[dict]) -> Optional[float]:
    """Return the first price from a Betfair price ladder."""

    if not price_levels:
        return None
    price = price_levels[0].get("price")
    return float(price) if price is not None else None


def _runner_total_matched(traded_volume: list[dict]) -> Optional[float]:
    """Sum the traded-volume ladder for a runner."""

    if not traded_volume:
        return None
    return sum(float(level.get("size", 0)) for level in traded_volume)


def _parse_betfair_time(value: str) -> datetime:
    """Parse a Betfair UTC timestamp."""

    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def _chunks(items: list[str], size: int):
    """Yield fixed-size chunks from a list of market IDs."""

    iterator = iter(items)
    while chunk := list(islice(iterator, size)):
        yield chunk


def _safe_error(exc: Exception) -> str:
    """Return a bounded error summary safe for persistence."""

    text = str(exc)
    if isinstance(exc, BetfairError):
        return text[:500]
    return f"{exc.__class__.__name__}: {text[:450]}"


def _success_error_summary(summary: CollectionSummary) -> Optional[str]:
    """Return a success warning if some market books had to be skipped."""

    if summary.market_books_failed == 0:
        return None
    return f"{summary.market_books_failed} market book requests failed and were skipped"
