#!/usr/bin/env python3
"""Run the isolated load, modern campaign and WT/war whole-game diagnostic."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.diagnostics import DEFAULT_GAME_SIMULATION_FIXTURE, run_game_simulation


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the deterministic isolated whole-game simulation."
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=DEFAULT_GAME_SIMULATION_FIXTURE,
        help="Initial database fixture (default: tests/data/e2e_game_initial.json).",
    )
    parser.add_argument(
        "--work-directory",
        type=Path,
        help="Keep the isolated working database in this directory.",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="Print the structured report as JSON.",
    )
    return parser


def _print_summary(report) -> None:
    timings = report.to_dict()["timings_ms"]
    moves = ", ".join(
        f"{timing.scenario}:{timing.move_number}={timing.duration_ns / 1_000_000:.2f}ms"
        for timing in report.move_timings
    )
    print(
        "PASS whole-game simulation: "
        f"{report.scenario_countries} countries, "
        f"{report.scenario_players} players, "
        f"{report.moves_simulated} moves"
    )
    print(
        "Timings: "
        f"total={timings['total']:.2f}ms, "
        f"load={timings['initialization_load']:.2f}ms, "
        f"telegram={timings['telegram_routing']:.2f}ms, "
        f"admin={timings['admin_operation']:.2f}ms, "
        f"purchase={timings['purchase']:.2f}ms, "
        f"deal={timings['deal_purchase']:.2f}ms, "
        f"trade={timings['trade']:.2f}ms, "
        f"reload={timings['persistence_reload']:.2f}ms, "
        f"save={timings['persistence_saves']:.2f}ms, "
        f"trigger_transactions={timings['trigger_transactions']:.2f}ms, "
        f"resolution_responses={timings['resolution_responses']:.2f}ms"
    )
    print(f"Moves: {moves}")
    print(
        "Operations: "
        f"saves={report.operation_counts['local_database_saves']}, "
        f"telegram_updates={report.operation_counts['telegram_updates']}, "
        f"scheduled_applied={report.operation_counts['scheduled_effects_applied']}, "
        f"scheduled_skipped={report.operation_counts['scheduled_effects_skipped']}, "
        "remote_downloads=0, remote_uploads=0"
    )
    print(f"Stable state: {report.final_state_sha256}")
    phase7 = report.phase7_projection
    print(
        f"WT/war: {len(phase7['stages'])} checkpoints, "
        f"{len(phase7['wt_threshold_receipts'])} WT receipts, "
        f"{len(phase7['long_war_penalty_receipts'])} penalty moves"
    )
    print("Modern campaign: "
          f"{report.operation_counts['modern_countries']} countries, "
          f"{report.operation_counts['modern_players']} players, "
          f"{report.operation_counts['modern_moves']} moves, "
          f"{report.operation_counts['trigger_occurrences']} Trigger occurrences, "
          f"{report.operation_counts['resolutions_created']} Resolutions")


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.work_directory is not None:
            report = run_game_simulation(args.fixture, args.work_directory)
        else:
            with tempfile.TemporaryDirectory(prefix="game-simulation-") as directory:
                report = run_game_simulation(args.fixture, Path(directory))
    except Exception as exc:
        if args.json:
            print(json.dumps({"status": "FAIL", "error_type": type(exc).__name__,
                              "detail": str(exc)}, ensure_ascii=False))
        print(f"FAIL whole-game simulation: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
