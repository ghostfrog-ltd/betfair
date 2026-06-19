"""Tests for collection scan-run failure bookkeeping."""

from __future__ import annotations

import unittest
from unittest.mock import patch

from exchange_radar.models.collection import CollectionState
from exchange_radar.pipelines.collection import graph
from exchange_radar.pipelines.collection.nodes import start_scan_run


class _FailingCollectionGraph:
    """Fake graph that raises after receiving a pre-created scan id."""

    def __init__(self, expected_scan_run_id: int) -> None:
        self.expected_scan_run_id = expected_scan_run_id

    def invoke(self, state: dict) -> dict:
        """Raise after proving the scan id is present in graph state."""

        current = CollectionState.model_validate(state)
        if current.scan_run_id != self.expected_scan_run_id:
            raise AssertionError("collection graph did not receive the scan_run_id")
        raise RuntimeError("simulated Betfair failure")


class CollectionFailureTest(unittest.TestCase):
    """Verify failed collection ticks are closed as failed scan runs."""

    def test_collect_once_marks_precreated_scan_failed(self) -> None:
        """A graph failure after scan creation should update the same scan row."""

        failures = []

        def fake_start_scan_run(state: dict) -> dict:
            current = CollectionState.model_validate(state)
            current.scan_run_id = 123
            return current.model_dump()

        def fake_mark_scan_failed(scan_run_id: int, exc: Exception) -> None:
            failures.append((scan_run_id, str(exc)))

        with patch.object(graph, "start_scan_run", fake_start_scan_run), patch.object(
            graph, "build_collection_graph", lambda: _FailingCollectionGraph(123)
        ), patch.object(graph, "mark_scan_failed", fake_mark_scan_failed):
            with self.assertRaisesRegex(RuntimeError, "simulated Betfair failure"):
                graph.collect_once()

        self.assertEqual(failures, [(123, "simulated Betfair failure")])

    def test_start_scan_run_reuses_existing_scan_id(self) -> None:
        """The LangGraph start node should not insert a duplicate scan row."""

        state = CollectionState(scan_run_id=456).model_dump()
        with patch(
            "exchange_radar.pipelines.collection.nodes.get_connection",
            side_effect=AssertionError("unexpected database insert"),
        ):
            result = start_scan_run(state)

        self.assertEqual(CollectionState.model_validate(result).scan_run_id, 456)


if __name__ == "__main__":
    unittest.main()
