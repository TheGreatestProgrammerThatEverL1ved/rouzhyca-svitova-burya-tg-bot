from __future__ import annotations

from typing import Any, Mapping, MutableMapping

BASE_RESOURCES = [
    "money", "happiness", "factories", "military_factories", "shipyards",
    "divisions", "ships", "steel", "oil",
]
MILITARY_RESOURCE_ORDER = ("divisions", "ships")
MILITARY_RESOURCES = frozenset(MILITARY_RESOURCE_ORDER)
INFRASTRUCTURE_RESOURCES = frozenset({"factories", "military_factories", "shipyards"})


class ResourceBalanceError(ValueError):
    pass


def mandatory_loss_resource(resource: str, country: str, acting_country: str | None,
                            extra_resources: Mapping[str, Any]) -> bool:
    """Default zero floor for infrastructure and imposed foreign support losses."""
    return resource in INFRASTRUCTURE_RESOURCES or (
        acting_country is not None and country.casefold() != acting_country.casefold()
        and (resource == "happiness" or resource in extra_resources))


def repair_infrastructure(country: MutableMapping[str, Any]) -> bool:
    """Repair legacy/recovered losses without changing other resource balances."""
    changed = False
    for field in ("resources", "extra_resources"):
        values = country.get(field, {})
        for resource in INFRASTRUCTURE_RESOURCES & values.keys():
            if float(values[resource]) < 0:
                values[resource] = 0
                changed = True
    return changed


def validate_infrastructure(country: Mapping[str, Any]) -> None:
    for field in ("resources", "extra_resources"):
        for resource, value in country.get(field, {}).items():
            if resource in INFRASTRUCTURE_RESOURCES and float(value) < 0:
                raise ResourceBalanceError(f"negative infrastructure: {resource}")


def is_reserved_pool_name(resource: Any) -> bool:
    return (not isinstance(resource, str) or resource in {"cap_exempt", "cap_exempt_units"}
            or resource.startswith(("cap_exempt.", "cap_exempt_units.")))


def normalize_cap_exempt(raw: Any) -> dict[str, int]:
    if not isinstance(raw, Mapping) or set(raw) - MILITARY_RESOURCES:
        raise ValueError("invalid cap_exempt pool")
    result = {}
    for resource in MILITARY_RESOURCE_ORDER:
        value = raw.get(resource, 0)
        if type(value) is not int or value < 0:
            raise ValueError(f"invalid cap_exempt.{resource}")
        result[resource] = value
    return result


def validate_reserved_resource_names(country: Mapping[str, Any]) -> None:
    for field in ("resources", "extra_resources"):
        values = country.get(field, {})
        if isinstance(values, Mapping) and any(is_reserved_pool_name(name) for name in values):
            raise ValueError("cap-exempt pools cannot be ordinary resources")


def regular_balance(country: Mapping[str, Any], resource: str) -> int:
    if resource in MILITARY_RESOURCES:
        return int(country.get("resources", {}).get(resource, 0))
    return resource_value(country, resource)


def cap_exempt_balance(country: Mapping[str, Any], resource: str) -> int:
    if resource not in MILITARY_RESOURCES:
        raise ValueError(f"invalid cap-exempt resource: {resource}")
    value = country.get("cap_exempt", {}).get(resource, 0)
    if type(value) is not int or value < 0:
        raise ValueError(f"invalid cap_exempt.{resource}")
    return value


def total_military_strength(country: Mapping[str, Any], resource: str) -> int:
    return regular_balance(country, resource) + cap_exempt_balance(country, resource)


def set_resource_total(country: MutableMapping[str, Any], resource: str, total: int) -> None:
    if total < 0:
        raise ResourceBalanceError(f"negative resource: {resource}")
    if resource not in MILITARY_RESOURCES:
        resource_storage(country, resource)[resource] = total
        return
    exempt = min(cap_exempt_balance(country, resource), total)
    country.setdefault("resources", {})[resource] = total - exempt
    country.setdefault("cap_exempt", {})[resource] = exempt


def change_cap_exempt(country: MutableMapping[str, Any], resource: str,
                      value: int, *, set_value: bool = False) -> int:
    before = cap_exempt_balance(country, resource)
    after = value if set_value else before + value
    if after < 0:
        raise ResourceBalanceError(f"negative cap-exempt resource: {resource}")
    country.setdefault("cap_exempt", {})[resource] = after
    return after


def resource_storage(
    country: MutableMapping[str, Any], resource: str, *, normalize: bool = True
) -> MutableMapping[str, int]:
    if is_reserved_pool_name(resource):
        raise ValueError("cap-exempt pools are not ordinary resources")
    resources = country.setdefault("resources", {})
    extras = country.setdefault("extra_resources", {})
    if resource not in BASE_RESOURCES or (resource in extras and resource not in MILITARY_RESOURCES):
        if normalize:
            resources.pop(resource, None)
        return extras
    if normalize:
        extras.pop(resource, None)
    return resources


def resource_value(country: Mapping[str, Any], resource: str) -> int:
    for key in ("resources", "extra_resources"):
        values = country.get(key, {})
        if isinstance(values, Mapping) and resource in values:
            try:
                return int(values[resource])
            except (TypeError, ValueError):
                return 0
    return 0


def apply_resource_change(
    country: MutableMapping[str, Any], resource: str, change: int
) -> int:
    if resource in MILITARY_RESOURCES:
        regular = regular_balance(country, resource)
        if change >= 0:
            country.setdefault("resources", {})[resource] = regular + change
            return total_military_strength(country, resource)
        exempt = cap_exempt_balance(country, resource)
        if regular + exempt + change < 0:
            raise ResourceBalanceError(f"negative resource: {resource}")
        country.setdefault("resources", {})[resource] = max(0, regular + change)
        country.setdefault("cap_exempt", {})[resource] = exempt - max(0, -change - regular)
        return total_military_strength(country, resource)
    storage = resource_storage(country, resource)
    updated = int(storage.get(resource, 0)) + int(change)
    if resource in INFRASTRUCTURE_RESOURCES:
        updated = max(0, updated)
    storage[resource] = updated
    return updated
