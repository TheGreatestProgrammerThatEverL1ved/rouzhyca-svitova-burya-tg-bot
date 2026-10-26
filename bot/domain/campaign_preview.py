"""Read-only assessments of one campaign definition against a current snapshot."""
from __future__ import annotations

from dataclasses import dataclass, replace
from itertools import islice
from typing import Any, Mapping

from .campaign_effects import ScheduledCampaignEffect, scheduled_effect_targets
from .campaign_modifiers import CampaignModifier, modifier_targets_country
from .effects import project_direct_effects
from .state_changes import conditions_pass, global_conditions_pass, match_country, projection_has_negative
from .structured_conditions import EvaluationContext


@dataclass(frozen=True)
class TargetAssessment:
    country: str | None
    matches: bool
    status: str
    outcomes: tuple[dict[str, Any], ...] = ()


def schedule_samples(effect: ScheduledCampaignEffect, limit: int = 6) -> tuple[list[int], bool]:
    # Disabled definitions still have a configured schedule. The real evaluator
    # filters candidate moves, including both inclusive boundaries.
    configured = replace(effect, enabled=True)
    candidates = (range(effect.start_move, effect.end_move + 1, effect.every_moves)
                  if effect.end_move is not None else
                  (effect.start_move + index * effect.every_moves for index in range(limit + 1)))
    samples = list(islice((move for move in candidates if configured.is_due(move)), limit + 1))
    return samples[:limit], len(samples) > limit


def assess_scheduled_effect(
    state: Mapping[str, Any], effect: ScheduledCampaignEffect,
) -> list[TargetAssessment]:
    move = int(state.get("global_variables", {}).get("move_number", 1))
    definition = effect.to_dict()
    if effect.scope == "global":
        targets, missing = [None], []
    else:
        targets, missing = scheduled_effect_targets(state, effect)
    result = [TargetAssessment(name, False, "missing") for name in missing]
    projected_state = state
    invalid_bundle = False
    for country in targets:
        context = EvaluationContext(country, move)
        matches = False
        try:
            matches = (global_conditions_pass(definition, state, context=context) if country is None
                       else conditions_pass(definition, state, country, context=context))
            if not matches:
                result.append(TargetAssessment(country, False, "conditions"))
                continue
            if not effect.enabled:
                status = "disabled"
            elif not effect.is_due(move):
                status = "not_due"
            elif missing and effect.effects:
                # Execution rejects a typed definition before applying any target.
                status = "invalid"
            elif country is not None and projection_has_negative(state, country, definition):
                status = "unaffordable"
            else:
                status = "eligible"
            outcomes = ()
            if status == "eligible":
                # Conditions/affordability use the pre-effect snapshot, just as
                # execution does; direct operations still accumulate in target order.
                projection = project_direct_effects(projected_state, definition, context)
                projected_state = projection.state
                outcomes = tuple(projection.outcomes)
            result.append(TargetAssessment(country, True, status, outcomes))
        except (ValueError, TypeError):
            # Do not print evaluator diagnostics: these may contain foreign values.
            invalid_bundle = True
            result.append(TargetAssessment(country, matches, "invalid"))
    if invalid_bundle:
        # A malformed bundle aborts the execution transaction, so earlier targets
        # cannot be promised a result merely because their local calculation passed.
        result = [replace(item, status="invalid", outcomes=()) if item.status == "eligible" else item
                  for item in result]
    return result


def assess_campaign_modifier(
    state: Mapping[str, Any], modifier: CampaignModifier,
) -> list[TargetAssessment]:
    # Use the same target predicate as modifier composition; missing configured
    # countries remain visible but cannot receive a factor.
    missing = [name for name in modifier.target_countries if match_country(state, name) is None]
    result = [TargetAssessment(name, False, "missing") for name in missing]
    for country in state.get("countries", {}):
        if not modifier_targets_country(modifier, state, country):
            continue
        try:
            matches = conditions_pass(modifier.to_dict(), state, country)
        except (ValueError, TypeError):
            result.append(TargetAssessment(country, False, "invalid"))
            continue
        status = "conditions" if not matches else "eligible" if modifier.enabled else "disabled"
        result.append(TargetAssessment(country, matches, status))
    return result
