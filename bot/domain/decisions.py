"""Shared Control Decision authoring normalization (identity assigned by caller)."""
from __future__ import annotations

from typing import Any, Mapping


def normalize_decision(decision: Mapping[str, Any], *, countries: Mapping[str, Any]) -> dict[str, Any]:
    try:
        number = int(decision.get("number"))
    except (TypeError, ValueError) as exc:
        raise ValueError("decision number must be an integer") from exc
    name = str(decision.get("name", "")).strip()
    description = str(decision.get("description", "")).strip()
    changes_raw = decision.get("resource_changes", {})
    if not isinstance(changes_raw, dict):
        raise ValueError("resource_changes must be a mapping")
    changes: dict[str, int] = {}
    for resource, delta in changes_raw.items():
        if resource is None:
            continue
        key = str(resource).strip()
        if not key:
            continue
        try:
            changes[key] = int(delta)
        except (TypeError, ValueError) as exc:
            raise ValueError("resource change values must be integers") from exc
    global_raw = decision.get("global_changes", {})
    if not isinstance(global_raw, dict):
        raise ValueError("global_changes must be a mapping")
    global_changes: dict[str, int] = {}
    for variable, delta in global_raw.items():
        if variable is None:
            continue
        key = str(variable).strip()
        if not key:
            continue
        try:
            global_changes[key] = int(delta)
        except (TypeError, ValueError) as exc:
            raise ValueError("global change values must be integers") from exc
    country_changes_raw = decision.get("country_resource_changes", {})
    if isinstance(country_changes_raw, list):
        country_changes_entries = country_changes_raw
    elif isinstance(country_changes_raw, dict):
        country_changes_entries = [
            {"country": country_name, "resources": resources}
            for country_name, resources in country_changes_raw.items()
        ]
    else:
        raise ValueError("country_resource_changes must be a mapping or list")
    country_resource_changes: dict[str, dict[str, int]] = {}
    for entry in country_changes_entries:
        if not isinstance(entry, dict):
            continue
        country_name = str(entry.get("country", "")).strip()
        if not country_name:
            continue
        resources = entry.get("resources")
        if isinstance(resources, dict):
            resource_items = resources.items()
        else:
            resource = entry.get("resource")
            delta = entry.get("delta")
            resource_items = [(resource, delta)]
        for resource, delta in resource_items:
            if resource is None:
                continue
            resource_key = str(resource).strip()
            if not resource_key:
                continue
            try:
                country_resource_changes.setdefault(country_name, {})[resource_key] = int(delta)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    "country resource change values must be integers"
                ) from exc
    from .structured_conditions import normalize_conditions
    from .effects import normalize_effects
    from .target_slots import normalize_runtime_definition
    conditions = normalize_conditions(decision.get("conditions"), validate_legacy=False)
    effects = normalize_effects(decision.get("effects", []))
    enabled = bool(decision.get("enabled", True))
    if "max_uses" in decision:
        max_uses_raw = decision.get("max_uses")
    elif "one_time" in decision:
        max_uses_raw = 1 if bool(decision.get("one_time", False)) else 0
    else:
        max_uses_raw = 1
    try:
        max_uses = int(max_uses_raw)
    except (TypeError, ValueError) as exc:
        raise ValueError("max_uses must be an integer") from exc
    if max_uses < 0:
        max_uses = 0
    payload = {
        "number": number,
        "name": name,
        "description": description,
        "enabled": enabled,
        "max_uses": max_uses,
        "resource_changes": changes,
        "global_changes": global_changes,
        "country_resource_changes": country_resource_changes,
        "effects": effects,
        "conditions": conditions,
    }
    from .manual_actions import normalize_manual_action
    manual = normalize_manual_action(decision.get("manual_action"))
    if manual:
        payload["manual_action"] = manual
    runtime = normalize_runtime_definition(
        {key: decision[key] for key in ("target_slots", "player_branch", "approval_stages",
                                        "resolution_effects") if decision.get(key) is not None},
        countries=countries)
    if runtime["target_slots"] and any(
        effect["type"] in {"add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt", "set_country_flag"} and (
            isinstance(effect["target"], dict) and "binding" in effect["target"]
            or "resource" in effect and isinstance(effect["resource"], dict) and "binding" in effect["resource"])
        for effect in effects
    ):
        raise ValueError("immediate effects cannot use next-move target bindings")
    for key, value in runtime.items():
        if value:
            payload[key] = value
    return payload
