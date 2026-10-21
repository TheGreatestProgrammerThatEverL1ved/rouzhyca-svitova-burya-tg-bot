from __future__ import annotations

import math
import operator
import re
from enum import Enum
from functools import lru_cache
from typing import Any, Mapping, Optional

from .resources import (
    MILITARY_RESOURCES, mandatory_loss_resource, cap_exempt_balance,
    resource_value, total_military_strength,
)
from .structured_conditions import (ConditionError, EvaluationContext, evaluate_tree,
                                    has_foreign_dependency)
from .wars import NON_PLAYER_COUNTRY
from .wt_rules import global_values
from .effect_policy import EffectExecutionPolicy

_OPERATORS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}
_EXPRESSION = re.compile(r"^(.+?)\s*(>=|<=|==|!=|>|<)\s*(.+)$")
_WAR = re.compile(r"^at\s+war(?:\s+with\s+(.+))?$", re.IGNORECASE)


@lru_cache(maxsize=512)
def condition_key(token: str) -> str:
    # Cache only the pure spelling transformation, never a state lookup/value.
    cleaned = re.sub(r"[^a-z0-9_\s-]", "", token.lower()).replace("-", " ")
    return re.sub(r"\s+", "_", cleaned).strip("_")


def conditions(value: Any) -> list[str | dict[str, Any]]:
    entries = (
        [value]
        if isinstance(value, (str, Mapping))
        else value
        if isinstance(value, list)
        else []
    )
    return [entry if isinstance(entry, Mapping) else str(entry).strip()
            for entry in entries if entry is not None and (isinstance(entry, Mapping) or str(entry).strip())]


def parse_condition_comparison(condition: str) -> Optional[tuple[str, str, str]]:
    expression = _EXPRESSION.match(condition.strip())
    return expression.groups() if expression else None


def match_country(state: Mapping[str, Any], name: str) -> Optional[str]:
    countries = state.get("countries", {})
    for candidate in countries:
        if str(candidate).casefold() == str(name).casefold():
            return candidate
    return None


def country_at_war(
    state: Mapping[str, Any], country: str, opponent: Optional[str] = None
) -> bool:
    country = match_country(state, country) or ""
    if not country:
        return False
    if opponent is not None:
        opponent = (NON_PLAYER_COUNTRY if str(opponent).casefold() == NON_PLAYER_COUNTRY.casefold()
                    else match_country(state, opponent))
        if opponent is None:
            return False
    for war in state.get("wars", {}).values():
        if war.get("ended_at") is not None:
            continue
        participants = [str(item) for item in war.get("countries", [])]
        if country in participants and (opponent is None or opponent in participants):
            return True
    return False


def _named_value(values: Mapping[str, Any], name: str) -> Optional[float]:
    normalized = condition_key(name)
    for key, value in values.items():
        if condition_key(str(key)) == normalized:
            try:
                return float(value)
            except (TypeError, ValueError):
                return None
    return None


def operand(token: str, state: Mapping[str, Any], country: str) -> Optional[float]:
    raw = token.strip()
    try:
        return float(raw)
    except ValueError:
        pass
    global_match = re.match(r"^global[\s.-]+(.+)$", raw, re.IGNORECASE)
    if global_match:
        return _named_value(global_values(state), global_match.group(1))
    target = country
    resource = raw
    if "." in raw:
        target, resource = raw.split(".", 1)
        target = match_country(state, target.strip()) or ""
    info = state.get("countries", {}).get(target, {})
    for values in (info.get("resources", {}), info.get("extra_resources", {})):
        found = _named_value(values, resource)
        if found is not None:
            name = condition_key(resource)
            if name in MILITARY_RESOURCES and math.isfinite(found):
                try:
                    return found + cap_exempt_balance(info, name)
                except (TypeError, ValueError):
                    return None
            return found
    return None


