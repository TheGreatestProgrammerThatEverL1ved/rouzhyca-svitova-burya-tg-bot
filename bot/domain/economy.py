from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any, Collection, Mapping, MutableMapping, Optional, Protocol

from .resources import (
    INFRASTRUCTURE_RESOURCES, resource_storage, resource_value, is_reserved_pool_name,
)
from .wt_rules import building_base_increment
from .pricing import InvalidPrice, pricing_number, pricing_product


class CountryState(Protocol):
    resources: dict[str, int]
    disabled_resources: list[str]
    modifiers: dict[str, float]


def calculate_production(country: CountryState) -> tuple[int, int, int]:
    disabled = set(country.disabled_resources)
    production_multiplier = country.modifiers.get(
        "factory_production", country.modifiers.get("income_multiplier", 1.0)
    )
    if country.resources.get("happiness", 0) == 100:
        production_multiplier *= 2
    factories = 0 if "factories" in disabled else country.resources.get("factories", 0)
    money = float(factories * 50 * production_multiplier)
    military = 0 if "military_factories" in disabled else country.resources.get("military_factories", 0)
    shipyards = 0 if "shipyards" in disabled else country.resources.get("shipyards", 0)
    divisions = int(military * 10 * float(country.modifiers.get("military_factory_production", 1.0)))
    ships = int(shipyards * 10 * float(country.modifiers.get("shipyard_production", 1.0)))
    return int(money), divisions, ships


def purchase_cost(
    base_prices: Mapping[str, Any], global_modifiers: Mapping[str, Any],
    country_modifiers: Mapping[str, Any], resource: str,
    modifier_key: Optional[str] = None,
    *, state: Optional[Mapping[str, Any]] = None, country: str | None = None,
) -> Optional[int]:
    if resource not in base_prices:
        return None
    if modifier_key and not isinstance(country_modifiers, Mapping):
        return None
    try:
        base = pricing_number(base_prices[resource])
        factor = country_modifiers.get(modifier_key, 1.0) if modifier_key else 1.0
        if state is not None and country is not None and modifier_key:
            from .campaign_modifiers import resolve_purchase_modifier
            factor = resolve_purchase_modifier(state, country, modifier_key)
        modifier = pricing_product([global_modifiers.get(resource, 1.0), factor])
        increment = building_base_increment(state, resource) if state is not None else 0
        effective_base = pricing_number(base + pricing_number(increment))
        cost = pricing_product([effective_base, modifier])
        return 0 if cost == 0 else max(1, math.ceil(cost))
    except InvalidPrice:
        return None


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


def bundle_purchase_error(
    *, quantity: int, max_per_move: int, already_purchased: int,
    inputs: Mapping[str, int], balances: Mapping[str, int],
) -> Optional[str]:
    if type(quantity) is not int or quantity <= 0:
        return "invalid_quantity"
    if max_per_move > 0 and already_purchased + quantity > max_per_move:
        return "move_limit"
    if any(balances.get(resource, 0) < amount * quantity
           for resource, amount in inputs.items()):
        return "insufficient_input"
    return None


_CAP_MULTIPLIERS = {"divisions": "division_cap_multiplier", "ships": "ship_cap_multiplier"}


class ResourceCapValueError(ValueError):
    """A ratio or its calculated ceiling cannot be represented finitely."""


def finite_cap_ratio(value: Any) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ResourceCapValueError("resource cap ratio must be a finite number") from exc
    if not math.isfinite(number):
        raise ResourceCapValueError("resource cap ratio must be a finite number")
    return number


def _number(value: Any, cast):
    if value is None or value == "":
        return None
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


def effective_resource_caps(
    country: Mapping[str, Any], caps: Mapping[str, Any],
) -> Mapping[str, Any]:
    """Country fixed bounds replace only matching default bounds, retaining ratios."""
    overrides = country.get("resource_caps", {})
    if not overrides:
        return caps
    merged = dict(caps)
    for resource, bounds in overrides.items():
        entry = dict(caps.get(resource, {}))
        entry.update({key: bounds[key] for key in ("min", "max")
                      if key in bounds and bounds[key] not in (None, "")})
        merged[resource] = entry
    return merged


def validate_cap_limits(
    countries: Mapping[str, Any], caps: Mapping[str, Any],
    effective_modifiers: Mapping[str, Mapping[str, Any]],
) -> None:
    """Check proposed limits without enforcing balances or producing history."""
    from copy import deepcopy
    for name, country in countries.items():
        enforce_caps(deepcopy(country), caps, effective_modifiers.get(name, {}))


@dataclass(frozen=True)
class RatioLimit:
    resource: str
    balance: int
    ratio: float
    multiplier: float
    maximum: int


