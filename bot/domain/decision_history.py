"""Authoritative consumption history for Control Decisions."""
from __future__ import annotations

from typing import Any, Mapping
from uuid import uuid4


def legacy_definition_id(country: str, number: int) -> str:
    return f"legacy:{country}:{number}"


def normalize_history(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {"legacy_counts": {}, "uses": []}
    if "legacy_counts" in raw or "uses" in raw:
        counts_raw = raw.get("legacy_counts", {})
        uses_raw = raw.get("uses", [])
    else:
        counts_raw, uses_raw = raw, []
    counts: dict[str, dict[int, int]] = {}
    if isinstance(counts_raw, dict):
        for country, entries in counts_raw.items():
            parsed: dict[int, int] = {}
            if isinstance(entries, dict):
                for key, value in entries.items():
                    try:
                        number, count = int(key), int(value)
                    except (TypeError, ValueError):
                        continue
                    if count > 0:
                        parsed[number] = count
            elif isinstance(entries, list):
                for value in entries:
                    try:
                        number = int(value)
                    except (TypeError, ValueError):
                        continue
                    parsed[number] = parsed.get(number, 0) + 1
            if parsed:
                counts[str(country)] = dict(sorted(parsed.items()))
    uses = []
    if isinstance(uses_raw, list):
        for use in uses_raw:
            if not isinstance(use, dict):
                continue
            try:
                number, move, revision = (int(use[key]) for key in ("number", "source_move", "revision"))
            except (KeyError, TypeError, ValueError):
                continue
            if not all(use.get(key) for key in ("id", "country", "definition_id")) or move < 1:
                continue
            uses.append({
                "id": str(use["id"]), "country": str(use["country"]),
                "number": number, "definition_id": str(use["definition_id"]),
                "revision": revision, "name": str(use.get("name", "")),
                "source_move": move,
            })
    return {"legacy_counts": counts, "uses": uses}


def history(state: Mapping[str, Any]) -> dict[str, Any]:
    return normalize_history(state.get("control_decision_history"))


def uses(state: Mapping[str, Any], *, country: str | None = None,
         number: int | None = None, definition_id: str | None = None,
         move: int | None = None) -> list[dict[str, Any]]:
    return [use for use in history(state)["uses"]
            if (country is None or use["country"] == country)
            and (number is None or use["number"] == number)
            and (definition_id is None or use["definition_id"] == definition_id)
            and (move is None or use["source_move"] == move)]


def count(state: Mapping[str, Any], country: str, number: int,
          *, definition_id: str | None = None) -> int:
    record = history(state)
    legacy = record["legacy_counts"].get(country, {}).get(number, 0)
    if definition_id is not None and definition_id != legacy_definition_id(country, number):
        legacy = 0
    return legacy + len([use for use in record["uses"]
                         if use["country"] == country and use["number"] == number
                         and (definition_id is None or use["definition_id"] == definition_id)])


def total_count(state: Mapping[str, Any], country: str) -> int:
    record = history(state)
    return sum(record["legacy_counts"].get(country, {}).values()) + sum(
        use["country"] == country for use in record["uses"]
    )


def reference_exists(
    state: Mapping[str, Any], country: str, number: int,
    *, definition_id: str | None = None,
) -> bool:
    """Accept active definitions or retained history without rebinding an exact ID."""
    for entry in state.get("control_decisions", {}).get(country, []):
        if not isinstance(entry, Mapping):
            continue
        try:
            entry_number = int(entry.get("number"))
        except (TypeError, ValueError):
            continue
        if entry_number == number and (
            definition_id is None
            or str(entry.get("id") or legacy_definition_id(country, number)) == definition_id
        ):
            return True
    record = history(state)
    if record["legacy_counts"].get(country, {}).get(number, 0) and (
        definition_id is None or definition_id == legacy_definition_id(country, number)
    ):
        return True
    return any(
        use["country"] == country and use["number"] == number
        and (definition_id is None or use["definition_id"] == definition_id)
        for use in record["uses"]
    )


def used(state: Mapping[str, Any], country: str, number: int,
         *, definition_id: str | None = None) -> bool:
    return count(state, country, number, definition_id=definition_id) > 0


def used_in_move(state: Mapping[str, Any], country: str, number: int, move: int,
                 *, definition_id: str | None = None) -> bool:
    return bool(uses(state, country=country, number=number,
                     definition_id=definition_id, move=move))


def counts_for_country(state: Mapping[str, Any], country: str) -> dict[int, int]:
    record = history(state)
    numbers = set(record["legacy_counts"].get(country, {}))
    numbers.update(use["number"] for use in record["uses"] if use["country"] == country)
    return {number: count(state, country, number) for number in sorted(numbers)}


def append_use(state: dict[str, Any], country: str, entry: Mapping[str, Any], move: int) -> dict[str, Any]:
    record = state.get("control_decision_history")
    if (not isinstance(record, dict) or not isinstance(record.get("uses"), list)
            or not isinstance(record.get("legacy_counts"), dict)):
        record = history(state)
        state["control_decision_history"] = record
    use = {
        "id": uuid4().hex, "country": country, "number": int(entry["number"]),
        "definition_id": str(entry.get("id") or legacy_definition_id(country, int(entry["number"]))),
        "revision": int(entry.get("revision", 1)), "name": str(entry.get("name", "")),
        "source_move": move,
    }
    record["uses"].append(use)
    return use
