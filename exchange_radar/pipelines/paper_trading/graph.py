"""LangGraph wrapper for simulated paper-trade settlement."""

from __future__ import annotations

from typing import TypedDict

from langgraph.graph import END, StateGraph

from exchange_radar.models.paper_trading import SettlementSummary
from exchange_radar.pipelines.paper_trading.nodes import settle_open_simulated_trades


class PaperTradingState(TypedDict, total=False):
    """LangGraph state for paper-trade settlement."""

    markets_checked: int
    closed_markets: int
    paper_trades_settled: int
    shadow_decisions_settled: int


def _settle_node(state: PaperTradingState) -> PaperTradingState:
    """Settle open simulated records and return summary counts."""

    summary = settle_open_simulated_trades()
    return summary.model_dump()


def build_paper_trading_graph():
    """Build the paper-trading settlement graph."""

    graph = StateGraph(PaperTradingState)
    graph.add_node("settle", _settle_node)
    graph.set_entry_point("settle")
    graph.add_edge("settle", END)
    return graph.compile()


def run_paper_trade_settlement() -> SettlementSummary:
    """Run one settlement pass for paper trades and shadow decisions."""

    result = build_paper_trading_graph().invoke(SettlementSummary().model_dump())
    return SettlementSummary.model_validate(result)