def condition_passes(condition: str, state: Mapping[str, Any], country: str) -> bool:
    war = _WAR.match(condition.strip())
    if war:
        opponent = war.group(1).strip() if war.group(1) else None
        return country_at_war(state, country, opponent)
    comparison = parse_condition_comparison(condition)
    if not comparison:
        return False
    left, operation, right = comparison
    left_value = operand(left, state, country)
    right_value = operand(right, state, country)
    return (
        left_value is not None
        and right_value is not None
        and _OPERATORS[operation](left_value, right_value)
    )


def _global_operand(token: str, state: Mapping[str, Any]) -> Optional[float]:
    raw = token.strip()
    try:
        return float(raw)
    except ValueError:
        pass
    global_match = re.match(r"^global[\s.-]+(.+)$", raw, re.IGNORECASE)
    if not global_match:
        return None
    return _named_value(global_values(state), global_match.group(1))


def condition_is_supported(condition: str, *, global_only: bool = False) -> bool:
    raw = condition.strip()
    if not raw:
        return False
    if not global_only and _WAR.match(raw):
        return True
    comparison = parse_condition_comparison(raw)
    if not comparison:
        return False
    operands = (comparison[0], comparison[2])
    if global_only:
        for token in operands:
            raw_operand = token.strip()
            try:
                float(raw_operand)
                continue
            except ValueError:
                pass
            global_match = re.match(
                r"^global[\s.-]+(.+)$", raw_operand, re.IGNORECASE
            )
            if not global_match or not condition_key(global_match.group(1)):
                return False
        return True
    for token in operands:
        raw_operand = token.strip()
        if not raw_operand:
            return False
        try:
            float(raw_operand)
            continue
        except ValueError:
            pass
        global_match = re.match(r"^global[\s.-]+(.+)$", raw_operand, re.IGNORECASE)
        if global_match:
            if not condition_key(global_match.group(1)):
                return False
            continue
        if "." in raw_operand:
            target, resource = raw_operand.split(".", 1)
            if not target.strip() or not resource.strip():
                return False
            continue
        if not condition_key(raw_operand):
            return False
    return True


def global_condition_passes(condition: str, state: Mapping[str, Any]) -> bool:
    if not condition_is_supported(condition, global_only=True):
        return False
    comparison = parse_condition_comparison(condition)
    if not comparison:
        return False
    left, operation, right = comparison
    left_value = _global_operand(left, state)
    right_value = _global_operand(right, state)
    return (
        left_value is not None
        and right_value is not None
        and _OPERATORS[operation](left_value, right_value)
    )


def global_conditions_pass(
    definition: Mapping[str, Any], state: Mapping[str, Any],
    *, context: EvaluationContext | None = None,
) -> bool:
    context = context or EvaluationContext(None, int(state.get("global_variables", {}).get("move_number", 1)))
    results = [
        evaluate_tree(entry, state, context, global_only=True) if isinstance(entry, Mapping)
        else global_condition_passes(entry, state)
        for entry in conditions(definition.get("conditions"))
    ]
    return all(results)


def condition_failures(
    definition: Mapping[str, Any], state: Mapping[str, Any], country: str,
    *, selection: bool = False, context: EvaluationContext | None = None,
) -> tuple[bool, bool]:
    local_failed = foreign_failed = False
    context = context or EvaluationContext(country, int(state.get("global_variables", {}).get("move_number", 1)))
    for entry in conditions(definition.get("conditions")):
        if isinstance(entry, Mapping):
            result = evaluate_tree(entry, state, context, selection=selection)
            local_failed |= result is False
            foreign_failed |= result is None or (
                not selection and result is False
                and evaluate_tree(entry, state, context, selection=True) is None
            )
            continue
        comparison = parse_condition_comparison(entry)
        foreign = False
        if comparison:
            for token in (comparison[0], comparison[2]):
                if (
                    "." in token
                    and token.split(".", 1)[0].strip().casefold() != "global"
                ):
                    target = match_country(state, token.split(".", 1)[0].strip())
                    foreign = foreign or bool(target and target.casefold() != country.casefold())
        # Selection treats a foreign comparison as unknown, regardless of its
        # current truth value, just like a structured foreign leaf.
        if selection and foreign:
            foreign_failed = True
            continue
        if condition_passes(entry, state, country):
            continue
        foreign_failed = foreign_failed or foreign
        local_failed = local_failed or not foreign
    return local_failed, foreign_failed


