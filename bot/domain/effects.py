"""Transactional resource effects shared by decisions and scheduled campaigns."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .resources import BASE_RESOURCES, apply_resource_change, resource_storage, resource_value
from .structured_conditions import (
    ConditionError, EvaluationContext, _country_ref, _name, _resource_name,
    resolve_country, resolve_resource,
)
from .spirits import SpiritError, spirit_from_state


class EffectError(ValueError):
    pass


def normalize_effects(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        raise EffectError("effects must be a list")
    result: list[dict[str, Any]] = []
    assignments: set[tuple[str, str]] = set()
    for entry in raw:
        if not isinstance(entry, Mapping) or not isinstance(entry.get("type"), str):
            raise EffectError("invalid effect operation")
        kind = entry["type"]
        expected = ({"type", "target", "resource", "value"} if kind in {"set_resource", "add_resource"}
                    else {"type", "name", "value"} if kind == "add_global"
                    else {"type", "spirit_id"} if kind in {"activate_spirit", "deactivate_spirit"}
                    else set())
        if not expected or set(entry) != expected:
            raise EffectError("invalid effect operation fields")
        if "value" in expected and type(entry["value"]) is not int:
            raise EffectError("effect value must be an integer")
        try:
            if kind in {"activate_spirit", "deactivate_spirit"}:
                _name(entry["spirit_id"])
                if len(entry["spirit_id"]) > 64:
                    raise EffectError("invalid Spirit id")
            elif kind == "add_global":
                _name(entry["name"])
                if entry["name"] == "move_number":
                    raise EffectError("move_number cannot be changed by an effect")
            else:
                _country_ref(entry["target"])
                _resource_name(entry["resource"])
        except ConditionError as exc:
            raise EffectError(str(exc)) from exc
        if kind == "set_resource":
            key = repr(entry["target"]), repr(entry["resource"])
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
                  context: EvaluationContext) -> list[dict[str, Any]]:
    """Validate against current state and publish the complete bundle only on success.

    Legacy deltas precede typed operations. Typed operations then run in list order;
    an add after a set modifies that assignment, while a later set replaces earlier adds.
    """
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
    staged = deepcopy(state)
    outcomes: list[dict[str, Any]] = []
    assignments: set[tuple[str, str]] = set()
    changed_countries: set[str] = set()
    changed_globals = False
    changed_spirits: set[str] = set()
    for operation in [*_legacy_operations(definition), *typed]:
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
            outcomes.append({"type": kind, "spirit_id": spirit_id,
                             "before": before, "after": after})
            continue
        value = operation["value"]
        if kind == "add_global":
            globals_map = staged.setdefault("global_variables", {})
            name = operation["name"]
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
            changed_globals = True
            outcomes.append({"type": kind, "name": name, "before": before, "after": after})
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
        record = staged["countries"][country]
        resources = record.get("resources", {})
        extras = record.get("extra_resources", {})
        if "legacy" not in operation and "legacy_foreign" not in operation:
            if resource not in BASE_RESOURCES and resource not in extras:
                raise EffectError(f"unknown resource: {country}.{resource}")
            if resource in record.get("disabled_resources", []):
                raise EffectError(f"disabled resource: {country}.{resource}")
            for values in (resources, extras):
                if resource in values and (type(values[resource]) is not int):
                    raise EffectError(f"invalid resource value: {country}.{resource}")
        storage_values = extras if resource in extras else resources
        before = resource_value(record, resource) if resource not in storage_values else int(storage_values[resource])
        after = value if kind == "set_resource" else before + value
        if kind == "set_resource" and after < 0:
            raise EffectError(f"negative resource: {country}.{resource}")
        if kind == "set_resource":
            key = country, resource
            if key in assignments:
                raise EffectError(f"duplicate assignment: {country}.{resource}")
            assignments.add(key)
            resource_storage(record, resource)[resource] = after
        else:
            apply_resource_change(record, resource, value)
        changed_countries.add(country)
        outcomes.append({"type": kind, "country": country, "resource": resource,
                         "before": before, "after": after})
    for country, resource in {(item["country"], item["resource"]) for item in outcomes if "resource" in item}:
        if resource_value(staged["countries"][country], resource) < 0:
            raise EffectError(f"negative resource: {country}.{resource}")
    for country in changed_countries:
        state["countries"][country].clear()
        state["countries"][country].update(staged["countries"][country])
    if changed_globals:
        state.setdefault("global_variables", {}).clear()
        state["global_variables"].update(staged["global_variables"])
    for spirit_id in changed_spirits:
        state["spirits"][spirit_id] = staged["spirits"][spirit_id]
    return outcomes
