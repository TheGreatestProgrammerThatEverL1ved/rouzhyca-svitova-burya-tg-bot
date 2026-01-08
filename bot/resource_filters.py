"""Resource helper utilities used across the admin flows."""

from __future__ import annotations

from typing import Any, Dict, List, MutableMapping

try:  # pragma: no cover - import fallback for direct execution
    from .models import BASE_RESOURCES
except ImportError:  # pragma: no cover - fallback for standalone usage
    from models import BASE_RESOURCES  # type: ignore[import-not-found]


def resource_list_for_country(snapshot: Dict[str, Dict], country: str) -> List[str]:
    info = snapshot.get("countries", {}).get(country, {})
    disabled = set(info.get("disabled_resources", []))
    resources = {name for name in info.get("resources", {}).keys() if name not in disabled}
    extra_resources = info.get("extra_resources", {})
    resources.update(name for name in extra_resources.keys() if name not in disabled)
    return sorted(resources)


def all_resource_names(snapshot: Dict[str, Dict]) -> List[str]:
    resources: set = set()
    for info in snapshot.get("countries", {}).values():
        disabled = set(info.get("disabled_resources", []))
        resources.update(name for name in info.get("resources", {}).keys() if name not in disabled)
        resources.update(name for name in info.get("extra_resources", {}).keys() if name not in disabled)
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
    resources = country_data.setdefault("resources", {})
    extra_resources = country_data.setdefault("extra_resources", {})
    is_extra = resource not in BASE_RESOURCES or resource in extra_resources
    if is_extra:
        if normalize:
            resources.pop(resource, None)
        return extra_resources
    if normalize:
        extra_resources.pop(resource, None)
    return resources


__all__ = [
    "resource_list_for_country",
    "all_resource_names",
    "shared_base_resources",
    "resource_storage_for_country",
]
