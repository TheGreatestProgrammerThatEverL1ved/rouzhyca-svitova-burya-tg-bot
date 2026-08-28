from __future__ import annotations

import math
from typing import Any, Mapping, MutableMapping, Optional, Protocol

from .resources import resource_storage, resource_value


class CountryState(Protocol):
    resources: dict[str, int]
    disabled_resources: list[str]
    modifiers: dict[str, float]


def calculate_production(country: CountryState, rules: Mapping[str, Any]) -> tuple[int, int, int]:
    disabled = set(country.disabled_resources)
    production_multiplier = country.modifiers.get(
        "factory_production", country.modifiers.get("income_multiplier", 1.0)
    )
    factories = 0 if "factories" in disabled else country.resources.get("factories", 0)
    base_money = float(factories * 50 * production_multiplier)
    rule = rules.get("double_money_on_full_happiness", {}) if rules else {}
    enabled, multiplier, threshold = False, 2.0, 100.0
    if isinstance(rule, Mapping):
        enabled = bool(rule.get("enabled", True))
        modifiers = rule.get("modifiers", {})
        if isinstance(modifiers, Mapping):
            try:
                multiplier = float(modifiers.get("multiplier", multiplier))
            except (TypeError, ValueError):
                pass
            try:
                threshold = float(modifiers.get("happiness_threshold", threshold))
            except (TypeError, ValueError):
                pass
    elif isinstance(rule, bool):
        enabled = rule
    money = base_money * multiplier if enabled and float(country.resources.get("happiness", 0)) >= threshold else base_money
    military = 0 if "military_factories" in disabled else country.resources.get("military_factories", 0)
    shipyards = 0 if "shipyards" in disabled else country.resources.get("shipyards", 0)
    divisions = int(military * 10 * float(country.modifiers.get("military_factory_production", 1.0)))
    ships = int(shipyards * 10 * float(country.modifiers.get("shipyard_production", 1.0)))
    return int(money), divisions, ships


def purchase_cost(
    base_prices: Mapping[str, Any], global_modifiers: Mapping[str, Any],
    country_modifiers: Mapping[str, Any], resource: str,
    modifier_key: Optional[str] = None,
) -> Optional[int]:
    if resource not in base_prices:
        return None
    modifier = float(global_modifiers.get(resource, 1.0))
    if modifier_key:
        modifier *= float(country_modifiers.get(modifier_key, 1.0))
    cost = float(base_prices[resource]) * modifier
    return 0 if cost <= 0 else max(1, math.ceil(cost))


def deal_purchase_error(
    *, quantity: int, price_per_unit: int, max_per_move: int,
    already_purchased: int, money: int,
) -> Optional[str]:
    if quantity <= 0:
        return "invalid_quantity"
    if max_per_move > 0 and already_purchased + quantity > max_per_move:
        return "move_limit"
    if money < price_per_unit * quantity:
        return "insufficient_money"
    return None


_CAP_MULTIPLIERS = {"divisions": "division_cap_multiplier", "ships": "ship_cap_multiplier"}


def _number(value: Any, cast):
    if value is None or value == "":
        return None
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


def enforce_caps(country: MutableMapping[str, Any], caps: Mapping[str, Any]) -> None:
    for resource, config in caps.items():
        if not isinstance(config, Mapping):
            continue
        storage = resource_storage(country, resource, normalize=False)
        if resource not in storage:
            continue
        current = _number(resource_value(country, resource), lambda value: int(float(value)))
        if current is None:
            continue
        minimum = _number(config.get("min"), lambda value: int(float(value)))
        maximum = _number(config.get("max"), lambda value: int(float(value)))
        dynamic = []
        ratios = config.get("per_resource")
        if isinstance(ratios, Mapping):
            for base, ratio_raw in ratios.items():
                ratio = _number(ratio_raw, float)
                if ratio is None:
                    continue
                limit = max(0.0, float(resource_value(country, base)) * ratio)
                key = _CAP_MULTIPLIERS.get(resource)
                multiplier = _number(country.get("modifiers", {}).get(key), float) if key else None
                if multiplier is not None:
                    limit *= multiplier
                dynamic.append(int(limit))
        if dynamic:
            maximum = min(dynamic) if maximum is None else min(maximum, min(dynamic))
        if minimum is not None:
            current = max(current, minimum)
        if maximum is not None:
            current = min(current, maximum)
        storage[resource] = current
