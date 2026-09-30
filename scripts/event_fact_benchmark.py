"""Diagnostic Step 8.1 JSON payload, source scan and commit benchmark."""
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
from bot.database import Database
from bot.domain.event_facts import append_fact, source_refs


def measure(count: int, repeats: int) -> dict[str, float | int]:
    with tempfile.TemporaryDirectory() as directory:
        db = Database(path=Path(directory) / "state.json", remote_mirror=None)
        db.create_country("A", {"name": "A", "resources": {"happiness": 10},
                                "extra_resources": {}, "disabled_resources": [],
                                "modifiers": {}, "players": []})
        state = db.snapshot()
        for number in range(count):
            append_fact(state, "resource_changed", source_kind="benchmark",
                        source_id=str(number), cause_id=f"benchmark:{number}", country="A",
                        payload={"resource": "happiness", "pool": "regular", "before": 10,
                                 "after": 11, "requested_delta": 1, "applied_delta": 1})
        payload_bytes = len(json.dumps(state, ensure_ascii=False, separators=(",", ":")).encode())
        db.replace_data(state)
        scans = []
        for _ in range(repeats):
            start = perf_counter()
            assert len(list(source_refs(db.snapshot(), kind="resource_changed"))) == count
            scans.append((perf_counter() - start) * 1000)
        commits = []
        for _ in range(repeats):
            start = perf_counter()
            AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=1)
            commits.append((perf_counter() - start) * 1000)
        return {"facts": count, "json_bytes": payload_bytes,
                "bytes_per_fact": round(payload_bytes / count, 1),
                "median_scan_ms": round(statistics.median(scans), 2),
                "median_commit_ms": round(statistics.median(commits), 2)}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", nargs="+", type=int, default=[1000, 5000])
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1 or any(size < 1 for size in args.sizes):
        parser.error("sizes and repeats must be positive")
    print(json.dumps([measure(size, args.repeats) for size in args.sizes]))


if __name__ == "__main__":
    main()
