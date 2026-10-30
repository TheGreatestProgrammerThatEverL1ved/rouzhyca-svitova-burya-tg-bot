from __future__ import annotations

import math
from dataclasses import dataclass
from fractions import Fraction
from typing import Any, Mapping, Optional

from .pricing import InvalidPrice, pricing_number, pricing_product

from .state_changes import (
    condition_key,
    conditions_pass,
    match_country,
    parse_condition_comparison,
)


SUPPORTED_MODIFIER_KEYS = (
    "factory_production",
    "military_factory_production",
    "shipyard_production",
    "division_cap_multiplier",
    "ship_cap_multiplier",
    "factory_cost_multiplier",
    "military_factory_cost_multiplier",
    "shipyard_cost_multiplier",
)
MODIFIER_ALIASES = {"income_multiplier": "factory_production"}
PURCHASE_MODIFIER_KEYS = frozenset({
    "factory_cost_multiplier", "military_factory_cost_multiplier", "shipyard_cost_multiplier",
})
TARGET_MODES = {"one", "selected", "all"}


def canonical_modifier_key(modifier_key: str) -> str:
    return MODIFIER_ALIASES.get(modifier_key, modifier_key)


def _target_countries(value: Any) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        raise ValueError("target_countries must be a list")
    countries: list[str] = []
    seen: set[str] = set()
    for raw_country in value:
        country = str(raw_country or "").strip()
        folded = country.casefold()
        if not country:
            raise ValueError("target country names must not be empty")
        if folded not in seen:
            countries.append(country)
            seen.add(folded)
    return tuple(countries)


def _conditions(value: Any) -> tuple[str | dict[str, Any], ...]:
    from .structured_conditions import normalize_conditions
    return tuple(normalize_conditions(value))


def _multiplier(value: Any, *, allow_zero: bool = False) -> float:
    if allow_zero:
        return pricing_number(value)
    if isinstance(value, bool):
        raise ValueError("multiplier must be numeric")
    try:
        multiplier = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError("multiplier must be numeric") from exc
    if not math.isfinite(multiplier) or multiplier <= 0:
        raise ValueError("multiplier must be a positive finite number")
    return multiplier


@dataclass(frozen=True)
class CampaignModifier:
    id: str
    name: str
    enabled: bool
    target_mode: str
    target_countries: tuple[str, ...]
    modifier_key: str
    multiplier: float
    conditions: tuple[str | dict[str, Any], ...]
    revision: int | None = None

    @classmethod
    def from_mapping(cls, raw: Mapping[str, Any]) -> "CampaignModifier":
        if not isinstance(raw, Mapping):
            raise ValueError("campaign modifier must be a mapping")
        modifier_id = str(raw.get("id") or "").strip()
        if not modifier_id or len(modifier_id) > 64:
            raise ValueError("campaign modifier id is required")
        revision = raw.get("revision")
        if revision is not None and (type(revision) is not int or revision < 1):
            raise ValueError("revision must be a positive integer")
        name = str(raw.get("name") or "").strip()
        if not name or len(name) > 200:
            raise ValueError("campaign modifier name is required")
        enabled = raw.get("enabled", True)
        if not isinstance(enabled, bool):
            raise ValueError("enabled must be a boolean")
        target_mode = str(raw.get("target_mode") or "").strip().lower()
        if target_mode not in TARGET_MODES:
            raise ValueError("invalid country target mode")
        targets = _target_countries(raw.get("target_countries", []))
        if target_mode == "one" and len(targets) != 1:
            raise ValueError("one-country modifiers require exactly one target")
        if target_mode == "selected" and not targets:
            raise ValueError("selected-country modifiers require targets")
        if target_mode == "all" and targets:
            raise ValueError("all-country modifiers cannot list targets")
        modifier_key = str(raw.get("modifier_key") or "").strip()
        if modifier_key not in SUPPORTED_MODIFIER_KEYS:
            raise ValueError("unsupported modifier key")
        return cls(
            id=modifier_id,
            name=name,
            enabled=enabled,
            target_mode=target_mode,
            target_countries=targets,
            modifier_key=modifier_key,
            multiplier=_multiplier(raw.get("multiplier"), allow_zero=modifier_key in PURCHASE_MODIFIER_KEYS),
            conditions=_conditions(raw.get("conditions", [])),
            revision=revision,
        )

    def to_dict(self) -> dict[str, Any]:
        result = {
            "id": self.id,
            "name": self.name,
            "enabled": self.enabled,
            "target_mode": self.target_mode,
            "target_countries": list(self.target_countries),
            "modifier_key": self.modifier_key,
            "multiplier": self.multiplier,
            "conditions": list(self.conditions),
        }
        if self.revision is not None:
            result["revision"] = self.revision
        return result


def normalize_campaign_modifier(raw: Mapping[str, Any]) -> dict[str, Any]:
    return CampaignModifier.from_mapping(raw).to_dict()


