"""Bounded fixed approval stages on Control Decisions."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .decision_branches import normalize_player_branch_effects
from .structured_conditions import EvaluationContext


def normalize_approval_stages(raw: Any, *, countries: Mapping[str, Any] | None = None,
                              allow_country_bindings: bool = False) -> list[dict[str, Any]]:
    if not isinstance(raw, list) or not 1 <= len(raw) <= 8:
        raise ValueError("approval_stages requires 1–8 stages")
    result = []
    ids = set()
    total_effects = 0
    for stage in raw:
        if not isinstance(stage, Mapping):
            raise ValueError("approval stage must be an object")
        kind = stage.get("kind")
        required = {"id", "kind", "accept_effects", "decline_effects"}
        if kind == "country_approval":
            required.add("country")
        if set(stage) != required or kind not in {"country_approval", "admin_approval"}:
            raise ValueError("invalid approval stage fields")
        stage_id = stage["id"]
        if (not isinstance(stage_id, str) or not 1 <= len(stage_id) <= 8
                or not stage_id.isascii() or not stage_id.isalnum() or stage_id in ids
                or stage_id == "choice"):
            raise ValueError("invalid or duplicate approval stage id")
        ids.add(stage_id)
        normalized = {"id": stage_id, "kind": kind}
        if kind == "country_approval":
            country = stage["country"]
            if not isinstance(country, str) or not country.strip():
                raise ValueError("approval country must be explicit")
            if countries is not None and country not in countries:
                raise ValueError(f"missing approval country: {country}")
            normalized["country"] = country
        normalized["accept_effects"] = normalize_player_branch_effects(
            stage["accept_effects"], allow_country_bindings=allow_country_bindings)
        normalized["decline_effects"] = normalize_player_branch_effects(
            stage["decline_effects"], allow_country_bindings=allow_country_bindings)
        total_effects += len(normalized["accept_effects"]) + len(normalized["decline_effects"])
        if total_effects > 20:
            raise ValueError("approval stages support at most 20 effects total")
        result.append(normalized)
    return deepcopy(result)


def _effect_resource(effect: Mapping[str, Any], state: Mapping[str, Any],
                     context: EvaluationContext) -> tuple[str, str] | None:
    from .structured_conditions import resolve_country, resolve_resource

    if effect.get("type") not in {"add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt"}:
        return None
    return (resolve_country(effect["target"], state, context)[0],
            resolve_resource(effect["resource"], context))


def _balance_requirement(condition: str | Mapping[str, Any], state: Mapping[str, Any],
                         context: EvaluationContext) -> tuple[tuple[str, str], int | float] | None:
    """Recognize a positive inclusive literal balance, using identities only."""
    from .state_changes import condition_key, match_country, parse_condition_comparison
    from .structured_conditions import resolve_country, resolve_resource

    if isinstance(condition, Mapping):
        comparison = condition.get("compare", {})
        left, right, op = (comparison.get(key) for key in ("left", "right", "op"))
        if op == "<=":
            left, right, op = right, left, ">="
        if op != ">=" or not isinstance(left, Mapping) or not isinstance(right, Mapping):
            return None
        if set(left) != {"resource"} or set(right) != {"number"}:
            return None
        spec = left["resource"]
        country, foreign = resolve_country(spec["country"], state, context)
        resource = resolve_resource(spec["name"], context)
        amount = right["number"]
    else:
        comparison = parse_condition_comparison(condition)
        if not comparison:
            return None
        left, op, right = comparison
        if op == "<=":
            left, right, op = right, left, ">="
        if op != ">=" or "." not in left:
            return None
        target, name = left.strip().split(".", 1)
        country = match_country(state, target.strip())
        if country is None:
            return None
        foreign = country.casefold() != str(context.acting_country).casefold()
        info = state["countries"][country]
        resource = next((key for values in (info.get("resources", {}), info.get("extra_resources", {}))
                         for key in values if condition_key(key) == condition_key(name)), None)
        try:
            amount = float(right.strip())
        except ValueError:
            return None
    if not foreign or resource is None or type(amount) not in (int, float) or not amount > 0:
        return None
    return (country, resource), amount


def partition_approval_conditions(definition: Mapping[str, Any], state: Mapping[str, Any],
                                   context: EvaluationContext) -> tuple[list, dict[str, list], list]:
    """Defer only conjunction leaves matching an approver's accept-only contribution.

    Matching the complete deduction amount, scope and pool distinguishes a
    contribution from an unrelated foreign predicate. Mixed OR/NOT expressions
    stay intact at their original boundary; their temporal meaning is ambiguous.
    Unresolved bindings cannot establish a match until an accepted proposal has
    supplied actual identities. No private balances are read for matching.
    """
    from .state_changes import conditions, country_changes, match_country
    from .structured_conditions import ConditionError, has_foreign_dependency, validate_tree

    entries = conditions(definition.get("conditions"))
    approvals = definition.get("approval_stages", [])
    if not entries or not approvals:
        return entries, {}, []
    deferred = {}
    candidates = {}
    immediate = set()
    try:
        for effect in definition.get("effects", []):
            pair = _effect_resource(effect, state, context)
            if pair:
                immediate.add(pair)
        for target, changes in country_changes(definition.get("country_resource_changes")).items():
            immediate.update((match_country(state, target), resource) for resource in changes)
        for stage in approvals:
            if stage["kind"] != "country_approval":
                continue
            approver = match_country(state, stage["country"])
            amounts = {}
            for effect in stage["accept_effects"]:
                if (effect["type"] != "add_resource" or effect["value"] >= 0
                        or effect.get("clamp_at_zero") is True):
                    continue
                pair = _effect_resource(effect, state, context)
                if pair and pair[0] == approver:
                    amounts[pair] = amounts.get(pair, 0) - effect["value"]
            # Assignments and rejection deductions cannot demonstrate an
            # accept-only contribution. Do not reinterpret their eligibility.
            blocked = immediate.copy()
            for effects, decline in ((stage["accept_effects"], False), (stage["decline_effects"], True)):
                for effect in effects:
                    if effect["type"] in {"set_resource", "set_cap_exempt"} or (
                            decline and effect.get("value", 0) < 0):
                        pair = _effect_resource(effect, state, context)
                        if pair:
                            blocked.add(pair)
            for pair, amount in amounts.items():
                if pair not in blocked:
                    candidates.setdefault((pair, amount), []).append(stage["id"])
    except (ConditionError, KeyError, TypeError, ValueError):
        # Invalid/unbound definitions retain the original validation path.
        return entries, {}, []

    if not candidates:
        return entries, {}, []
    for entry in entries:
        if isinstance(entry, Mapping):
            validate_tree(entry)

    totals = {}
    owners = {}
    for (pair, amount), stage_ids in list(candidates.items()):
        totals[pair] = totals.get(pair, 0) + amount * len(stage_ids)
        owners.setdefault(pair, []).extend(stage_ids)
    for pair, amount in totals.items():
        candidates[pair, amount] = list(dict.fromkeys(owners[pair]))

    def split(node):
        if isinstance(node, Mapping) and "all" in node:
            remaining = [part for child in node["all"] if (part := split(child)) is not None]
            return {"all": remaining} if remaining else None
        try:
            requirement = _balance_requirement(node, state, context)
        except (ConditionError, KeyError, TypeError, ValueError):
            requirement = None
        matches = candidates.get(requirement, []) if requirement else []
        if not matches:
            return node
        for stage_id in matches:
            deferred.setdefault(stage_id, []).append(node)
        return None

    ordinary = []
    retained = []
    for node in entries:
        part = split(node)
        if part is not None:
            ordinary.append(part)
            # R2 rechecked the whole mixed expression, including its local
            # leaves. Removing a foreign payment must not drop that obligation.
            if (part != node and isinstance(node, Mapping)
                    and has_foreign_dependency(node, state, context)
                    and not has_foreign_dependency(part, state, context)):
                retained.append(part)
    return ordinary, deferred, retained


def strict_approval_effects(effects: list[dict[str, Any]], prerequisites: list,
                            state: Mapping[str, Any], context: EvaluationContext
                            ) -> tuple[list[dict[str, Any]], set[tuple[str, str]]]:
    """Use existing strict execution for matched contributions, without editing snapshots."""
    pairs = {_balance_requirement(condition, state, context)[0] for condition in prerequisites}
    result = deepcopy(effects)
    for effect in result:
        if (effect["type"] == "add_resource" and effect["value"] < 0
                and effect.get("clamp_at_zero") is not True
                and _effect_resource(effect, state, context) in pairs):
            effect["clamp_at_zero"] = False
    return result, pairs