def conditions_pass(
    definition: Mapping[str, Any], state: Mapping[str, Any], country: str,
    *, context: EvaluationContext | None = None,
) -> bool:
    return not any(condition_failures(definition, state, country, context=context))


def strict_conditions_pass(
    definition: Mapping[str, Any], state: Mapping[str, Any], context: EvaluationContext,
) -> bool:
    """Evaluate due Trigger conditions, rejecting unresolved legacy references."""
    country = context.acting_country
    results = []
    for entry in conditions(definition.get("conditions")):
        if isinstance(entry, Mapping):
            results.append(evaluate_tree(entry, state, context))
            continue
        if not condition_is_supported(entry):
            raise ConditionError(f"unsupported condition: {entry}")
        war = _WAR.match(entry)
        if war:
            if match_country(state, country) is None:
                raise ConditionError(f"unknown country: {country}")
            opponent = war.group(1).strip() if war.group(1) else None
            if opponent is not None and match_country(state, opponent) is None:
                raise ConditionError(f"unknown country: {opponent}")
        else:
            left, _, right = parse_condition_comparison(entry)
            for token in (left, right):
                value = operand(token, state, country)
                if value is None or not math.isfinite(value):
                    raise ConditionError(f"unknown or invalid condition operand: {token.strip()}")
        results.append(condition_passes(entry, state, country))
    return all(results)


def condition_has_foreign_dependency(entry: str | Mapping[str, Any], state: Mapping[str, Any],
                                     context: EvaluationContext) -> bool:
    """Inspect identities only, including foreign predicates that currently pass."""
    if isinstance(entry, Mapping):
        return has_foreign_dependency(entry, state, context)
    war = _WAR.match(entry)
    comparison = parse_condition_comparison(entry)
    targets = []
    if war and war.group(1):
        target = war.group(1).strip()
        if target.casefold() != NON_PLAYER_COUNTRY.casefold():
            targets.append(target)
    elif comparison:
        for token in (comparison[0], comparison[2]):
            try:
                float(token.strip())
                continue
            except ValueError:
                pass
            if "." in token and not re.match(r"^global[\s.-]+", token.strip(), re.IGNORECASE):
                targets.append(token.split(".", 1)[0].strip())
    return any((match_country(state, target) or target).casefold()
               != str(context.acting_country).casefold() for target in targets)


def foreign_conditions_pass(definition: Mapping[str, Any], state: Mapping[str, Any],
                            context: EvaluationContext) -> bool:
    """Recheck explicit foreign prerequisites, keeping mixed trees intact.

    Separate local-only conditions were accepted at consumption/dispatch. They
    are not new gates on a deferred response. Trigger callers supply the accepted
    occurrence, rather than its scheduling source or associated Decision.
    """
    applicable = [entry for entry in conditions(definition.get("conditions"))
                  if condition_has_foreign_dependency(entry, state, context)]
    return strict_conditions_pass({"conditions": applicable}, state, context)


def country_changes(raw: Any) -> dict[str, dict[str, int]]:
    if not isinstance(raw, Mapping):
        return {}
    result = {}
    for country, values in raw.items():
        if not isinstance(values, Mapping):
            continue
        parsed = {}
        for resource, delta in values.items():
            try:
                parsed[str(resource)] = int(delta)
            except (TypeError, ValueError):
                continue
        if parsed:
            result[str(country)] = parsed
    return result


class ProjectionFailure(str, Enum):
    PAYMENT = "payment"
    INVALID_ASSIGNMENT = "invalid_assignment"