@dataclass(frozen=True)
class ResourceLimit:
    resource: str
    current: int
    minimum: int | None
    fixed_maximum: int | None
    maximum: int | None
    ratios: tuple[RatioLimit, ...]
    bounded: int

    @property
    def floor(self) -> int | None:
        floor = self.minimum
        if floor is not None and self.maximum is not None:
            floor = min(floor, self.maximum)
        if self.resource in INFRASTRUCTURE_RESOURCES:
            floor = max(0, floor) if floor is not None else 0
        return floor

    @property
    def ceiling(self) -> int | None:
        if self.maximum is not None and self.resource in INFRASTRUCTURE_RESOURCES:
            return max(0, self.maximum)
        return self.maximum

    @property
    def headroom(self) -> int | None:
        return None if self.ceiling is None else max(0, self.ceiling - self.current)


def _cap_entries(country: Mapping[str, Any], caps: Mapping[str, Any]):
    entries = effective_resource_caps(country, caps).items()
    if country.get("resource_caps"):
        entries = sorted(entries, key=lambda item: bool(item[1].get("per_resource"))
                         if isinstance(item[1], Mapping) else False)
    return entries


def _calculate_resource_limit(
    country: Mapping[str, Any], resource: str, config: Mapping[str, Any],
    effective_modifiers: Mapping[str, Any],
) -> ResourceLimit | None:
    current = _number(resource_value(country, resource), lambda value: int(float(value)))
    if current is None:
        return None
    original = resource_value(country, resource)
    minimum = _number(config.get("min"), lambda value: int(float(value)))
    maximum = _number(config.get("max"), lambda value: int(float(value)))
    dynamic = []
    ratio_limits = []
    ratios = config.get("per_resource")
    if isinstance(ratios, Mapping):
        for base, ratio_raw in ratios.items():
            ratio = finite_cap_ratio(ratio_raw)
            try:
                limit = float(resource_value(country, base)) * ratio
            except (TypeError, ValueError, OverflowError) as exc:
                raise ResourceCapValueError("resource cap limit is not finite") from exc
            if not math.isfinite(limit):
                raise ResourceCapValueError("resource cap limit is not finite")
            limit = max(0.0, limit)
            key = _CAP_MULTIPLIERS.get(resource)
            try:
                multiplier = _number(effective_modifiers.get(key), float) if key else None
            except OverflowError as exc:
                raise ResourceCapValueError("resource cap multiplier is not finite") from exc
            if multiplier is not None:
                limit *= multiplier
            if not math.isfinite(limit):
                raise ResourceCapValueError("resource cap limit is not finite")
            dynamic.append(int(limit))
            ratio_limits.append(RatioLimit(base, resource_value(country, base), ratio,
                                           multiplier if multiplier is not None else 1.0, int(limit)))
    fixed_maximum = maximum
    if dynamic:
        maximum = min(dynamic) if maximum is None else min(maximum, min(dynamic))
    if minimum is not None:
        current = max(current, minimum)
    if maximum is not None:
        current = min(current, maximum)
    bounded = max(0, current) if resource in INFRASTRUCTURE_RESOURCES else current
    return ResourceLimit(resource, original, minimum, fixed_maximum, maximum,
                         tuple(ratio_limits), bounded)


def assess_resource_limits(
    country: Mapping[str, Any], caps: Mapping[str, Any],
    modifiers: Optional[Mapping[str, Any]] = None,
    *, resources: Optional[Collection[str]] = None,
) -> tuple[ResourceLimit, ...]:
    """Read-only limits using enforcement order and projected preceding bounds.

    A prior capped base can affect a later ratio. Only private copies of the
    resource maps are projected; saved balances and exempt pools stay untouched.
    A resource selection skips unrelated bounds, as selected enforcement does.
    """
    projected = dict(country)
    for field in ("resources", "extra_resources"):
        projected[field] = dict(country.get(field, {}))
    effective_modifiers = modifiers if modifiers is not None else country.get("modifiers", {})
    result = []
    for resource, config in _cap_entries(country, caps):
        if resources is not None and resource not in resources:
            continue
        if is_reserved_pool_name(resource) or not isinstance(config, Mapping):
            continue
        storage = resource_storage(projected, resource, normalize=False)
        if resource not in storage:
            continue
        limit = _calculate_resource_limit(projected, resource, config, effective_modifiers)
        if limit is not None:
            storage[resource] = limit.bounded
            if limit.minimum is not None or limit.maximum is not None:
                result.append(limit)
    return tuple(result)


def enforce_caps(
    country: MutableMapping[str, Any],
    caps: Mapping[str, Any],
    modifiers: Optional[Mapping[str, Any]] = None,
    *, resources: Optional[Collection[str]] = None,
) -> None:
    """Apply effective bounds, optionally only to the selected resources."""
    effective_modifiers = (
        modifiers if modifiers is not None else country.get("modifiers", {})
    )
    # Apply fixed-only limits before resource-derived ceilings when overridden.
    entries = _cap_entries(country, caps)
    for resource, config in entries:
        if resources is not None and resource not in resources:
            continue
        if is_reserved_pool_name(resource):
            continue
        if not isinstance(config, Mapping):
            continue
        storage = resource_storage(country, resource, normalize=False)
        if resource not in storage:
            continue
        limit = _calculate_resource_limit(country, resource, config, effective_modifiers)
        if limit is not None:
            storage[resource] = limit.bounded
