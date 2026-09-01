#!/usr/bin/env python3
"""Run the isolated Phase 4 whole-game simulation and benchmark."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
import tempfile


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from bot.diagnostics import run_game_simulation


DEFAULT_FIXTURE = PROJECT_ROOT / "tests" / "data" / "e2e_game_initial.json"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Run the deterministic isolated whole-game simulation."
    )
    parser.add_argument(
        "--fixture",
        type=Path,
        default=DEFAULT_FIXTURE,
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
        f"{timing.move_number}={timing.duration_ns / 1_000_000:.2f}ms"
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
        f"reload={timings['persistence_reload']:.2f}ms"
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


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        if args.work_directory is not None:
            report = run_game_simulation(args.fixture, args.work_directory)
        else:
            with tempfile.TemporaryDirectory(prefix="game-simulation-") as directory:
                report = run_game_simulation(args.fixture, Path(directory))
    except Exception as exc:
        print(f"FAIL whole-game simulation: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2))
    else:
        _print_summary(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
