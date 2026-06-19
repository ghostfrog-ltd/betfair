"""LangGraph wrapper for strategy fitness scoring."""

from __future__ import annotations

from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, StateGraph

from exchange_radar.pipelines.fitness.nodes import score_settled_strategies


class FitnessState(TypedDict, total=False):
    """LangGraph state for strategy fitness scoring."""

    scores: List[Dict[str, Any]]
    scored: int


def _score_node(state: FitnessState) -> FitnessState:
    """Score settled strategies and return serialized score records."""

    scores = score_settled_strategies()
    return {
        "scores": [score.model_dump() for score in scores],
        "scored": len(scores),
    }


def build_fitness_graph():
    """Build the strategy fitness graph."""

    graph = StateGraph(FitnessState)
    graph.add_node("score", _score_node)
    graph.set_entry_point("score")
    graph.add_edge("score", END)
    return graph.compile()


def run_fitness_scoring() -> int:
    """Run one fitness scoring pass and return the number scored."""

    result = build_fitness_graph().invoke({"scores": [], "scored": 0})
    return int(result.get("scored", 0))
