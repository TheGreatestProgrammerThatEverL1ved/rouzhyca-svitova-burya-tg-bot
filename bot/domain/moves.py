from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from .campaign_effects import apply_scheduled_effects
from .campaign_modifiers import resolve_all_effective_modifiers
from .state_changes import (apply_changes, condition_failures, conditions, projection_failure,
                            ProjectionFailure, condition_has_foreign_dependency)
from .economy import calculate_production, enforce_caps
from .resources import BASE_RESOURCES, apply_resource_change, resource_value, repair_infrastructure
from .decision_history import append_use, count as decision_use_count, legacy_definition_id
from .decision_approvals import partition_approval_conditions
from .structured_conditions import EvaluationContext
from .target_slots import normalize_runtime_definition
from .triggers import decision_use_scheduling_issue, schedule_decision_use
from .wars import apply_long_war_penalty
from .event_facts import append_fact, reconcile_caps, resource_change
from .effect_policy import EffectExecutionPolicy
from .decision_failures import DecisionFailure, DecisionFailureReason


@dataclass
class MoveResult:
    state: dict[str, Any]
    move_number: int
    before_resources: dict[str, dict[str, int]] = field(default_factory=dict)
    applied_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    failed_decisions: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Historical failed_decisions owns public announcements. Private diagnostics
    # also include silent skips and must never broaden that public contract.
    decision_failures: dict[str, DecisionFailure] = field(default_factory=dict)
    applied_decision_uses: dict[str, dict[str, Any]] = field(default_factory=dict)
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
    for country in state.get("countries", {}).values():
        repair_infrastructure(country)
    move = current_move(state)
    first_event = state.get("sequence", {}).get("event_fact_id", 0)
    tracked = ("money", "divisions", "ships")
    result = MoveResult(
        state=state,
        move_number=move,
        before_resources={name: {key: int(info.get("resources", {}).get(key, 0))
                                 for key in tracked}
                          for name, info in state.get("countries", {}).items()},
    )
    countries = state.setdefault("countries", {})
    state.setdefault("global_variables", {})
    state.setdefault("control_decisions", {})
    choices = state.setdefault("control_decision_choices", {})

    # S0 follows infrastructure repair and precedes every use/effect. Ordinary
    # predicates (including approval partitioning) never see same-phase changes.
    eligibility_state = deepcopy(state)
    eligible: list[tuple[str, dict[str, Any], str]] = []
    for name in eligibility_state["countries"]:
        selection = eligibility_state["control_decision_choices"].get(name)
        if not selection or int(selection.get("move", 0)) != move:
            continue
        try:
            number = int(selection.get("number"))
        except (TypeError, ValueError):
            result.decision_failures[name] = DecisionFailure(DecisionFailureReason.UNAVAILABLE, None)
            continue
        entry = next((item for item in eligibility_state["control_decisions"].get(name, [])
                      if int(item.get("number", -1)) == number), None)
        if not entry:
            result.decision_failures[name] = DecisionFailure(DecisionFailureReason.UNAVAILABLE, number)
            continue
        if not entry.get("enabled", True):
            result.decision_failures[name] = DecisionFailure(DecisionFailureReason.DISABLED, number, entry.get("name"))
            continue
        definition_id = entry.get("id") or legacy_definition_id(name, number)
        maximum = int(entry.get("max_uses", 1))
        if maximum > 0 and decision_use_count(eligibility_state, name, number, definition_id=definition_id) >= maximum:
            result.decision_failures[name] = DecisionFailure(DecisionFailureReason.EXHAUSTED, number, entry.get("name"))
            continue
        ordinary, _, _ = partition_approval_conditions(entry, eligibility_state, EvaluationContext(name, move))
        local_failed, foreign_failed = condition_failures({"conditions": ordinary}, eligibility_state, name)
        if local_failed or foreign_failed:
            hidden = foreign_failed or any(
                condition_has_foreign_dependency(condition, eligibility_state, EvaluationContext(name, move))
                for condition in conditions(ordinary))
            result.decision_failures[name] = DecisionFailure(
                DecisionFailureReason.HIDDEN_REQUIREMENTS if hidden else DecisionFailureReason.LOCAL_REQUIREMENTS,
                number, entry.get("name"))
            if foreign_failed:
                result.failed_decisions[name] = {"number": entry.get("number"), "name": entry.get("name")}
            continue
        eligible.append((name, entry, definition_id))

    for name, entry, definition_id in eligible:
        # Settlement still uses evolving balances: nonfinancial contention keeps
        # its existing atomic non-consumption behavior, without sibling rewards.
        payment_failure = projection_failure(state, name, entry,
                                            policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT)
        if payment_failure:
            result.decision_failures[name] = DecisionFailure(
                DecisionFailureReason.CONFIGURATION if payment_failure == ProjectionFailure.INVALID_ASSIGNMENT
                else DecisionFailureReason.NONFINANCIAL_PAYMENT, entry.get("number"), entry.get("name"))
            result.failed_decisions[name] = {"number": entry.get("number"), "name": entry.get("name")}
            continue
        if any(key in entry for key in ("player_branch", "approval_stages", "target_slots")):
            try:
                normalize_runtime_definition(entry, countries=countries)
                issue = validate_branch(state, name, entry, move) if validate_branch else None
            except (TypeError, ValueError) as exc:
                issue = str(exc)
            if issue:
                result.decision_failures[name] = DecisionFailure(
                    DecisionFailureReason.CONFIGURATION, entry.get("number"), entry.get("name"))
                result.failed_decisions[name] = {
                    "number": entry.get("number"), "name": entry.get("name"),
                    "reason": "invalid_branch", "detail": issue,
                    "approval_definition": "approval_stages" in entry,
                }
                continue
        scheduling_issue = decision_use_scheduling_issue(state, name, definition_id)
        if scheduling_issue:
            result.decision_failures[name] = DecisionFailure(
                DecisionFailureReason.SCHEDULING, entry.get("number"), entry.get("name"))
            result.failed_decisions[name] = {
                "number": entry.get("number"), "name": entry.get("name"),
                "reason": "trigger_scheduling_unavailable", "detail": scheduling_issue,
            }
            continue
        use = append_use(state, name, entry, move)
        result.applied_decision_uses[name] = deepcopy(use)
        apply_changes(state, name, entry, source_kind="decision_used",
                      source_id=use["id"], cause_id=use["id"],
                      policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT)
        result.created_trigger_ids.extend(
            occurrence["id"] for occurrence in schedule_decision_use(state, use)
        )
        if any(key in entry for key in ("player_branch", "approval_stages", "target_slots")):
            result.branch_uses.append({"country": name, "use": use,
                                       "definition": deepcopy(entry)})
        result.applied_decisions[name] = {
            key: entry.get(key, {} if key.endswith("changes") else None)
            for key in ("id", "number", "name", "resource_changes", "global_changes", "country_resource_changes", "effects",
                        "player_branch", "approval_stages", "target_slots", "resolution_effects",
                        "description", "manual_action")
        }
        if any(key in entry for key in ("player_branch", "approval_stages", "target_slots")):
            result.applied_decisions[name]["branch_pending"] = True
            if "player_branch" in entry or "target_slots" in entry:
                result.applied_decisions[name]["choice_pending"] = True
            if "approval_stages" in entry:
                result.applied_decisions[name]["approval_pending"] = True

    # Finish every Decision before producing: effects can change foreign
    # infrastructure or modifier eligibility. Freeze modifiers before any income.
    production_modifiers = resolve_all_effective_modifiers(state, for_production=True)
    for name, info in countries.items():
        money, divisions, ships = calculate_production(
            _country(info, production_modifiers.get(name, {}))
        )
        for resource, delta in (("money", money), ("divisions", divisions), ("ships", ships)):
            before = int(info.get("resources", {}).get(resource, 0))
            apply_resource_change(info, resource, delta)
            resource_change(state, source_kind="production", source_id=f"{move}:{name}:{resource}",
                            cause_id=f"move:{move}", country=name, resource=resource,
                            before=before, requested_delta=delta,
                            after=int(info.get("resources", {}).get(resource, 0)))

    scheduled_result = apply_scheduled_effects(
        state, move, state.get("scheduled_campaign_effects", [])
    )
    result.applied_scheduled_effects = scheduled_result.applied
    result.skipped_scheduled_effects = scheduled_result.skipped
    cap_modifiers = resolve_all_effective_modifiers(state)
    cap_haircuts: dict[tuple[str, str], int] = {}
    for name, info in countries.items():
        before_cap = {resource: resource_value(info, resource)
                      for resource in set(BASE_RESOURCES) | info.get("extra_resources", {}).keys()}
        enforce_caps(info, caps, cap_modifiers.get(name, {}))
        for resource, before in before_cap.items():
            adjustment = before - resource_value(info, resource)
            cap_haircuts[name, resource] = (adjustment if info.get("resource_caps")
                                           else max(0, adjustment))
    reconcile_caps(state, since_sequence=first_event, haircuts=cap_haircuts)
    for name, selection in list(choices.items()):
        if int(selection.get("move", 0)) == move:
            choices.pop(name, None)
    state["global_variables"]["move_number"] = move + 1
    append_fact(state, "move_opened", source_kind="move", source_id=str(move + 1),
                cause_id=f"move:{move + 1}")
    # Opening-move rules run after the previous move's Decisions/effects, before due Triggers.
    apply_long_war_penalty(state, move + 1)
    return result
