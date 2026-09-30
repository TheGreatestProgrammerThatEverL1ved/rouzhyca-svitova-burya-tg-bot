"""Diagnostic counter commit cost with growing authoritative fact histories."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.application.admin_resources import AdminResourceService
from bot.application.triggers import TriggerService
from bot.database import Database
from bot.domain.event_facts import append_fact


def measure(history: int, repeats: int) -> dict[str, int | float]:
    with tempfile.TemporaryDirectory() as directory:
        db = Database(path=Path(directory) / "state.json", remote_mirror=None)
        for name in ("A", "B"):
            db.create_country(name, {"resources": {"money": 1000, "happiness": 0},
                                     "extra_resources": {}, "disabled_resources": [],
                                     "modifiers": {}, "players": []})
        db.add_admin(10)
        state = db.snapshot()
        for number in range(1, history + 1):
            append_fact(state, "resource_changed", source_kind="admin_resource",
                        source_id=f"historic:{number}", cause_id=f"historic:{number}",
                        country="A", payload={"resource": "happiness", "pool": "regular",
                                               "before": 0, "after": 1,
                                               "requested_delta": 1, "applied_delta": 1})
            state["completed_trades"][str(number)] = {
                "trade_id": str(number), "from_country": "A", "to_country": "B",
                "trade_type": "silent", "offer_from": {"money": 1}, "offer_to": {},
                "completed_move": 1, "completed_at": float(number),
                "provenance": "committed", "sequence": number,
            }
        state["sequence"]["trade_completion_id"] = history
        db.replace_data(state)
        service = TriggerService(db)
        definition = service.save(actor_user_id=10, candidate={
            "name": "Counter benchmark", "enabled": True,
            "source": {"kind": "resource_gain", "country": "A", "resource": "happiness",
                       "pool": "regular", "source_kinds": ["admin_resource"],
                       "threshold": 10, "accumulation": "positive_applied_per_move",
                       "repeat": "each_threshold"},
            "action": {"kind": "effects", "effects": [
                {"type": "add_resource", "target": "acting", "resource": "money", "value": 1}]},
        }).definition
        baseline = db.snapshot()
        assert baseline["trigger_counter_progress"][definition["id"]]["cutover_event_fact_id"] == history
        assert baseline["trigger_counter_progress"][definition["id"]]["cutover_trade_sequence"] == history
        payload_bytes = len(json.dumps(baseline, ensure_ascii=False, separators=(",", ":")).encode())
        timings = []
        for _ in range(repeats):
            db.replace_data(baseline)
            start = perf_counter()
            AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=10)
            timings.append((perf_counter() - start) * 1000)
            final = db.snapshot()
            assert final["trigger_counter_progress"][definition["id"]]["total"] == 1
            assert len(final["trigger_occurrences"]) == 1
        return {"event_facts": history, "completed_trades": history,
                "progress_bytes": len(json.dumps(baseline["trigger_counter_progress"][definition["id"]])),
                "json_bytes": payload_bytes,
                "median_counter_commit_ms": round(statistics.median(timings), 2)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[100, 500])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or any(size < 1 for size in args.sizes):
        parser.error("sizes and repeats must be positive")
    print(json.dumps([measure(size, args.repeats) for size in args.sizes]))


if __name__ == "__main__":
    main()
