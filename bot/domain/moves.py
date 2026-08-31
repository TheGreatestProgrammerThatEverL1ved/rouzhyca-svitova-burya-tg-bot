from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping

from .campaign_effects import apply_scheduled_effects
from .campaign_modifiers import resolve_all_effective_modifiers
from .state_changes import apply_changes, condition_failures, projection_has_negative
from .economy import calculate_production, enforce_caps
from .resources import BASE_RESOURCES, apply_resource_change


@dataclass
class MoveResult:
    state: dict[str, Any]
    move_number: int
    applied_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    applied_scheduled_effects: list[dict[str, Any]] = field(default_factory=list)
    skipped_scheduled_effects: list[dict[str, Any]] = field(default_factory=list)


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


def _country(
    record: Mapping[str, Any], modifiers: Mapping[str, Any]
) -> _CountryState:
    return _CountryState(
        resources={key: int(record.get("resources", {}).get(key, 0)) for key in BASE_RESOURCES},
        disabled_resources=list(record.get("disabled_resources", [])),
        modifiers=dict(modifiers),
    )


def resolve_move(
    source: Mapping[str, Any], *, caps: Mapping[str, Any],
) -> MoveResult:
    state = deepcopy(source)
    move = current_move(state)
    result = MoveResult(state=state, move_number=move)
    countries = state.setdefault("countries", {})
    globals_map = state.setdefault("global_variables", {})
    decisions = state.setdefault("control_decisions", {})
    choices = state.setdefault("control_decision_choices", {})
    history = state.setdefault("control_decision_history", {})
    production_snapshot = deepcopy(state)
    production_modifiers = resolve_all_effective_modifiers(production_snapshot)

    for name, info in countries.items():
        money, divisions, ships = calculate_production(
            _country(info, production_modifiers.get(name, {}))
        )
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
        apply_changes(state, name, entry)
        usage = history.setdefault(name, {})
        if not isinstance(usage, dict):
            usage = {}
            history[name] = usage
        usage[number] = int(usage.get(number, 0)) + 1
        result.applied_decisions[name] = {
            key: entry.get(key, {} if key.endswith("changes") else None)
            for key in ("number", "name", "resource_changes", "global_changes", "country_resource_changes")
        }

    scheduled_result = apply_scheduled_effects(
        state, move, state.get("scheduled_campaign_effects", [])
    )
    result.applied_scheduled_effects = scheduled_result.applied
    result.skipped_scheduled_effects = scheduled_result.skipped
    cap_snapshot = deepcopy(state)
    cap_modifiers = resolve_all_effective_modifiers(cap_snapshot)
    for name, info in countries.items():
        enforce_caps(info, caps, cap_modifiers.get(name, {}))
    for name, selection in list(choices.items()):
        if int(selection.get("move", 0)) == move:
            choices.pop(name, None)
    globals_map["move_number"] = move + 1
    return result
