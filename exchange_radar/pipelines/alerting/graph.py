"""LangGraph wrapper for alert processing."""

from __future__ import annotations

from typing import Any, Dict, List, TypedDict

from langgraph.graph import END, StateGraph

from exchange_radar.models.signals import MovementSignal
from exchange_radar.pipelines.alerting.nodes import process_signals


class AlertingGraphState(TypedDict, total=False):
    """LangGraph state for alerting."""

    signals: List[Dict[str, Any]]
    alerts_created: int


def _alert_node(state: AlertingGraphState) -> AlertingGraphState:
    """Process validated movement signals into alerts."""

    signals = [MovementSignal.model_validate(item) for item in state.get("signals", [])]
    return {"signals": state.get("signals", []), "alerts_created": process_signals(signals)}


def build_alerting_graph():
    """Build the alerting graph."""

    graph = StateGraph(AlertingGraphState)
    graph.add_node("alert", _alert_node)
    graph.set_entry_point("alert")
    graph.add_edge("alert", END)
    return graph.compile()


def run_alerting(signals: List[MovementSignal]) -> int:
    """Run Slack alerting and paper-trade creation for detected signals."""

    result = build_alerting_graph().invoke(
        {"signals": [signal.model_dump() for signal in signals], "alerts_created": 0}
    )
    return int(result.get("alerts_created", 0))
