"""Resource helper utilities used across the admin flows."""

from __future__ import annotations

from typing import Any, Dict, List, MutableMapping

from .domain.resources import resource_storage, is_reserved_pool_name

try:  # pragma: no cover - import fallback for direct execution
    from .models import BASE_RESOURCES
except ImportError:  # pragma: no cover - fallback for standalone usage
    from models import BASE_RESOURCES  # type: ignore[import-not-found]


def resource_list_for_country(snapshot: Dict[str, Dict], country: str) -> List[str]:
    info = snapshot.get("countries", {}).get(country, {})
    disabled = set(info.get("disabled_resources", []))
    resources = {name for name in info.get("resources", {}).keys()
                 if name not in disabled and not is_reserved_pool_name(name)}
    extra_resources = info.get("extra_resources", {})
    resources.update(name for name in extra_resources.keys() if name not in disabled and not is_reserved_pool_name(name))
    return sorted(resources)


def all_resource_names(snapshot: Dict[str, Dict]) -> List[str]:
    resources: set = set()
    for info in snapshot.get("countries", {}).values():
        disabled = set(info.get("disabled_resources", []))
        resources.update(name for name in info.get("resources", {}).keys()
                         if name not in disabled and not is_reserved_pool_name(name))
        resources.update(name for name in info.get("extra_resources", {}).keys() if name not in disabled and not is_reserved_pool_name(name))
    return sorted(resources)


def shared_base_resources(snapshot: Dict[str, Dict]) -> List[str]:
    countries = list(snapshot.get("countries", {}).values())
    if not countries:
        return sorted(BASE_RESOURCES)

    allowed = set(BASE_RESOURCES)
    for info in countries:
        disabled = set(info.get("disabled_resources", []))
        present = set(info.get("resources", {}).keys())
        allowed &= {
            resource
            for resource in BASE_RESOURCES
            if resource not in disabled and resource in present
        }
        if not allowed:
            break
    return sorted(allowed)


def resource_storage_for_country(
    country_data: Dict[str, Any],
    resource: str,
    *,
    normalize: bool = True,
) -> MutableMapping[str, int]:
    return resource_storage(country_data, resource, normalize=normalize)


__all__ = [
    "resource_list_for_country",
    "all_resource_names",
    "shared_base_resources",
    "resource_storage_for_country",
]
