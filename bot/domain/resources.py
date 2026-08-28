from __future__ import annotations

from typing import Any, Mapping, MutableMapping

BASE_RESOURCES = [
    "money", "happiness", "factories", "military_factories", "shipyards",
    "divisions", "ships", "steel", "oil",
]


def resource_storage(
    country: MutableMapping[str, Any], resource: str, *, normalize: bool = True
) -> MutableMapping[str, int]:
    resources = country.setdefault("resources", {})
    extras = country.setdefault("extra_resources", {})
    if resource not in BASE_RESOURCES or resource in extras:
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
    storage = resource_storage(country, resource)
    updated = int(storage.get(resource, 0)) + int(change)
    storage[resource] = updated
    return updated