def _modifier_models(raw: Any) -> list[CampaignModifier]:
    if not isinstance(raw, list):
        return []
    result: list[CampaignModifier] = []
    seen: set[str] = set()
    for entry in raw:
        try:
            modifier = CampaignModifier.from_mapping(entry)
        except (TypeError, ValueError):
            continue
        if modifier.id in seen:
            continue
        result.append(modifier)
        seen.add(modifier.id)
    return result


def normalize_campaign_modifiers(raw: Any) -> list[dict[str, Any]]:
    result = []
    seen = set()
    for entry in raw if isinstance(raw, list) else []:
        if not isinstance(entry, Mapping):
            continue
        try:
            modifier = CampaignModifier.from_mapping(entry)
        except (TypeError, ValueError):
            # Keep invalid price definitions visible to purchase validation.
            # Dropping them on reload would silently authorize a different price.
            key = entry.get("modifier_key")
            if isinstance(key, str) and key in PURCHASE_MODIFIER_KEYS:
                result.append(dict(entry))
            continue
        if modifier.id not in seen:
            result.append(modifier.to_dict())
            seen.add(modifier.id)
    return result


def resolve_purchase_modifier(
    state: Mapping[str, Any], country: str, key: str,
) -> float | Fraction:
    """Resolve one construction factor without legacy skip/default fallbacks."""
    resolved = match_country(state, country)
    record = state.get("countries", {}).get(resolved, {})
    static = record.get("modifiers", {})
    if not isinstance(static, Mapping):
        raise InvalidPrice("invalid static construction modifiers")
    factors = [static.get(key, 1.0)]
    applicable = []
    seen = set()
    definitions = state.get("campaign_modifiers", [])
    if not isinstance(definitions, list):
        raise InvalidPrice("invalid construction campaign modifiers")
    for raw in definitions:
        if not isinstance(raw, Mapping) or raw.get("modifier_key") != key:
            continue
        if raw.get("enabled") is False:
            continue
        try:
            # Resolve targeting/conditions before inspecting the actual factor.
            scope = CampaignModifier.from_mapping({**raw, "multiplier": 1.0})
            if not modifier_targets_country(scope, state, country):
                continue
            if not conditions_pass(scope.to_dict(), state, resolved):
                continue
            modifier = CampaignModifier.from_mapping(raw)
        except (TypeError, ValueError, OverflowError) as exc:
            raise InvalidPrice("invalid construction campaign modifier") from exc
        if modifier.id not in seen:
            applicable.append(modifier)
            seen.add(modifier.id)
    factors.extend(item.multiplier for item in sorted(applicable, key=lambda item: item.id))
    from .spirits import spirit_from_state
    spirits = state.get("spirits", {})
    if not isinstance(spirits, Mapping):
        raise InvalidPrice("invalid construction Spirits")
    for ident in sorted(ident for ident in spirits if isinstance(ident, str)):
        raw = spirits[ident]
        if not isinstance(raw, Mapping) or raw.get("country") != resolved or raw.get("active") is False:
            continue
        modifiers = raw.get("modifiers", {})
        if isinstance(modifiers, Mapping) and key not in modifiers:
            continue
        try:
            spirit = spirit_from_state(state, ident)
        except (TypeError, ValueError, OverflowError) as exc:
            raise InvalidPrice("invalid construction Spirit") from exc
        factors.append(spirit["modifiers"][key])
    return pricing_product(factors)


def modifier_targets_country(
    modifier: CampaignModifier, state: Mapping[str, Any], country: str
) -> bool:
    resolved_country = match_country(state, country)
    if resolved_country is None:
        return False
    if modifier.target_mode == "all":
        return True
    return any(
        match_country(state, target) == resolved_country
        for target in modifier.target_countries
    )


def _static_base(modifiers: Mapping[str, Any], key: str) -> float:
    if not isinstance(modifiers, Mapping):
        return 1.0
    if key in modifiers:
        raw_value = modifiers[key]
    elif key == "factory_production" and "income_multiplier" in modifiers:
        raw_value = modifiers["income_multiplier"]
    else:
        return 1.0
    try:
        base = float(raw_value)
    except (TypeError, ValueError, OverflowError):
        return 1.0
    return base if math.isfinite(base) else 1.0


