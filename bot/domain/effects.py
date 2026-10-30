"""Transactional resource effects shared by decisions and scheduled campaigns."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping

from .effect_policy import EffectExecutionPolicy
from .resources import (
    BASE_RESOURCES, MILITARY_RESOURCES,
    apply_resource_change, cap_exempt_balance,
    change_cap_exempt, resource_value, set_resource_total,
    total_military_strength, is_reserved_pool_name,
    mandatory_loss_resource,
)
from .structured_conditions import (
    ConditionError, EvaluationContext, _country_ref, _name, _resource_name,
    resolve_country, resolve_resource,
)
from .spirits import SpiritError, spirit_from_state
from .country_flags import set_country_flag, trade_access
from .wt_rules import apply_wt_transition
from .event_facts import append_fact, resource_change


class EffectError(ValueError):
    pass


class ResourceShortfallError(EffectError):
    """A strict resource operation cannot be paid in full."""


class InvalidResourceAssignmentError(EffectError):
    """An absolute resource assignment requests an invalid negative value."""


def normalize_effects(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise EffectError("effects must be a list")
    result: list[dict[str, Any]] = []
    assignments: set[tuple[str, str, str]] = set()
    for entry in raw:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("type"), str):
            raise EffectError("invalid effect operation")
        kind = entry["type"]
        expected = ({"type", "target", "resource", "value"} if kind in {
                        "set_resource", "add_resource", "set_cap_exempt", "add_cap_exempt"}
                    else {"type", "name", "value"} if kind == "add_global"
                    else {"type", "spirit_id"} if kind in {"activate_spirit", "deactivate_spirit"}
                    else {"type", "target", "flag", "value"} if kind == "set_country_flag"
                    else set())
        if kind == "add_resource" and "clamp_at_zero" in entry:
            expected |= {"clamp_at_zero"}
        if not expected or set(entry) != expected:
            raise EffectError("invalid effect operation fields")
        if kind == "set_country_flag":
            if entry["flag"] != "can_trade" or type(entry["value"]) is not bool:
                raise EffectError("invalid country flag")
        elif "value" in expected and type(entry["value"]) is not int:
            raise EffectError("effect value must be an integer")
        if "clamp_at_zero" in entry and (
                type(entry["clamp_at_zero"]) is not bool or entry["value"] >= 0):
            raise EffectError("clamp_at_zero requires a negative resource addition and a boolean")
        if kind == "set_cap_exempt" and entry["value"] < 0:
            raise EffectError("cap-exempt value cannot be negative")
        try:
            if kind in {"activate_spirit", "deactivate_spirit"}:
                _name(entry["spirit_id"])
                if len(entry["spirit_id"]) > 64:
                    raise EffectError("invalid Spirit id")
            elif kind == "add_global":
                _name(entry["name"])
                if entry["name"] in {"move_number", "world_war"}:
                    raise EffectError(f"{entry['name']} cannot be changed by an effect")
            elif kind == "set_country_flag":
                _country_ref(entry["target"])
            else:
                _country_ref(entry["target"])
                _resource_name(entry["resource"])
                if isinstance(entry["resource"], str) and is_reserved_pool_name(entry["resource"]):
                    raise EffectError("cap-exempt pools require a typed effect")
                if (kind in {"set_cap_exempt", "add_cap_exempt"}
                        and (not isinstance(entry["resource"], str)
                             or entry["resource"] not in MILITARY_RESOURCES)):
                    raise EffectError("cap-exempt effects require divisions or ships")
        except ConditionError as exc:
            raise EffectError(str(exc)) from exc
        if kind in {"set_resource", "set_cap_exempt"}:
            key = repr(entry["target"]), repr(entry["resource"]), kind
            if key in assignments:
                raise EffectError("duplicate resource assignment")
            assignments.add(key)
        result.append(deepcopy(dict(entry)))
    return result


def _legacy_operations(definition: Mapping[str, Any]) -> list[dict[str, Any]]:
    operations: list[dict[str, Any]] = []
    for resource, delta in definition.get("resource_changes", {}).items():
        operations.append({"type": "add_resource", "target": "acting", "resource": resource,
                           "value": int(delta), "legacy": True})
    from .state_changes import country_changes
    for country, changes in country_changes(definition.get("country_resource_changes")).items():
        for resource, delta in changes.items():
            operations.append({"type": "add_resource", "target": {"fixed": country},
                               "resource": resource, "value": delta, "legacy_foreign": True})
    for name, delta in definition.get("global_changes", {}).items():
        operations.append({"type": "add_global", "name": name, "value": int(delta), "legacy": True})
    return operations


def apply_effects(state: dict[str, Any], definition: Mapping[str, Any],
                  context: EvaluationContext, *, source_kind: str | None = None,
                  source_id: str | None = None, cause_id: str | None = None,
                  caps: Mapping[str, Any] | None = None,
                  policy: EffectExecutionPolicy = EffectExecutionPolicy.STRICT) -> list[dict[str, Any]]:
    """Validate and publish the complete bundle only on success."""
    return _apply_effects(state, definition, context, source_kind=source_kind,
                          source_id=source_id, cause_id=cause_id, caps=caps, policy=policy)


@dataclass(frozen=True)
class DirectEffectsProjection:
    state: dict[str, Any]
    outcomes: list[dict[str, Any]]


def project_direct_effects(state: Mapping[str, Any], definition: Mapping[str, Any],
                           context: EvaluationContext) -> DirectEffectsProjection:
    """Calculate direct outcomes on an isolated copy, without facts or WT cascades.

    This is a snapshot estimate before move-boundary caps, production and other
    definitions. Never call the scheduled/move/Trigger execution paths for a preview.
    """
    isolated = deepcopy({key: value for key, value in state.items() if key != "event_facts"})
    outcomes = _apply_effects(isolated, definition, context, direct_only=True)
    return DirectEffectsProjection(isolated, outcomes)


def _apply_effects(state: dict[str, Any], definition: Mapping[str, Any],
                   context: EvaluationContext, *, source_kind: str | None = None,
                   source_id: str | None = None, cause_id: str | None = None,
                   caps: Mapping[str, Any] | None = None,
                   policy: EffectExecutionPolicy = EffectExecutionPolicy.STRICT,
                   direct_only: bool = False) -> list[dict[str, Any]]:
    """Validate against current state and publish the complete bundle only on success.

    Legacy deltas precede typed operations. Typed operations then run in list order;
    an add after a set modifies that assignment, while a later set replaces earlier adds.
    """
    if source_kind is not None and (not source_id or not cause_id):
        raise EffectError("effect fact source and cause are required")
    typed = normalize_effects(definition.get("effects", []))
    source_globals = state.get("global_variables", {})
    for operation in typed:
        if operation["type"] != "add_global":
            continue
        name = operation["name"]
        if name not in source_globals:
            raise EffectError(f"unknown global value: {name}")
        if type(source_globals[name]) is not int:
            raise EffectError(f"invalid global value: {name}")
    existing_facts = state.get("event_facts")
    if existing_facts is not None and not isinstance(existing_facts, dict):
        raise EffectError("event_facts collection is malformed")
    # Only effect-owned mutable records need isolation. Definitions and historical
    # ledgers are read-only here; copying them for every country effect is costly.
    staged = dict(state)
    staged["countries"] = dict(state.get("countries", {}))
    for key in ("global_variables", "sequence", "spirits", "wt_threshold_receipts"):
        if key in state:
            staged[key] = deepcopy(state[key])
    owned_countries: set[str] = set()

    def stage_country(country: str) -> dict[str, Any]:
        if country not in owned_countries:
            staged["countries"][country] = deepcopy(staged["countries"][country])
            owned_countries.add(country)
        return staged["countries"][country]

    if existing_facts is not None:
        next_id = f"event:{staged.get('sequence', {}).get('event_fact_id', 0) + 1}"
        if next_id in existing_facts:
            raise EffectError("event fact sequence trails facts")
        staged["event_facts"] = {}
    outcomes: list[dict[str, Any]] = []
    resource_receipts: list[tuple[dict[str, Any], dict[str, Any]]] = []
    assignments: set[tuple[str, str, str]] = set()
    changed_countries: set[str] = set()
    changed_globals = False
    changed_spirits: set[str] = set()
    threshold_fired = False
    for operation_index, operation in enumerate([*_legacy_operations(definition), *typed]):
        kind = operation["type"]
        if kind in {"activate_spirit", "deactivate_spirit"}:
            spirit_id = operation["spirit_id"]
            try:
                spirit = spirit_from_state(staged, spirit_id)
            except SpiritError as exc:
                raise EffectError(str(exc)) from exc
            before = spirit["active"]
            after = kind == "activate_spirit"
            if before != after:
                staged["spirits"][spirit_id]["active"] = after
                staged["spirits"][spirit_id]["revision"] += 1
                changed_spirits.add(spirit_id)
                if source_kind is not None:
                    append_fact(staged, "spirit_changed", source_kind=source_kind,
                                source_id=f"{source_id}:{operation_index}", cause_id=cause_id,
                                country=spirit["country"], related_id=spirit_id,
                                payload={"spirit_id": spirit_id, "active": after})
            outcomes.append({"type": kind, "spirit_id": spirit_id,
                             "before": before, "after": after})
            continue
        value = operation["value"]
        if kind == "add_global":
            globals_map = staged.setdefault("global_variables", {})
            name = operation["name"]
            if name == "world_war":
                raise EffectError("world_war cannot be changed by an effect")
            if operation.get("legacy"):
                try:
                    before = int(globals_map.get(name, 0))
                except (TypeError, ValueError) as exc:
                    raise EffectError(f"invalid global value: {name}") from exc
            else:
                before = globals_map[name]
                if type(before) is not int:
                    raise EffectError(f"invalid global value: {name}")
            after = before + value
            globals_map[name] = after
            if not direct_only and name == "tension" and after > before:
                # A WT crossing can mutate every country, even foreign ones.
                for country in staged["countries"]:
                    stage_country(country)
                threshold_fired |= bool(apply_wt_transition(staged, before, after,
                                                             cause_id=cause_id))
            changed_globals = True
            outcomes.append({"type": kind, "name": name, "before": before, "after": after})
            continue
        if kind == "set_country_flag":
            try:
                country, _ = resolve_country(operation["target"], staged, context)
                record = stage_country(country)
                before = trade_access(record)
                set_country_flag(record, operation["flag"], value)
            except (ConditionError, ValueError) as exc:
                raise EffectError(str(exc)) from exc
            changed_countries.add(country)
            outcomes.append({"type": kind, "country": country, "flag": operation["flag"],
                             "before": before, "after": value})
            continue
        try:
            country, _ = resolve_country(operation["target"], staged, context)
        except ConditionError as exc:
            if operation.get("legacy_foreign") and str(exc).startswith("unknown country:"):
                continue
            raise EffectError(str(exc)) from exc
        resource = operation["resource"]
        if "legacy" not in operation and "legacy_foreign" not in operation:
            try:
                resource = resolve_resource(resource, context)
            except ConditionError as exc:
                raise EffectError(str(exc)) from exc
        record = stage_country(country)
        resources = record.get("resources", {})
        extras = record.get("extra_resources", {})
        exempt_effect = kind in {"set_cap_exempt", "add_cap_exempt"}
        if "legacy" not in operation and "legacy_foreign" not in operation:
            if resource not in BASE_RESOURCES and resource not in extras:
                raise EffectError(f"unknown resource: {country}.{resource}")
            if resource in record.get("disabled_resources", []):
                raise EffectError(f"disabled resource: {country}.{resource}")
            for values in (resources, extras):
                if resource in values and (type(values[resource]) is not int):
                    raise EffectError(f"invalid resource value: {country}.{resource}")
            if exempt_effect:
                try:
                    cap_exempt_balance(record, resource)
                except (TypeError, ValueError) as exc:
                    raise EffectError(f"invalid cap-exempt value: {country}.{resource}") from exc
        storage_values = extras if resource in extras else resources
        if exempt_effect:
            before = cap_exempt_balance(record, resource)
        elif resource in MILITARY_RESOURCES:
            before = total_military_strength(record, resource)
        else:
            before = (resource_value(record, resource) if resource not in storage_values
                      else int(storage_values[resource]))
        after = value if kind in {"set_resource", "set_cap_exempt"} else before + value
        applied_value = value
        if (kind == "add_resource" and operation.get("clamp_at_zero") is False
                and after < 0 and not policy.permits_debt(resource)):
            raise ResourceShortfallError(f"negative resource: {country}.{resource}")
        # Foreign happiness/support consequences are imposed losses, not the
        # acting country's payment. Resolve this at execution so accepted pending
        # requests retain their original snapshots and work after ordinary reload.
        mandatory_loss = (kind == "add_resource" and value < 0
                          and mandatory_loss_resource(resource, country,
                                                      context.acting_country, extras))
        if operation.get("clamp_at_zero") or (
                mandatory_loss and operation.get("clamp_at_zero") is not False):
            after = max(0, after)
            applied_value = after - before
        if kind in {"set_resource", "set_cap_exempt"} and after < 0:
            raise InvalidResourceAssignmentError(f"negative resource: {country}.{resource}")
        if kind in {"set_resource", "set_cap_exempt"}:
            key = country, resource, kind
            if key in assignments:
                raise EffectError(f"duplicate assignment: {country}.{resource}")
            assignments.add(key)
            if exempt_effect:
                change_cap_exempt(record, resource, value, set_value=True)
            else:
                set_resource_total(record, resource, after)
        else:
            try:
                if exempt_effect:
                    change_cap_exempt(record, resource, value)
                else:
                    apply_resource_change(record, resource, applied_value)
            except ValueError as exc:
                raise ResourceShortfallError(f"negative resource: {country}.{resource}") from exc
        changed_countries.add(country)
        fact_sequence = staged.get("sequence", {}).get("event_fact_id", 0)
        if source_kind is not None:
            resource_change(staged, source_kind=source_kind,
                            source_id=f"{source_id}:{operation_index}", cause_id=cause_id,
                            country=country, resource=resource, before=before,
                            requested_delta=(after - before if kind in {"set_resource", "set_cap_exempt"}
                                             else value), after=after,
                            pool=("cap_exempt" if exempt_effect else "aggregate"
                                  if resource in MILITARY_RESOURCES else "regular"))
        receipt = {"type": kind, "country": country, "resource": resource,
                   "before": before, "after": after}
        outcomes.append(receipt)
        if source_kind is not None and staged["sequence"]["event_fact_id"] > fact_sequence:
            fact = staged["event_facts"][f"event:{staged['sequence']['event_fact_id']}"]
            resource_receipts.append((receipt, fact["payload"]))
    for country, resource in {(item["country"], item["resource"]) for item in outcomes if "resource" in item}:
        record = staged["countries"][country]
        balance = (total_military_strength(record, resource) if resource in MILITARY_RESOURCES
                   else resource_value(record, resource))
        if balance < 0 and not policy.permits_debt(resource):
            raise ResourceShortfallError(f"negative resource: {country}.{resource}")
    # Moves defer caps to their established boundary. Outside moves, opted-in
    # countries enforce their policy without changing legacy uncapped bundles.
    if caps is not None and any(staged["countries"][name].get("resource_caps")
                                for name in changed_countries):
        from .economy import enforce_caps
        from .campaign_modifiers import resolve_all_effective_modifiers
        from .event_facts import reconcile_caps
        effective = resolve_all_effective_modifiers(staged)
        haircuts = {}
        for name in staged["countries"] if threshold_fired else changed_countries:
            record = staged["countries"][name]
            if not record.get("resource_caps"):
                continue
            before_cap = {resource: resource_value(record, resource)
                          for resource in set(BASE_RESOURCES) | record.get("extra_resources", {}).keys()}
            enforce_caps(record, caps, effective.get(name, {}))
            for resource, before in before_cap.items():
                haircuts[name, resource] = before - resource_value(record, resource)
        reconcile_caps(staged, since_sequence=state.get("sequence", {}).get("event_fact_id", 0),
                       haircuts=haircuts)
        # Facts own the allocation of cap losses across operations. Terminal
        # outcome receipts must describe those applied deltas, not the requests.
        for receipt, payload in resource_receipts:
            receipt.update(before=payload["before"], after=payload["after"])
    for country in staged["countries"] if threshold_fired else changed_countries:
        state["countries"][country].clear()
        state["countries"][country].update(staged["countries"][country])
    if threshold_fired:
        state["wt_threshold_receipts"] = staged["wt_threshold_receipts"]
    if staged.get("event_facts"):
        state.setdefault("event_facts", {}).update(staged["event_facts"])
        state["sequence"] = staged["sequence"]
    if changed_globals:
        state.setdefault("global_variables", {}).clear()
        state["global_variables"].update(staged["global_variables"])
    for spirit_id in changed_spirits:
        state["spirits"][spirit_id] = staged["spirits"][spirit_id]
    return outcomes
