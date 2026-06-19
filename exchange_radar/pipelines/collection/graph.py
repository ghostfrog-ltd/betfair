"""LangGraph definition for the market-data collection pipeline."""

from __future__ import annotations

from typing import Any, Dict, List, Optional, TypedDict

from langgraph.graph import END, StateGraph

from exchange_radar.models.collection import CollectionState, CollectionSummary
from exchange_radar.pipelines.collection.nodes import (
    fetch_market_data,
    finish_scan_run,
    mark_scan_failed,
    persist_snapshots,
    start_scan_run,
)


class CollectionGraphState(TypedDict, total=False):
    """Dictionary schema used by LangGraph for collection state."""

    scan_run_id: Optional[int]
    catalogues: List[Dict[str, Any]]
    books: List[Dict[str, Any]]
    market_books_failed: int
    app_key_mode: str
    summary: Optional[Dict[str, Any]]


def build_collection_graph():
    """Build the collection graph.

    The graph is intentionally simple for v1: start scan, fetch read-only
    Betfair data, persist snapshots, and mark the scan complete.
    """

    graph = StateGraph(CollectionGraphState)
    graph.add_node("start_scan_run", start_scan_run)
    graph.add_node("fetch_market_data", fetch_market_data)
    graph.add_node("persist_snapshots", persist_snapshots)
    graph.add_node("finish_scan_run", finish_scan_run)

    graph.set_entry_point("start_scan_run")
    graph.add_edge("start_scan_run", "fetch_market_data")
    graph.add_edge("fetch_market_data", "persist_snapshots")
    graph.add_edge("persist_snapshots", "finish_scan_run")
    graph.add_edge("finish_scan_run", END)
    return graph.compile()


def collect_once() -> CollectionSummary:
    """Run one collection tick through LangGraph and return its summary."""

    app = build_collection_graph()
    initial_state = start_scan_run(CollectionState().model_dump())
    scan_run_id = CollectionState.model_validate(initial_state).scan_run_id
    try:
        result = app.invoke(initial_state)
    except Exception as exc:
        if isinstance(scan_run_id, int):
            mark_scan_failed(scan_run_id, exc)
        raise

    final_state = CollectionState.model_validate(result)
    if final_state.summary is None:
        raise RuntimeError("Collection graph finished without a summary")
    return final_state.summary
