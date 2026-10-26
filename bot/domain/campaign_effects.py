from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

from .state_changes import (
    conditions_pass,
    global_conditions_pass,
    match_country,
    projection_has_negative,
)
from .structured_conditions import EvaluationContext
from .effects import apply_effects, normalize_effects, EffectError


COUNTRY_SCOPE = "country"
GLOBAL_SCOPE = "global"
COUNTRY_TARGET_MODES = {"one", "selected", "all"}


def _integer(value: Any, field_name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer")
    return value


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


def _conditions(value: Any, *, global_only: bool) -> tuple[str | dict[str, Any], ...]:
    from .structured_conditions import normalize_conditions
    return tuple(normalize_conditions(value, global_only=global_only))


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
    conditions: tuple[str | dict[str, Any], ...]
    resource_changes: dict[str, int]
    global_changes: dict[str, int]
    effects: tuple[dict[str, Any], ...]
    revision: int | None = None

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "ScheduledCampaignEffect":
        if not isinstance(raw, Mapping):
            raise ValueError("scheduled effect must be a mapping")
        effect_id = str(raw.get("id") or "").strip()
        if not effect_id or len(effect_id) > 64:
            raise ValueError("scheduled effect id is required")
        revision = _integer(raw["revision"], "revision") if "revision" in raw else None
        if revision is not None and revision < 1:
            raise ValueError("revision must be positive")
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
        effects = tuple(normalize_effects(raw.get("effects", [])))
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
            if (not resource_changes and not effects) or global_changes or any(
                effect["type"] == "add_global" for effect in effects
            ):
                raise ValueError(
                    "country effects require resource changes only"
                )
        else:
            target_mode = None
            if targets or resource_changes or (not global_changes and not effects) or any(
                effect["type"] != "add_global" for effect in effects
            ):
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
            effects=effects,
            revision=revision,
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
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
        if self.effects:
            result["effects"] = list(self.effects)
        if self.revision is not None:
            result["revision"] = self.revision
        return result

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


def scheduled_effect_targets(
    state: Mapping[str, Any], effect: ScheduledCampaignEffect,
) -> tuple[list[str], list[str]]:
    """Resolve configured targets once, retaining missing names for diagnostics."""
    targets = (list(state.get("countries", {})) if effect.target_mode == "all"
               else effect.target_countries)
    resolved, missing = [], []
    for name in targets:
        country = match_country(state, name)
        if country is None:
            missing.append(name)
        elif country not in resolved:
            resolved.append(country)
    return resolved, missing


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
            if isinstance(raw_effect, Mapping) and raw_effect.get("effects"):
                raise
            continue
        if not effect.is_due(move):
            continue
        # All targets see pre-effect balances/globals/Spirit state. Effect
        # application never mutates the other collections read by conditions.
        evaluation_state = dict(state)
        for key in ("countries", "global_variables", "spirits"):
            if key in state:
                evaluation_state[key] = deepcopy(state[key])
        if effect.scope == GLOBAL_SCOPE:
            if not global_conditions_pass(effect.to_dict(), evaluation_state,
                                          context=EvaluationContext(None, move)):
                _skip(result, effect, "conditions")
                continue
            try:
                apply_effects(state, effect.to_dict(), EvaluationContext(None, move),
                              source_kind="scheduled_effect", source_id=f"{effect.id}:{move}",
                              cause_id=f"scheduled:{effect.id}:{move}")
            except EffectError:
                if effect.effects:
                    raise
                _skip(result, effect, "invalid_global_value")
                continue
            result.applied.append(
                {
                    "id": effect.id,
                    "name": effect.name,
                    "scope": GLOBAL_SCOPE,
                    "global_changes": dict(effect.global_changes),
                }
            )
            continue

        resolved_targets, missing = scheduled_effect_targets(evaluation_state, effect)
        for configured_name in missing:
            if effect.effects:
                raise EffectError(f"unknown country: {configured_name}")
            _skip(result, effect, "missing_country", country=configured_name)

        definition = {
            "conditions": list(effect.conditions),
            "resource_changes": effect.resource_changes,
            "effects": list(effect.effects),
        }
        for country in resolved_targets:
            if not conditions_pass(definition, evaluation_state, country,
                                   context=EvaluationContext(country, move)):
                _skip(result, effect, "conditions", country=country)
                continue
            if projection_has_negative(evaluation_state, country, definition):
                _skip(result, effect, "negative_resource", country=country)
                continue
            apply_effects(state, definition, EvaluationContext(country, move),
                          source_kind="scheduled_effect", source_id=f"{effect.id}:{move}:{country}",
                          cause_id=f"scheduled:{effect.id}:{move}")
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
