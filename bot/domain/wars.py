"""War occurrence transitions and move-based duration accounting."""
from __future__ import annotations

from typing import Any, Mapping
from .event_facts import resource_change

NON_PLAYER_COUNTRY = "Non-player country"


class ReservedCountryNameError(ValueError):
    pass


def is_reserved_country_name(name: Any) -> bool:
    return isinstance(name, str) and name.strip().casefold() == NON_PLAYER_COUNTRY.casefold()


def require_playable_country_name(name: Any) -> None:
    if is_reserved_country_name(name):
        raise ReservedCountryNameError(
            f"{NON_PLAYER_COUNTRY!r} is reserved as a war participant, not a playable country"
        )


class WarParticipantError(ValueError):
    pass


def _current_move(state: Mapping[str, Any]) -> int:
    from .moves import current_move
    return current_move(state)


def war_id(number: int) -> str:
    return f"war {number}"


def war_number(value: Any) -> int | None:
    if not isinstance(value, str) or not value.startswith("war "):
        return None
    digits = value[4:]
    if not digits.isdecimal():
        return None
    try:
        number = int(digits)
    except ValueError:
        return None
    return number if war_id(number) == value else None


def active_war(state: Mapping[str, Any], country_a: str, country_b: str) -> tuple[str, dict[str, Any]] | None:
    pair = sorted((country_a.strip(), country_b.strip()))
    for key, entry in state.get("wars", {}).items():
        if entry.get("ended_at") is None and entry.get("countries") == pair:
            return key, entry
    return None


def start_war(state: dict[str, Any], country_a: str, country_b: str, *,
              timestamp: float, actor_id: int | None = None,
              markers: Mapping[str, Any] | None = None) -> dict[str, Any]:
    country_a, country_b = country_a.strip(), country_b.strip()
    if country_a == country_b or not country_a or not country_b:
        raise WarParticipantError("two distinct war participants are required")
    countries = state.get("countries", {})
    if any(name != NON_PLAYER_COUNTRY and name not in countries for name in (country_a, country_b)):
        raise WarParticipantError("war participant unavailable")
    if country_a == NON_PLAYER_COUNTRY and country_b == NON_PLAYER_COUNTRY:
        raise WarParticipantError("a real country is required")
    existing = active_war(state, country_a, country_b)
    if existing:
        key, entry = existing
        return {**entry, "key": key}
    sequence = state.setdefault("sequence", {})
    number = sequence.get("war_id", 0)
    if type(number) is not int or number < 0:
        number = 0
    number = max(number, len(state["wars"]))
    existing_ids = {entry.get("id") for entry in state["wars"].values()
                    if isinstance(entry, dict)}
    prior_numbers = [war_number(value) for value in (*state["wars"].keys(), *existing_ids)]
    number = max(number, max((value + 1 for value in prior_numbers if value is not None), default=0))
    key = war_id(number)
    while key in state["wars"] or key in existing_ids:
        number += 1
        key = war_id(number)
    sequence["war_id"] = number + 1
    entry = {
        "id": key, "countries": sorted((country_a, country_b)),
        "started_move": _current_move(state), "ended_move": None,
        "started_at": timestamp, "ended_at": None,
        "started_by": actor_id, "ended_by": None,
        "start_decisions": dict(markers or {}), "end_decisions": {},
        "end_reason": None, "end_metadata": {},
    }
    state["wars"][key] = entry
    state.setdefault("_trigger_source_refs", []).append({
        "id": f"war_started:{key}", "kind": "war_started",
        "move": entry["started_move"], "related_id": key, "cause_id": key,
    })
    return {**entry, "key": key}


def end_war(state: dict[str, Any], *, timestamp: float,
            war_key: str | None = None, country_a: str | None = None,
            country_b: str | None = None, actor_id: int | None = None,
            markers: Mapping[str, Any] | None = None, reason: str | None = None,
            metadata: Mapping[str, Any] | None = None) -> dict[str, Any] | None:
    if war_key is not None:
        wars = state.setdefault("wars", {})
        entry = wars.get(war_key)
        selected = (war_key, entry) if entry else next(
            ((key, war) for key, war in wars.items() if war.get("id") == war_key), None)
    elif country_a is not None and country_b is not None:
        selected = active_war(state, country_a, country_b)
    else:
        selected = None
    if not selected:
        return None
    key, entry = selected
    if (country_a is not None and country_b is not None
            and entry.get("countries") != sorted((country_a.strip(), country_b.strip()))):
        return None
    if entry.get("ended_at") is not None:
        return None
    entry["ended_at"] = timestamp
    entry["ended_move"] = _current_move(state)
    entry["ended_by"] = actor_id
    entry["end_decisions"] = dict(markers or {})
    entry["end_reason"] = reason or entry.get("end_reason")
    if metadata is not None:
        entry["end_metadata"] = dict(metadata)
    state.setdefault("_trigger_source_refs", []).append({
        "id": f"war_ended:{key}", "kind": "war_ended",
        "move": entry["ended_move"], "related_id": key, "cause_id": key,
    })
    return {**entry, "key": key}


def apply_long_war_penalty(state: dict[str, Any], move: int) -> list[str]:
    """Run on entry to *move*, after the prior move closes and before due triggers."""
    eligible = set()
    countries = state.get("countries", {})
    for war in state.get("wars", {}).values():
        started_move = war.get("started_move")
        if type(started_move) is not int or started_move < 1 or started_move > move - 1:
            started_move = move - 1
            war["started_move"] = started_move
        if war.get("ended_at") is not None or move - started_move < 3:
            continue
        eligible.update(name for name in war["countries"]
                        if name != NON_PLAYER_COUNTRY and name in countries)
    receipts = state.setdefault("long_war_penalty_receipts", {})
    already_applied = set(receipts.get(str(move), []))
    applied = []
    for name in sorted(eligible):
        if name in already_applied:
            continue
        resources = countries[name].setdefault("resources", {})
        before = int(resources.get("happiness", 0))
        resources["happiness"] = max(0, before - 7)
        resource_change(state, source_kind="long_war_penalty", source_id=f"{move}:{name}",
                        cause_id=f"move:{move}", country=name, resource="happiness",
                        before=before, requested_delta=-7, after=resources["happiness"])
        applied.append(name)
    if applied:
        receipts[str(move)] = sorted(already_applied.union(applied))
    return applied
