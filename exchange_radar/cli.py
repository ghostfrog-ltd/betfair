"""Command-line entrypoint for Exchange Radar."""

from __future__ import annotations

import argparse
from pathlib import Path
import time

import uvicorn

from exchange_radar.core.config import load_betfair_settings, load_settings
from exchange_radar.core.database import init_db
from exchange_radar.pipelines.diagnostics.live import compare_live_strategies
from exchange_radar.pipelines.diagnostics.pocket import validate_volume_pocket
from exchange_radar.pipelines.alerting.graph import run_alerting
from exchange_radar.pipelines.collection.graph import collect_once
from exchange_radar.pipelines.detection.graph import run_detection
from exchange_radar.pipelines.fitness.graph import run_fitness_scoring
from exchange_radar.pipelines.historical.nodes import import_historical_path
from exchange_radar.pipelines.historical.nodes import import_historical_results_path
from exchange_radar.pipelines.historical.replay import run_historical_replay
from exchange_radar.pipelines.paper_trading.graph import run_paper_trade_settlement
from exchange_radar.pipelines.strategy_shadowing.graph import run_strategy_shadowing
from exchange_radar.services.outcomes import maybe_send_simulated_outcome_digest
from exchange_radar.services.slack import SlackNotifier
from exchange_radar.services.summaries import maybe_send_operational_summaries


def main() -> int:
    """Run the Exchange Radar CLI."""

    parser = argparse.ArgumentParser(prog="exchange-radar")
    subparsers = parser.add_subparsers(dest="command")
    subparsers.add_parser("init-db")
    subparsers.add_parser("collect-once")
    subparsers.add_parser("collect-loop")
    subparsers.add_parser("detect-once")
    subparsers.add_parser("shadow-once")
    subparsers.add_parser("settle-once")
    subparsers.add_parser("fitness-once")
    subparsers.add_parser("summaries-once")
    subparsers.add_parser("outcomes-once")
    historical_parser = subparsers.add_parser("import-historical")
    historical_parser.add_argument("path")
    historical_parser.add_argument("--market-type", default="WIN")
    historical_parser.add_argument("--event-type-id", default="7")
    historical_parser.add_argument("--max-files", type=int)
    historical_results_parser = subparsers.add_parser("import-historical-results")
    historical_results_parser.add_argument("path")
    historical_results_parser.add_argument("--max-files", type=int)
    replay_parser = subparsers.add_parser("replay-historical")
    replay_parser.add_argument("--start")
    replay_parser.add_argument("--end")
    replay_parser.add_argument("--max-signals", type=int, default=50000)
    replay_parser.add_argument("--diagnostic-limit", type=int, default=12)
    compare_parser = subparsers.add_parser("compare-live-strategies")
    compare_parser.add_argument("--strategy", default="steam_follow_mid_odds_6_10:v1")
    compare_parser.add_argument("--baseline", default="steam_follow:v1")
    compare_parser.add_argument("--start")
    compare_parser.add_argument("--end")
    compare_parser.add_argument("--diagnostic-limit", type=int, default=12)
    pocket_parser = subparsers.add_parser("validate-pocket")
    pocket_parser.add_argument("--strategy", default="steam_follow_mid_odds_6_10:v1")
    pocket_parser.add_argument("--baseline", default="steam_follow:v1")
    pocket_parser.add_argument("--min-volume", type=float, default=2000.0)
    pocket_parser.add_argument("--max-volume", type=float, default=10000.0)
    pocket_parser.add_argument("--start")
    pocket_parser.add_argument("--end")
    pocket_parser.add_argument("--diagnostic-limit", type=int, default=12)
    subparsers.add_parser("api")
    subparsers.add_parser("slack-test")
    args = parser.parse_args()

    if args.command == "init-db":
        settings = load_settings()
        init_db()
        print(f"Initialized database: {settings.project_database}")
        return 0

    if args.command == "collect-once":
        _print_collection_summary(collect_once())
        _run_post_collection_workflows()
        return 0

    if args.command == "collect-loop":
        interval = load_betfair_settings().collection_interval_seconds
        print(f"Starting collector loop every {interval} seconds.", flush=True)
        while True:
            try:
                _print_collection_summary(collect_once(), loop=True)
                post_summary = _run_post_collection_workflows()
                if post_summary:
                    print(post_summary, flush=True)
            except Exception as exc:
                print(f"Collector tick failed: {exc}", flush=True)
            time.sleep(interval)

    if args.command == "detect-once":
        post_summary = _run_post_collection_workflows()
        print(post_summary or "No new alerts or summaries sent.")
        return 0

    if args.command == "shadow-once":
        signals = run_detection()
        inserted = run_strategy_shadowing(signals)
        print(f"Shadow strategy decisions inserted: {inserted}")
        return 0

    if args.command == "settle-once":
        summary = run_paper_trade_settlement()
        print(
            "Settlement pass: "
            f"{summary.markets_checked} markets checked, "
            f"{summary.closed_markets} closed, "
            f"{summary.paper_trades_settled} paper trades settled, "
            f"{summary.shadow_decisions_settled} shadow decisions settled."
        )
        return 0

    if args.command == "fitness-once":
        scored = run_fitness_scoring()
        print(f"Strategy fitness scores persisted: {scored}")
        return 0

    if args.command == "summaries-once":
        sent = maybe_send_operational_summaries()
        print(f"Operational summaries sent: {sent}")
        return 0

    if args.command == "outcomes-once":
        sent = maybe_send_simulated_outcome_digest()
        print(f"Simulated outcome digests sent: {sent}")
        return 0

    if args.command == "import-historical":
        summary = import_historical_path(
            source_path=Path(args.path),
            market_type=args.market_type,
            event_type_id=args.event_type_id,
            max_files=args.max_files,
        )
        print(
            "Historical import: "
            f"{summary.files_imported}/{summary.files_seen} files, "
            f"{summary.markets_imported}/{summary.markets_seen} markets, "
            f"{summary.runners_seen} runners, "
            f"{summary.snapshots_written} snapshots, "
            f"{summary.lines_read} stream lines."
        )
        return 0

    if args.command == "import-historical-results":
        summary = import_historical_results_path(
            source_path=Path(args.path),
            max_files=args.max_files,
        )
        print(
            "Historical results import: "
            f"{summary.files_imported}/{summary.files_seen} files, "
            f"{summary.markets_seen} markets scanned, "
            f"{summary.results_written} runner results, "
            f"{summary.lines_read} stream lines."
        )
        return 0

    if args.command == "replay-historical":
        summary = run_historical_replay(
            start=args.start,
            end=args.end,
            max_signals=args.max_signals,
            diagnostic_limit=args.diagnostic_limit,
        )
        print(summary.to_text())
        return 0

    if args.command == "compare-live-strategies":
        report = compare_live_strategies(
            strategy_key=args.strategy,
            baseline_key=args.baseline,
            start=args.start,
            end=args.end,
            diagnostic_limit=args.diagnostic_limit,
        )
        print(report.to_text())
        return 0

    if args.command == "validate-pocket":
        report = validate_volume_pocket(
            strategy_key=args.strategy,
            baseline_key=args.baseline,
            min_volume=args.min_volume,
            max_volume=args.max_volume,
            start=args.start,
            end=args.end,
            diagnostic_limit=args.diagnostic_limit,
        )
        print(report.to_text())
        return 0

    if args.command == "api":
        settings = load_settings()
        uvicorn.run(
            "exchange_radar.api.app:app",
            host=settings.api_host,
            port=settings.api_port,
            reload=False,
        )
        return 0

    if args.command == "slack-test":
        SlackNotifier().send_test_message()
        print("Slack test message sent.")
        return 0

    parser.print_help()
    return 1


