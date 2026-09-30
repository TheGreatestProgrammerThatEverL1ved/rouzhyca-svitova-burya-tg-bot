"""Diagnostic recurring Trigger commit cost with persisted occurrences and facts."""
from __future__ import annotations

import argparse
import json
import statistics
import sys
import tempfile
from pathlib import Path
from time import perf_counter

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from bot.application.moves import MoveService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.database import Database
from bot.domain.event_facts import append_fact
from bot.domain.triggers import schedule_source


def measure(occurrences: int, repeats: int) -> dict[str, int | float]:
    with tempfile.TemporaryDirectory() as directory:
        db = Database(path=Path(directory) / "state.json", remote_mirror=None)
        db.create_country("A", {"resources": {"money": 0}, "extra_resources": {},
                                "disabled_resources": [], "modifiers": {}, "players": []})
        db.commit(lambda state: state["admins"].append(10))
        SpiritService(db).save(actor_user_id=10, candidate={
            "id": "s", "country": "A", "name": "Spirit", "description": "",
            "active": True, "modifiers": {},
        })
        definition = TriggerService(db).save(actor_user_id=10, candidate={
            "name": "Recurring", "enabled": True,
            "source": {"kind": "spirit_tick", "country": "A", "spirit_id": "s",
                       "anchor": "campaign", "first_move": 1, "interval_moves": 1},
            "conditions": [], "action": {"kind": "effects", "effects": [
                {"type": "add_resource", "target": "acting", "resource": "money", "value": 1}]},
        }).definition
        state = db.snapshot()
        for move in range(1, occurrences + 1):
            record = schedule_source(state, definition, identity=f"spirit:s:move:{move}",
                                     related_id="s", move=move, available_move=move)
            assert record is not None
            state["trigger_occurrences"][record["id"]].update(
                status="applied", result={"move": move, "effects": []})
        for number in range(occurrences * 5):
            append_fact(state, "resource_changed", source_kind="benchmark",
                        source_id=str(number), cause_id=f"benchmark:{number}", country="A",
                        payload={"resource": "money", "pool": "regular", "before": 0,
                                 "after": 1, "requested_delta": 1, "applied_delta": 1})
        state["global_variables"]["move_number"] = occurrences + 1
        payload_bytes = len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode())
        timings = []
        for _ in range(repeats):
            db.replace_data(state)
            start = perf_counter()
            MoveService(db).progress(caps={}, expected_move=occurrences + 1)
            timings.append((perf_counter() - start) * 1000)
            assert len(db.snapshot()["trigger_occurrences"]) == occurrences + 1
        return {"occurrences": occurrences, "facts": occurrences * 5 + 1,
                "json_bytes": payload_bytes,
                "median_move_commit_ms": round(statistics.median(timings), 2)}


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
