from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from .state_changes import (
    apply_changes,
    apply_global_changes,
    condition_is_supported,
    conditions_pass,
    global_conditions_pass,
    match_country,
    projection_has_negative,
)


COUNTRY_SCOPE = "country"
GLOBAL_SCOPE = "global"
COUNTRY_TARGET_MODES = {"one", "selected", "all"}


def _integer(value: Any, field_name: str) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer")
    try:
        return int(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be an integer") from exc


def _changes(value: Any, field_name: str) -> dict[str, int]:
    if not isinstance(value, Mapping):
        raise ValueError(f"{field_name} must be a mapping")
    result: dict[str, int] = {}
    for raw_name, raw_delta in value.items():
        name = str(raw_name or "").strip()
        if not name:
            raise ValueError(f"{field_name} names must not be empty")
        delta = _integer(raw_delta, f"{field_name} values")
        if delta:
            result[name] = delta
    return result


def _conditions(value: Any, *, global_only: bool) -> tuple[str, ...]:
    if value is None:
        entries: list[Any] = []
    elif isinstance(value, str):
        entries = [value]
    elif isinstance(value, list):
        entries = value
    else:
        raise ValueError("conditions must be a list")
    result: list[str] = []
    for raw_condition in entries:
        condition = str(raw_condition or "").strip()
        if not condition or not condition_is_supported(
            condition, global_only=global_only
        ):
            raise ValueError("unsupported condition")
        result.append(condition)
    return tuple(result)


def _target_countries(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError("target_countries must be a list")
    result: list[str] = []
    seen: set[str] = set()
    for raw_country in value:
        country = str(raw_country or "").strip()
        folded = country.casefold()
        if not country:
            raise ValueError("target country names must not be empty")
        if folded not in seen:
            result.append(country)
            seen.add(folded)
    return tuple(result)


@dataclass(frozen=True)
class ScheduledCampaignEffect:
    id: str
    name: str
    enabled: bool
    scope: str
    target_mode: Optional[str]
    target_countries: tuple[str, ...]
    start_move: int
    end_move: Optional[int]
    every_moves: int
    conditions: tuple[str, ...]
    resource_changes: dict[str, int]
    global_changes: dict[str, int]

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "ScheduledCampaignEffect":
        if not isinstance(raw, Mapping):
            raise ValueError("scheduled effect must be a mapping")
        effect_id = str(raw.get("id") or "").strip()
        if not effect_id or len(effect_id) > 64:
            raise ValueError("scheduled effect id is required")
        name = str(raw.get("name") or "").strip()
        if not name or len(name) > 200:
            raise ValueError("scheduled effect name is required")
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        scope = str(raw.get("scope") or "").strip().lower()
        if scope not in {COUNTRY_SCOPE, GLOBAL_SCOPE}:
            raise ValueError("scope must be country or global")
        start_move = _integer(raw.get("start_move"), "start_move")
        every_moves = _integer(raw.get("every_moves"), "every_moves")
        end_raw = raw.get("end_move")
        end_move = None if end_raw is None else _integer(end_raw, "end_move")
        if start_move < 1:
            raise ValueError("start_move must be at least 1")
        if every_moves < 1:
            raise ValueError("every_moves must be at least 1")
        if end_move is not None and end_move < start_move:
            raise ValueError("end_move must not be before start_move")

        targets = _target_countries(raw.get("target_countries", []))
        resource_changes = _changes(
            raw.get("resource_changes", {}), "resource_changes"
        )
        global_changes = _changes(raw.get("global_changes", {}), "global_changes")
        if "move_number" in global_changes:
            raise ValueError("move_number cannot be changed by a scheduled effect")

        if scope == COUNTRY_SCOPE:
            target_mode = str(raw.get("target_mode") or "").strip().lower()
            if target_mode not in COUNTRY_TARGET_MODES:
                raise ValueError("invalid country target mode")
            if target_mode == "one" and len(targets) != 1:
                raise ValueError("one-country effects require exactly one target")
            if target_mode == "selected" and not targets:
                raise ValueError("selected-country effects require targets")
            if target_mode == "all" and targets:
                raise ValueError("all-country effects cannot list targets")
            if not resource_changes or global_changes:
                raise ValueError(
                    "country effects require resource changes only"
                )
        else:
            target_mode = None
            if targets or resource_changes or not global_changes:
                raise ValueError("global effects require global changes only")

        effect_conditions = _conditions(
            raw.get("conditions", []), global_only=scope == GLOBAL_SCOPE
        )
        return cls(
            id=effect_id,
            name=name,
            enabled=enabled,
            scope=scope,
            target_mode=target_mode,
            target_countries=targets,
            start_move=start_move,
            end_move=end_move,
            every_moves=every_moves,
            conditions=effect_conditions,
            resource_changes=resource_changes,
            global_changes=global_changes,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "scope": self.scope,
            "target_mode": self.target_mode,
            "target_countries": list(self.target_countries),
            "start_move": self.start_move,
            "end_move": self.end_move,
            "every_moves": self.every_moves,
            "conditions": list(self.conditions),
            "resource_changes": dict(self.resource_changes),
            "global_changes": dict(self.global_changes),
        }

    def is_due(self, move: int) -> bool:
        return (
            self.enabled
            and move >= self.start_move
            and (self.end_move is None or move <= self.end_move)
            and (move - self.start_move) % self.every_moves == 0
        )


def normalize_scheduled_effect(raw: Mapping[str, Any]) -> dict[str, Any]:
    return ScheduledCampaignEffect.from_mapping(raw).to_dict()


def normalize_scheduled_effects(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        try:
            effect = ScheduledCampaignEffect.from_mapping(entry)
        except (TypeError, ValueError):
            continue
        if effect.id in seen:
            continue
        result.append(effect.to_dict())
        seen.add(effect.id)
    return result


@dataclass
class ScheduledEffectsResult:
    applied: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)


def _skip(
    result: ScheduledEffectsResult,
    effect: ScheduledCampaignEffect,
    reason: str,
    *,
    country: Optional[str] = None,
) -> None:
    entry: dict[str, Any] = {
        "id": effect.id,
        "name": effect.name,
        "scope": effect.scope,
        "reason": reason,
    }
    if country is not None:
        entry["country"] = country
    result.skipped.append(entry)


def apply_scheduled_effects(
    state: dict[str, Any], move: int, definitions: Any
) -> ScheduledEffectsResult:
    result = ScheduledEffectsResult()
    if not isinstance(definitions, list):
        return result
    for raw_effect in definitions:
        try:
            effect = ScheduledCampaignEffect.from_mapping(raw_effect)
        except (TypeError, ValueError):
            continue
        if not effect.is_due(move):
            continue
        evaluation_state = deepcopy(state)
        if effect.scope == GLOBAL_SCOPE:
            if not global_conditions_pass(effect.to_dict(), evaluation_state):
                _skip(result, effect, "conditions")
                continue
            globals_map = state.get("global_variables", {})
            try:
                for name in effect.global_changes:
                    int(globals_map.get(name, 0))
            except (TypeError, ValueError):
                _skip(result, effect, "invalid_global_value")
                continue
            apply_global_changes(state, effect.global_changes)
            result.applied.append(
                {
                    "id": effect.id,
                    "name": effect.name,
                    "scope": GLOBAL_SCOPE,
                    "global_changes": dict(effect.global_changes),
                }
            )
            continue

        if effect.target_mode == "all":
            targets = list(evaluation_state.get("countries", {}))
        else:
            targets = list(effect.target_countries)
        resolved_targets: list[tuple[str, str]] = []
        seen_targets: set[str] = set()
        for configured_name in targets:
            country = match_country(evaluation_state, configured_name)
            if country is None:
                _skip(result, effect, "missing_country", country=configured_name)
                continue
            if country in seen_targets:
                continue
            resolved_targets.append((configured_name, country))
            seen_targets.add(country)

        definition = {
            "conditions": list(effect.conditions),
            "resource_changes": effect.resource_changes,
        }
        for _, country in resolved_targets:
            if not conditions_pass(definition, evaluation_state, country):
                _skip(result, effect, "conditions", country=country)
                continue
            if projection_has_negative(evaluation_state, country, definition):
                _skip(result, effect, "negative_resource", country=country)
                continue
            apply_changes(state, country, definition)
            result.applied.append(
                {
                    "id": effect.id,
                    "name": effect.name,
                    "scope": COUNTRY_SCOPE,
                    "country": country,
                    "resource_changes": dict(effect.resource_changes),
                }
            )
    return result