def _print_collection_summary(summary, loop: bool = False) -> None:
    """Print a concise collection summary."""

    if loop:
        print(
            "Collected "
            f"{summary.snapshots_written} snapshots from "
            f"{summary.markets_seen} markets "
            f"({summary.markets_with_books} books, "
            f"{summary.market_books_failed} failed books).",
            flush=True,
        )
        return

    print(
        "Collected "
        f"{summary.snapshots_written} snapshots from "
        f"{summary.markets_seen} markets "
        f"({summary.runners_seen} runners, {summary.markets_with_books} books, "
        f"{summary.market_books_failed} failed books, {summary.app_key_mode} key)."
    )


def _run_post_collection_workflows() -> str:
    """Run post-collection detection, settlement, scoring, and summaries."""

    signals = run_detection()
    shadow_decisions = run_strategy_shadowing(signals)
    alerts_created = run_alerting(signals)
    settlement = run_paper_trade_settlement()
    settled_count = (
        settlement.paper_trades_settled + settlement.shadow_decisions_settled
    )
    fitness_scores = run_fitness_scoring() if settled_count > 0 else 0
    outcome_digests = maybe_send_simulated_outcome_digest()
    summaries_sent = maybe_send_operational_summaries()
    if (
        shadow_decisions == 0
        and alerts_created == 0
        and settled_count == 0
        and fitness_scores == 0
        and outcome_digests == 0
        and summaries_sent == 0
    ):
        return ""
    return (
        f"Post-collection workflows: {len(signals)} signals, "
        f"{shadow_decisions} shadow decisions, "
        f"{alerts_created} alerts, "
        f"{settled_count} settlements, "
        f"{fitness_scores} fitness scores, "
        f"{outcome_digests} outcome digests, "
        f"{summaries_sent} summaries."
    )


if __name__ == "__main__":
    raise SystemExit(main())