def projection_failure(
    state: Mapping[str, Any], country: str, definition: Mapping[str, Any],
    *, selection: bool = False,
    policy: EffectExecutionPolicy = EffectExecutionPolicy.STRICT,
) -> ProjectionFailure | None:
    """Check full execution affordability, or only visible local payments at selection.

    Foreign resource operations cannot affect local balances. Omit them from the
    selection projection so a hidden payment cannot mask a later local failure
    or disclose a foreign balance. The shared engine still owns operation order,
    assignments, clamps and global consequences; execution uses the full bundle.
    """
    if definition.get("effects"):
        from copy import deepcopy
        from .effects import (apply_effects, EffectError, normalize_effects,
                              InvalidResourceAssignmentError, ResourceShortfallError)
        from .structured_conditions import resolve_country
        try:
            move = int(state.get("global_variables", {}).get("move_number", 1))
            context = EvaluationContext(country, move)
            if selection:
                effects = []
                for effect in normalize_effects(definition["effects"]):
                    if effect["type"] in {"add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt"}:
                        try:
                            _, foreign = resolve_country(effect["target"], state, context)
                        except ConditionError as exc:
                            raise EffectError(str(exc)) from exc
                        if foreign:
                            continue
                    effects.append(effect)
                definition = dict(definition, effects=effects, country_resource_changes={
                    target: values for target, values in country_changes(
                        definition.get("country_resource_changes")
                    ).items() if match_country(state, target) == country
                })
            apply_effects(deepcopy({key: value for key, value in state.items()
                                    if key != "event_facts"}),
                          definition, context, policy=policy)
        except InvalidResourceAssignmentError:
            return ProjectionFailure.INVALID_ASSIGNMENT
        except ResourceShortfallError:
            return ProjectionFailure.PAYMENT
        return None
    changes = {country: dict(definition.get("resource_changes", {}))}
    for target, values in country_changes(
        definition.get("country_resource_changes")
    ).items():
        combined = changes.setdefault(target, {})
        for resource, delta in values.items():
            combined[resource] = int(combined.get(resource, 0)) + delta
    for target, values in changes.items():
        if selection and match_country(state, target) != country:
            continue
        info = state.get("countries", {}).get(target, {})
        if any(
            (total_military_strength(info, resource) if resource in MILITARY_RESOURCES
            else resource_value(info, resource)) + int(delta) < 0
            for resource, delta in values.items()
            if not mandatory_loss_resource(resource, target, country, info.get("extra_resources", {}))
            and not policy.permits_debt(resource)
        ):
            return ProjectionFailure.PAYMENT
    return None


def projection_has_negative(
    state: Mapping[str, Any], country: str, definition: Mapping[str, Any],
    *, selection: bool = False,
    policy: EffectExecutionPolicy = EffectExecutionPolicy.STRICT,
) -> bool:
    """Compatibility predicate for existing eligibility and execution callers."""
    return projection_failure(state, country, definition, selection=selection, policy=policy) is not None


def apply_changes(
    state: dict[str, Any], country: str, definition: Mapping[str, Any], *,
    source_kind: str | None = None, source_id: str | None = None,
    cause_id: str | None = None,
    policy: EffectExecutionPolicy = EffectExecutionPolicy.STRICT,
) -> list[dict[str, Any]]:
    from .effects import apply_effects
    move = int(state.get("global_variables", {}).get("move_number", 1))
    return apply_effects(state, definition, EvaluationContext(country, move),
                         source_kind=source_kind, source_id=source_id, cause_id=cause_id,
                         policy=policy)


def apply_global_changes(
    state: dict[str, Any], changes: Mapping[str, Any]
) -> None:
    from .effects import apply_effects
    move = int(state.get("global_variables", {}).get("move_number", 1))
    apply_effects(state, {"global_changes": changes}, EvaluationContext(None, move))
