from __future__ import annotations

from collections import defaultdict
from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping

from .decisions import apply_decision, condition_failures, projection_has_negative
from .economy import calculate_production, enforce_caps
from .resources import BASE_RESOURCES, apply_resource_change, resource_value


@dataclass
class MoveResult:
    state: dict[str, Any]
    move_number: int
    applied_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    passive_effects: dict[str, list[dict[str, Any]]] = field(default_factory=dict)
    global_passive_effects: list[dict[str, Any]] = field(default_factory=list)
    production_before: dict[str, dict[str, int]] = field(default_factory=dict)
    passive_before: dict[str, dict[str, int]] = field(default_factory=dict)
    globals_before: dict[str, int] = field(default_factory=dict)


@dataclass
class _CountryState:
    resources: dict[str, int]
    disabled_resources: list[str]
    modifiers: dict[str, float]


def current_move(state: Mapping[str, Any]) -> int:
    try:
        return max(1, int(state.get("global_variables", {}).get("move_number", 1)))
    except (TypeError, ValueError):
        return 1


def _country(record: Mapping[str, Any]) -> _CountryState:
    return _CountryState(
        resources={key: int(record.get("resources", {}).get(key, 0)) for key in BASE_RESOURCES},
        disabled_resources=list(record.get("disabled_resources", [])),
        modifiers=dict(record.get("modifiers", {})),
    )


def _schedule(effect: Mapping[str, Any], move: int) -> tuple[int, int, int | None] | None:
    try:
        interval = max(1, int(effect.get("interval", 1)))
    except (TypeError, ValueError):
        interval = 1
    try:
        start = max(1, int(effect.get("start_move", 1)))
    except (TypeError, ValueError):
        start = 1
    try:
        end = int(effect["end_move"]) if effect.get("end_move") is not None else None
    except (TypeError, ValueError):
        end = None
    if move < start or end is not None and move > end or (move - start) % interval:
        return None
    return interval, start, end


def resolve_move(
    source: Mapping[str, Any], *, rules: Mapping[str, Any],
    passive_effects: list[dict[str, Any]], caps: Mapping[str, Any],
) -> MoveResult:
    state = deepcopy(source)
    move = current_move(state)
    result = MoveResult(state=state, move_number=move)
    countries = state.setdefault("countries", {})
    globals_map = state.setdefault("global_variables", {})
    decisions = state.setdefault("control_decisions", {})
    choices = state.setdefault("control_decision_choices", {})
    history = state.setdefault("control_decision_history", {})
    tracked = ("money", "divisions", "ships")

    for name, info in countries.items():
        result.production_before[name] = {key: resource_value(info, key) for key in tracked}
        money, divisions, ships = calculate_production(_country(info), rules)
        for resource, delta in (("money", money), ("divisions", divisions), ("ships", ships)):
            apply_resource_change(info, resource, delta)
        selection = choices.get(name)
        if not selection or int(selection.get("move", 0)) != move:
            continue
        try:
            number = int(selection.get("number"))
        except (TypeError, ValueError):
            continue
        entry = next((item for item in decisions.get(name, []) if int(item.get("number", -1)) == number), None)
        if not entry:
            continue
        local_failed, foreign_failed = condition_failures(entry, state, name)
        if local_failed or foreign_failed or projection_has_negative(state, name, entry):
            if foreign_failed or projection_has_negative(state, name, entry):
                result.failed_decisions[name] = {"number": entry.get("number"), "name": entry.get("name")}
            continue
        apply_decision(state, name, entry)
        usage = history.setdefault(name, {})
        if not isinstance(usage, dict):
            usage = {}
            history[name] = usage
        usage[number] = int(usage.get(number, 0)) + 1
        result.applied_decisions[name] = {
            key: entry.get(key, {} if key.endswith("changes") else None)
            for key in ("number", "name", "resource_changes", "global_changes", "country_resource_changes")
        }

    country_effects: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for effect in passive_effects:
        if not isinstance(effect, Mapping) or effect.get("enabled", True) is False:
            continue
        schedule = _schedule(effect, move)
        if not schedule:
            continue
        interval, start, end = schedule
        effect_id, scope = effect.get("id"), str(effect.get("scope", "country")).strip().lower()
        if scope == "global":
            applied = {}
            for variable, raw_delta in effect.get("global_changes", {}).items():
                try:
                    delta = int(raw_delta)
                except (TypeError, ValueError):
                    continue
                result.globals_before.setdefault(variable, int(globals_map.get(variable, 0)))
                globals_map[variable] = int(globals_map.get(variable, 0)) + delta
                applied[variable] = delta
            if applied:
                result.global_passive_effects.append({"id": effect_id, "scope": "global", "global_changes": applied, "interval": interval, "start_move": start, "end_move": end})
            continue
        targets = {str(name).casefold() for name in effect.get("countries", []) if str(name).strip()}
        for name, info in countries.items():
            if targets and name.casefold() not in targets:
                continue
            applied = {}
            for resource, raw_delta in effect.get("resource_changes", {}).items():
                try:
                    delta = int(raw_delta)
                except (TypeError, ValueError):
                    continue
                result.passive_before.setdefault(name, {}).setdefault(resource, resource_value(info, resource))
                apply_resource_change(info, resource, delta)
                applied[resource] = applied.get(resource, 0) + delta
            for resource, ratio in effect.get("per_building", {}).items():
                try:
                    delta = int(resource_value(info, resource) * float(ratio))
                except (TypeError, ValueError):
                    continue
                if delta == 0:
                    continue
                result.passive_before.setdefault(name, {}).setdefault(resource, resource_value(info, resource))
                apply_resource_change(info, resource, delta)
                applied[resource] = applied.get(resource, 0) + delta
            if applied:
                country_effects[name].append({"id": effect_id, "scope": "country", "resource_changes": effect.get("resource_changes", {}), "per_building": effect.get("per_building", {}), "applied_changes": applied, "interval": interval, "start_move": start, "end_move": end})

    for info in countries.values():
        country = _country(info)
        enforce_caps(country, caps)
        info.setdefault("resources", {}).update(country.resources)
    for name, selection in list(choices.items()):
        if int(selection.get("move", 0)) == move:
            choices.pop(name, None)
    globals_map["move_number"] = move + 1
    result.passive_effects = dict(country_effects)
    return result
