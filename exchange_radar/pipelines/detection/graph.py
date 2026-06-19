"""LangGraph wrapper for deterministic movement detection."""

from __future__ import annotations

from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, StateGraph

from exchange_radar.models.signals import MovementSignal
from exchange_radar.pipelines.detection.nodes import detect_movement_signals


class DetectionGraphState(TypedDict, total=False):
    """LangGraph state for movement detection."""

    signals: List[Dict[str, Any]]


def _detect_node(state: DetectionGraphState) -> DetectionGraphState:
    """Populate state with movement signals."""

    signals = detect_movement_signals()
    return {"signals": [signal.model_dump() for signal in signals]}


def build_detection_graph():
    """Build the movement detection graph."""

    graph = StateGraph(DetectionGraphState)
    graph.add_node("detect", _detect_node)
    graph.set_entry_point("detect")
    graph.add_edge("detect", END)
    return graph.compile()


def run_detection() -> List[MovementSignal]:
    """Run movement detection and return validated signals."""

    result = build_detection_graph().invoke({"signals": []})
    return [MovementSignal.model_validate(item) for item in result.get("signals", [])]
