"""Nodes for settling simulated paper trades and shadow decisions.

Settlement uses read-only Betfair market-book data. It updates only local
simulation tables and never places, cancels, or modifies real exchange orders.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Dict, Iterable, List, Optional, Tuple

from exchange_radar.core.database import get_connection
from exchange_radar.models.paper_trading import SettlementSummary
from exchange_radar.providers.betfair.client import BetfairClient, BetfairError


RUNNER_WON = "WINNER"
RUNNER_LOST = "LOSER"
RUNNER_VOID_STATUSES = {"REMOVED", "REMOVED_VACANT", "HIDDEN"}


def settle_open_simulated_trades() -> SettlementSummary:
    """Settle open simulated records for markets Betfair reports as closed."""

    market_ids = _load_unsettled_betfair_market_ids()
    if not market_ids:
        return SettlementSummary()

    client = BetfairClient()
    books = _fetch_books(client, market_ids)
    summary = SettlementSummary(markets_checked=len(market_ids))

    with get_connection() as conn:
        for book in books:
            market_status = book.get("status") or "UNKNOWN"
            market_row = _load_market(conn, str(book.get("marketId")))
            if not market_row:
                continue

            conn.execute(
                "UPDATE markets SET status = %s WHERE id = %s",
                (market_status, market_row["id"]),
            )

            if market_status != "CLOSED":
                continue

            summary.closed_markets += 1
            for runner_book in book.get("runners", []):
                runner_row = _load_runner(
                    conn,
                    market_row["id"],
                    str(runner_book.get("selectionId")),
                )
                if not runner_row:
                    continue

                runner_status = runner_book.get("status") or "UNKNOWN"
                exit_price = runner_book.get("lastPriceTraded")
                summary.paper_trades_settled += _settle_paper_trades_for_runner(
                    conn,
                    market_row["id"],
                    runner_row["id"],
                    runner_status,
                    _float_or_none(exit_price),
                )
                summary.shadow_decisions_settled += _settle_shadow_decisions_for_runner(
                    conn,
                    market_row["id"],
                    runner_row["id"],
                    runner_status,
                    _float_or_none(exit_price),
                )

        conn.commit()

    return summary


def simulated_profit_loss(
    side: str,
    stake: float,
    entry_price: float,
    runner_status: str,
) -> Tuple[str, float]:
    """Return the simulated outcome and P/L for a settled runner status."""

    normalized_side = side.upper()
    normalized_status = runner_status.upper()
    stake = max(float(stake), 0.0)
    entry_price = max(float(entry_price), 1.0)

    if normalized_status in RUNNER_VOID_STATUSES:
        return "void", 0.0

    if normalized_status == RUNNER_WON:
        if normalized_side == "BACK":
            return "won", stake * (entry_price - 1)
        if normalized_side == "LAY":
            return "lost", -(stake * (entry_price - 1))

    if normalized_status == RUNNER_LOST:
        if normalized_side == "BACK":
            return "lost", -stake
        if normalized_side == "LAY":
            return "won", stake

    return "unknown", 0.0


def shadow_stake_from_exposure(side: str, entry_price: float, exposure: float) -> float:
    """Convert stored shadow exposure back into a simulated stake."""

    if side.upper() == "LAY":
        liability_multiplier = max(float(entry_price) - 1, 0.0)
        if liability_multiplier <= 0:
            return 0.0
        return float(exposure) / liability_multiplier
    return float(exposure)


def _load_unsettled_betfair_market_ids() -> List[str]:
    """Load market IDs that have open simulated records and have started."""

    with get_connection() as conn:
        rows = list(
            conn.execute(
                """
                SELECT DISTINCT m.betfair_market_id
                FROM markets m
                WHERE m.start_time <= now()
                    AND (
                        EXISTS (
                            SELECT 1
                            FROM paper_trades pt
                            WHERE pt.market_id = m.id
                                AND pt.settled_at IS NULL
                        )
                        OR EXISTS (
                            SELECT 1
                            FROM shadow_decisions sd
                            WHERE sd.market_id = m.id
                                AND sd.settled_at IS NULL
                        )
                    )
                ORDER BY m.betfair_market_id
                """
            )
        )
    return [row["betfair_market_id"] for row in rows]


def _fetch_books(client: BetfairClient, market_ids: List[str]) -> List[dict]:
    """Fetch market books in configured batches, skipping transient failures."""

    books: List[dict] = []
    batch_size = max(client.settings.market_book_batch_size, 1)
    for chunk in _chunks(market_ids, batch_size):
        try:
            books.extend(client.list_market_books(chunk, include_traded_volume=False))
        except BetfairError:
            continue
    return books


def _load_market(conn, betfair_market_id: str) -> Optional[dict]:
    """Return the local market row for a Betfair market ID."""

    return conn.execute(
        "SELECT id FROM markets WHERE betfair_market_id = %s",
        (betfair_market_id,),
    ).fetchone()


def _load_runner(conn, market_id: int, selection_id: str) -> Optional[dict]:
    """Return the local runner row for a Betfair selection ID."""

    return conn.execute(
        """
        SELECT id
        FROM runners
        WHERE market_id = %s
            AND betfair_selection_id = %s
        """,
        (market_id, selection_id),
    ).fetchone()


def _settle_paper_trades_for_runner(
    conn,
    market_id: int,
    runner_id: int,
    runner_status: str,
    exit_price: Optional[float],
) -> int:
    """Settle open paper trades for one runner."""

    rows = list(
        conn.execute(
            """
            SELECT id, side, fake_stake, entry_price
            FROM paper_trades
            WHERE market_id = %s
                AND runner_id = %s
                AND settled_at IS NULL
            """,
            (market_id, runner_id),
        )
    )
    settled = 0
    for row in rows:
        outcome, pnl = simulated_profit_loss(
            row["side"],
            float(row["fake_stake"]),
            float(row["entry_price"]),
            runner_status,
        )
        if outcome == "unknown":
            continue

        conn.execute(
            """
            UPDATE paper_trades
            SET exit_price = %s,
                outcome = %s,
                simulated_profit_loss = %s,
                settled_at = now()
            WHERE id = %s
            """,
            (
                _decimal_or_none(exit_price or float(row["entry_price"])),
                outcome,
                Decimal(str(round(pnl, 2))),
                row["id"],
            ),
        )
        settled += 1

    return settled


def _settle_shadow_decisions_for_runner(
    conn,
    market_id: int,
    runner_id: int,
    runner_status: str,
    exit_price: Optional[float],
) -> int:
    """Settle open shadow decisions for one runner."""

    rows = list(
        conn.execute(
            """
            SELECT id, side, entry_price, proposed_exposure
            FROM shadow_decisions
            WHERE market_id = %s
                AND runner_id = %s
                AND settled_at IS NULL
            """,
            (market_id, runner_id),
        )
    )
    settled = 0
    for row in rows:
        entry_price = float(row["entry_price"])
        stake = shadow_stake_from_exposure(
            row["side"],
            entry_price,
            float(row["proposed_exposure"]),
        )
        outcome, pnl = simulated_profit_loss(
            row["side"],
            stake,
            entry_price,
            runner_status,
        )
        if outcome == "unknown":
            continue

        conn.execute(
            """
            UPDATE shadow_decisions
            SET exit_price = %s,
                outcome = %s,
                simulated_profit_loss = %s,
                settled_at = now()
            WHERE id = %s
            """,
            (
                _decimal_or_none(exit_price or entry_price),
                outcome,
                Decimal(str(round(pnl, 2))),
                row["id"],
            ),
        )
        settled += 1

    return settled


def _chunks(items: List[str], size: int) -> Iterable[List[str]]:
    """Yield fixed-size chunks from a list of market IDs."""

    for index in range(0, len(items), size):
        yield items[index : index + size]


def _float_or_none(value) -> Optional[float]:
    """Return a float if the value is present."""

    if value is None:
        return None
    return float(value)


def _decimal_or_none(value: Optional[float]) -> Optional[Decimal]:
    """Convert optional floats to Decimal for PostgreSQL numeric fields."""

    if value is None:
        return None
    return Decimal(str(round(value, 2)))
