from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from .campaign_effects import apply_scheduled_effects
from .campaign_modifiers import resolve_all_effective_modifiers
from .state_changes import apply_changes, condition_failures, projection_has_negative
from .economy import calculate_production, enforce_caps
from .resources import BASE_RESOURCES, apply_resource_change
from .decision_history import append_use, count as decision_use_count, legacy_definition_id
from .target_slots import normalize_runtime_definition
from .triggers import decision_use_scheduling_issue, schedule_decision_use
from .wars import apply_long_war_penalty


@dataclass
class MoveResult:
    state: dict[str, Any]
    move_number: int
    before_resources: dict[str, dict[str, int]] = field(default_factory=dict)
    applied_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    branch_uses: list[dict[str, Any]] = field(default_factory=list)
    created_trigger_ids: list[str] = field(default_factory=list)
    created_resolution_ids: list[str] = field(default_factory=list)
    applied_triggers: list[dict[str, Any]] = field(default_factory=list)
    skipped_triggers: list[dict[str, Any]] = field(default_factory=list)
    failed_triggers: list[dict[str, Any]] = field(default_factory=list)
    dispatched_triggers: list[dict[str, Any]] = field(default_factory=list)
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
    validate_branch: Callable[[dict[str, Any], str, Mapping[str, Any], int], str | None] | None = None,
) -> MoveResult:
    state = deepcopy(source)
    move = current_move(state)
    tracked = ("money", "divisions", "ships")
    result = MoveResult(
        state=state,
        move_number=move,
        before_resources={name: {key: int(info.get("resources", {}).get(key, 0))
                                 for key in tracked}
                          for name, info in state.get("countries", {}).items()},
    )
    countries = state.setdefault("countries", {})
    globals_map = state.setdefault("global_variables", {})
    decisions = state.setdefault("control_decisions", {})
    choices = state.setdefault("control_decision_choices", {})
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
        if not entry.get("enabled", True):
            continue
        definition_id = entry.get("id") or legacy_definition_id(name, number)
        maximum = int(entry.get("max_uses", 1))
        if maximum > 0 and decision_use_count(state, name, number, definition_id=definition_id) >= maximum:
            continue
        local_failed, foreign_failed = condition_failures(entry, state, name)
        if local_failed or foreign_failed or projection_has_negative(state, name, entry):
            if foreign_failed or projection_has_negative(state, name, entry):
                result.failed_decisions[name] = {"number": entry.get("number"), "name": entry.get("name")}
            continue
        if any(key in entry for key in ("player_branch", "approval_stages", "target_slots")):
            try:
                normalize_runtime_definition(entry, countries=countries)
                issue = validate_branch(state, name, entry, move) if validate_branch else None
            except (TypeError, ValueError) as exc:
                issue = str(exc)
            if issue:
                result.failed_decisions[name] = {
                    "number": entry.get("number"), "name": entry.get("name"),
                    "reason": "invalid_branch", "detail": issue,
                    "approval_definition": "approval_stages" in entry,
                }
                continue
        scheduling_issue = decision_use_scheduling_issue(state, name, definition_id)
        if scheduling_issue:
            result.failed_decisions[name] = {
                "number": entry.get("number"), "name": entry.get("name"),
                "reason": "trigger_scheduling_unavailable", "detail": scheduling_issue,
            }
            continue
        apply_changes(state, name, entry)
        use = append_use(state, name, entry, move)
        result.created_trigger_ids.extend(
            occurrence["id"] for occurrence in schedule_decision_use(state, use)
        )
        if any(key in entry for key in ("player_branch", "approval_stages", "target_slots")):
            result.branch_uses.append({"country": name, "use": use,
                                       "definition": deepcopy(entry)})
        result.applied_decisions[name] = {
            key: entry.get(key, {} if key.endswith("changes") else None)
            for key in ("number", "name", "resource_changes", "global_changes", "country_resource_changes", "effects")
        }
        if any(key in entry for key in ("player_branch", "approval_stages", "target_slots")):
            result.applied_decisions[name]["branch_pending"] = True
            if "player_branch" in entry or "target_slots" in entry:
                result.applied_decisions[name]["choice_pending"] = True
            if "approval_stages" in entry:
                result.applied_decisions[name]["approval_pending"] = True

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
    state["global_variables"]["move_number"] = move + 1
    # Opening-move rules run after the previous move's Decisions/effects, before due Triggers.
    apply_long_war_penalty(state, move + 1)
    return result
