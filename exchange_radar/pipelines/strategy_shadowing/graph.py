"""LangGraph wrapper for strategy shadowing."""

from __future__ import annotations

from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, StateGraph

from exchange_radar.models.signals import MovementSignal
from exchange_radar.models.strategy import ShadowDecision
from exchange_radar.pipelines.strategy_shadowing.nodes import (
    persist_shadow_decisions,
    run_shadow_strategies,
)


class StrategyShadowingState(TypedDict, total=False):
    """LangGraph state for shadow strategy evaluation."""

    signals: List[Dict[str, Any]]
    decisions: List[Dict[str, Any]]
    inserted: int


def _decide_node(state: StrategyShadowingState) -> StrategyShadowingState:
    """Run enabled strategies against supplied signals."""

    signals = [MovementSignal.model_validate(item) for item in state.get("signals", [])]
    decisions = run_shadow_strategies(signals)
    return {
        "signals": state.get("signals", []),
        "decisions": [decision.model_dump() for decision in decisions],
        "inserted": 0,
    }


def _persist_node(state: StrategyShadowingState) -> StrategyShadowingState:
    """Persist strategy decisions."""

    decisions = [
        ShadowDecision.model_validate(item) for item in state.get("decisions", [])
    ]
    return {
        "signals": state.get("signals", []),
        "decisions": state.get("decisions", []),
        "inserted": persist_shadow_decisions(decisions),
    }


def build_strategy_shadowing_graph():
    """Build the strategy-shadowing graph."""

    graph = StateGraph(StrategyShadowingState)
    graph.add_node("decide", _decide_node)
    graph.add_node("persist", _persist_node)
    graph.set_entry_point("decide")
    graph.add_edge("decide", "persist")
    graph.add_edge("persist", END)
    return graph.compile()


def run_strategy_shadowing(signals: List[MovementSignal]) -> int:
    """Run shadow strategies and persist decisions."""

    result = build_strategy_shadowing_graph().invoke(
        {
            "signals": [signal.model_dump() for signal in signals],
            "decisions": [],
            "inserted": 0,
        }
    )
    return int(result.get("inserted", 0))
