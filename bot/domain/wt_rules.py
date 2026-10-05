"""One-time World Tension consequences and live threshold rules."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .resources import (MILITARY_RESOURCES, apply_resource_change, resource_value,
                        total_military_strength)
from .event_facts import resource_change


DEFAULT_THRESHOLDS: dict[str, dict[str, Any]] = {
    "25": {"revision": 1, "effects": {"money": -100}},
    "50": {"revision": 1, "effects": {"happiness": -15},
           "building_base_increment": 50},
    "75": {"revision": 1, "effects": {"money": -150, "divisions": 20, "ships": 10}},
    "100": {"revision": 1, "effects": {"factories": -3,
             "military_factories": 1, "happiness": -20}},
}
BUILDINGS = frozenset({"factories", "military_factories", "shipyards"})


def global_values(state: Mapping[str, Any]) -> dict[str, Any]:
    """Expose World War with globals without duplicating its persisted state."""
    values = dict(state.get("global_variables", {}))
    values["world_war"] = state.get("world_war", 0)
    return values


def validate_thresholds(raw: Any) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, Mapping):
        raise ValueError("WT threshold definitions must be an object")
    result = {}
    for key, definition in raw.items():
        if (not isinstance(key, str) or not key.isdecimal() or int(key) <= 0
                or str(int(key)) != key
                or not isinstance(definition, Mapping)
                or set(definition) - {"revision", "effects", "building_base_increment"}
                or type(definition.get("revision")) is not int
                or definition["revision"] < 1):
            raise ValueError("invalid WT threshold definition")
        effects = definition.get("effects")
        if (not isinstance(effects, Mapping)
                or any(not isinstance(name, str) or not name or type(delta) is not int
                       for name, delta in effects.items())):
            raise ValueError(f"invalid WT threshold effects: {key}")
        increment = definition.get("building_base_increment", 0)
        if type(increment) is not int or increment < 0:
            raise ValueError(f"invalid WT building increment: {key}")
        result[key] = deepcopy(dict(definition))
    return result


def validate_receipts(raw: Any, definitions: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    if not isinstance(raw, Mapping):
        raise ValueError("WT threshold receipts must be an object")
    result = {}
    for key, receipt in raw.items():
        if (key not in definitions or not isinstance(receipt, Mapping)
                or receipt.get("threshold") != int(key)
                or type(receipt.get("move")) is not int
                or receipt["move"] < 1
                or type(receipt.get("wt")) is not int
                or not isinstance(receipt.get("source"), str)
                or receipt["source"] not in {"automatic", "manual"}
                or type(receipt.get("revision")) is not int):
            raise ValueError(f"invalid WT threshold receipt: {key}")
        result[key] = deepcopy(dict(receipt))
    return result


def tension(state: Mapping[str, Any]) -> int:
    value = state.get("global_variables", {}).get("tension", 0)
    if type(value) is not int:
        raise ValueError("World Tension must be an integer")
    return value


def building_base_increment(state: Mapping[str, Any], resource: str) -> int:
    if resource not in BUILDINGS:
        return 0
    wt = tension(state)
    return sum(definition.get("building_base_increment", 0)
               for key, definition in validate_thresholds(
                   state.get("wt_thresholds", DEFAULT_THRESHOLDS)).items()
               if wt >= int(key))


def fire_threshold(state: dict[str, Any], key: str, *, source: str,
                   cause_id: str | None = None) -> None:
    definitions = validate_thresholds(state.get("wt_thresholds", DEFAULT_THRESHOLDS))
    if key not in definitions:
        raise ValueError("unknown WT threshold")
    receipts = state.setdefault("wt_threshold_receipts", {})
    if key in receipts:
        raise ValueError("WT threshold already fired")
    definition = definitions[key]
    if not definition["effects"]:
        raise ValueError("WT threshold has no one-time consequence")
    for country_name, country in state.get("countries", {}).items():
        for resource, delta in definition["effects"].items():
            balance = (total_military_strength(country, resource)
                       if resource in MILITARY_RESOURCES else resource_value(country, resource))
            applied = max(-balance, delta) if delta < 0 else delta
            apply_resource_change(country, resource, applied)
            resource_change(state, source_kind="wt_threshold", source_id=key,
                            cause_id=cause_id or f"wt:{key}", country=country_name,
                            resource=resource, before=balance, requested_delta=delta,
                            after=balance + applied, related_id=key,
                            pool="aggregate" if resource in MILITARY_RESOURCES else "regular")
    receipts[key] = {"threshold": int(key), "revision": definition["revision"],
                     "move": int(state.get("global_variables", {}).get("move_number", 1)),
                     "wt": tension(state), "source": source}


def apply_wt_transition(state: dict[str, Any], before: int, after: int,
                        *, cause_id: str | None = None) -> list[str]:
    if type(before) is not int or type(after) is not int:
        raise ValueError("World Tension must be an integer")
    definitions = validate_thresholds(state.get("wt_thresholds", DEFAULT_THRESHOLDS))
    fired = []
    for key in sorted(definitions, key=int):
        if (definitions[key]["effects"] and before < int(key) <= after
                and key not in state.get("wt_threshold_receipts", {})):
            fire_threshold(state, key, source="automatic", cause_id=cause_id)
            fired.append(key)
    return fired
