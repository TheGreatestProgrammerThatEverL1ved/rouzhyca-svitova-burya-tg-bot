"""Persisted National Spirit definition and current state."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping

from .campaign_modifiers import PURCHASE_MODIFIER_KEYS, SUPPORTED_MODIFIER_KEYS, _multiplier
from .manual_actions import recover_manual_action


class SpiritError(ValueError):
    pass


def normalize_spirit(raw: Any) -> dict[str, Any]:
    required = {"id", "revision", "country", "name", "description", "active", "modifiers"}
    if not isinstance(raw, Mapping) or not required <= set(raw) or set(raw) - required - {"manual_action"}:
        raise SpiritError("invalid Spirit fields")
    for field, limit in (("id", 64), ("country", 200), ("name", 200)):
        value = raw[field]
        if not isinstance(value, str) or not value.strip() or len(value) > limit:
            raise SpiritError(f"invalid Spirit {field}")
    if type(raw["revision"]) is not int or raw["revision"] < 1:
        raise SpiritError("invalid Spirit revision")
    if not isinstance(raw["description"], str):
        raise SpiritError("invalid Spirit description")
    if type(raw["active"]) is not bool:
        raise SpiritError("invalid Spirit active state")
    modifiers = raw["modifiers"]
    if not isinstance(modifiers, Mapping) or any(key not in SUPPORTED_MODIFIER_KEYS for key in modifiers):
        raise SpiritError("unsupported Spirit modifier")
    try:
        parsed = {key: _multiplier(value, allow_zero=key in PURCHASE_MODIFIER_KEYS)
                  for key, value in modifiers.items()}
    except ValueError as exc:
        raise SpiritError(str(exc)) from exc
    from .manual_actions import normalize_manual_action
    try:
        manual = normalize_manual_action(raw.get("manual_action"))
    except ValueError as exc:
        raise SpiritError(str(exc)) from exc
    return {**({"manual_action": manual} if manual else {}), "id": raw["id"], "revision": raw["revision"],
            "country": raw["country"], "name": raw["name"],
            "description": raw["description"], "active": raw["active"],
            "modifiers": parsed}


def spirit_from_state(state: Mapping[str, Any], spirit_id: str) -> dict[str, Any]:
    records = state.get("spirits", {})
    if not isinstance(records, Mapping) or spirit_id not in records:
        raise SpiritError(f"unknown Spirit reference: {spirit_id}")
    try:
        spirit = normalize_spirit(records[spirit_id])
    except (ValueError, TypeError) as exc:
        raise SpiritError(f"invalid Spirit reference: {spirit_id}") from exc
    if spirit["id"] != spirit_id or spirit["country"] not in state.get("countries", {}):
        raise SpiritError(f"invalid Spirit reference: {spirit_id}")
    return spirit


def normalize_spirits(raw: Any) -> Any:
    if not isinstance(raw, dict):
        return raw
    result = deepcopy(raw)
    for key, value in raw.items():
        candidate = dict(value) if isinstance(value, Mapping) else value
        if isinstance(candidate, Mapping):
            manual = recover_manual_action(candidate.pop("manual_action", None))
            if manual:
                candidate["manual_action"] = manual
        try:
            normalized = normalize_spirit(candidate)
        except (ValueError, TypeError):
            continue
        if normalized["id"] == key:
            result[key] = normalized
    return result