def _full_happiness_condition(condition: str | Mapping[str, Any], country: str) -> bool:
    """Recognize a standalone full-happiness guard, never a compound extra rule."""
    if isinstance(condition, Mapping):
        if set(condition) in ({"all"}, {"any"}):
            children = next(iter(condition.values()))
            return bool(children) and all(_full_happiness_condition(child, country) for child in children)
        comparison = condition.get("compare", {})
        left, op, right = (comparison.get(key) for key in ("left", "op", "right"))
        if isinstance(left, Mapping) and set(left) == {"number"}:
            left, right = right, left
            op = {"<=": ">=", "<": ">", "==": "=="}.get(op)
        if not isinstance(left, Mapping) or set(left) != {"resource"}:
            return False
        resource = left["resource"]
        target = resource.get("country")
        local = target == "acting" or (isinstance(target, Mapping)
                                      and str(target.get("fixed", "")).casefold() == country.casefold())
        if resource.get("name") != "happiness" or not local:
            return False
        value = right.get("number") if isinstance(right, Mapping) and set(right) == {"number"} else None
    else:
        comparison = parse_condition_comparison(condition)
        if not comparison:
            return False
        left, op, right = comparison
        try:
            value = float(right)
        except ValueError:
            try:
                value = float(left)
            except ValueError:
                return False
            left, op = right, {"<=": ">=", "<": ">", "==": "=="}.get(op)
        if "." in left:
            target, left = left.rsplit(".", 1)
            if target.strip().casefold() != country.casefold():
                return False
        if condition_key(left.strip()) != "happiness":
            return False
    return (op in {"==", ">="} and value == 100) or (op == ">" and value == 99)


def resolve_effective_modifiers(
    state: Mapping[str, Any],
    country: str,
    static_modifiers: Optional[Mapping[str, Any]] = None,
    definitions: Any = None,
) -> dict[str, float]:
    resolved_country = match_country(state, country)
    if static_modifiers is None:
        static_modifiers = (
            state.get("countries", {}).get(resolved_country, {}).get("modifiers", {})
            if resolved_country is not None
            else {}
        )
    effective = {
        key: _static_base(static_modifiers, key)
        for key in SUPPORTED_MODIFIER_KEYS
    }
    if resolved_country is None:
        return effective

    raw_definitions = (
        state.get("campaign_modifiers", []) if definitions is None else definitions
    )
    return _resolve_effective_modifiers_from_models(
        state,
        resolved_country,
        static_modifiers,
        _modifier_models(raw_definitions),
    )


def _resolve_effective_modifiers_from_models(
    state: Mapping[str, Any],
    resolved_country: Optional[str],
    static_modifiers: Mapping[str, Any],
    modifiers: list[CampaignModifier],
    prepared_targets: Optional[Mapping[str, Optional[frozenset[Any]]]] = None,
    *, for_production: bool = False,
) -> dict[str, float]:
    applicable: list[CampaignModifier] = []
    effective = {
        key: _static_base(static_modifiers, key)
        for key in SUPPORTED_MODIFIER_KEYS
    }
    if resolved_country is None:
        return effective
    for modifier in modifiers:
        if not modifier.enabled:
            continue
        if prepared_targets is None:
            targets_country = modifier_targets_country(modifier, state, resolved_country)
        else:
            targets = prepared_targets[modifier.id]
            targets_country = targets is None or resolved_country in targets
        if not targets_country:
            continue
        if not conditions_pass(modifier.to_dict(), state, resolved_country):
            continue
        applicable.append(modifier)
    for modifier in sorted(applicable, key=lambda item: item.id):
        # calculate_production supplies the core x2. Equivalent configured x2
        # rules represent that same bonus; retain every other multiplier.
        if (for_production and modifier.modifier_key == "factory_production"
                and modifier.multiplier == 2 and modifier.conditions
                and state["countries"][resolved_country].get("resources", {}).get("happiness") == 100
                and all(_full_happiness_condition(condition, resolved_country)
                        for condition in modifier.conditions)):
            continue
        effective[modifier.modifier_key] *= modifier.multiplier
    from .spirits import SpiritError, spirit_from_state
    spirits = state.get("spirits", {})
    if isinstance(spirits, Mapping):
        for spirit_id in sorted(key for key in spirits if isinstance(key, str)):
            try:
                spirit = spirit_from_state(state, spirit_id)
            except (SpiritError, TypeError):
                continue
            if spirit["active"] and spirit["country"] == resolved_country:
                for key, multiplier in spirit["modifiers"].items():
                    effective[key] *= multiplier
    return effective


def resolve_all_effective_modifiers(
    state: Mapping[str, Any], definitions: Any = None, *, for_production: bool = False,
) -> dict[str, dict[str, float]]:
    """Resolve configured factors; production excludes copies of the core happiness bonus."""
    countries = state.get("countries", {})
    if not isinstance(countries, Mapping):
        return {}
    raw_definitions = (
        state.get("campaign_modifiers", []) if definitions is None else definitions
    )
    modifiers = _modifier_models(raw_definitions)
    prepared_targets: dict[str, Optional[frozenset[Any]]] = {}
    for modifier in modifiers:
        if modifier.target_mode == "all":
            prepared_targets[modifier.id] = None
            continue
        prepared_targets[modifier.id] = frozenset(
            resolved
            for target in modifier.target_countries
            if (resolved := match_country(state, target)) is not None
        )
    return {
        str(country): _resolve_effective_modifiers_from_models(
            state,
            match_country(state, str(country)),
            info.get("modifiers", {}) if isinstance(info, Mapping) else {},
            modifiers,
            prepared_targets,
            for_production=for_production,
        )
        for country, info in countries.items()
    }
