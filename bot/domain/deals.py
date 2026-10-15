"""Fixed, quantity-scaled internal exchanges."""
from __future__ import annotations

from typing import Any, Mapping

from .resources import MILITARY_RESOURCES, is_reserved_pool_name


def _integer(value: Any, *, positive: bool = False) -> int:
    if type(value) is int:
        result = value
    elif isinstance(value, str) and value.strip().isascii() and value.strip().isdecimal():
        result = int(value.strip())
    else:
        raise ValueError("deal amount must be an integer")
    if result < (1 if positive else 0):
        raise ValueError("deal amount out of range")
    return result


def normalize_deal(raw: Mapping[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ValueError("invalid deal")
    deal_id = raw.get("id")
    label = raw.get("label", "")
    if not isinstance(deal_id, str) or not deal_id.strip() or not isinstance(label, str):
        raise ValueError("invalid deal identity")
    if "inputs" in raw or "outputs" in raw or "cap_exempt_outputs" in raw:
        if "resource" in raw or "price_per_unit" in raw:
            raise ValueError("mixed deal formats")
        inputs, outputs = raw.get("inputs"), raw.get("outputs", {})
    else:
        resource = raw.get("resource")
        if not isinstance(resource, str) or not resource or resource != resource.strip():
            raise ValueError("invalid deal resource")
        inputs = {"money": _integer(raw.get("price_per_unit"), positive=True)}
        outputs = {resource: 1}

    def bundle(value: Any, *, allow_empty: bool = False, exempt: bool = False) -> dict[str, int]:
        if not isinstance(value, Mapping) or (not value and not allow_empty):
            raise ValueError("empty deal bundle")
        result = {}
        for resource, amount in value.items():
            if (not isinstance(resource, str) or not resource or resource != resource.strip()
                    or is_reserved_pool_name(resource)
                    or (exempt and resource not in MILITARY_RESOURCES)):
                raise ValueError("invalid deal resource")
            if type(amount) is not int or amount <= 0:
                raise ValueError("deal bundle amounts must be positive integers")
            result[resource] = amount
        return result

    exempt_outputs = bundle(raw.get("cap_exempt_outputs", {}), allow_empty=True, exempt=True)
    regular_outputs = bundle(outputs, allow_empty=bool(exempt_outputs))
    return {
        "id": deal_id.strip(), "label": label.strip(),
        "inputs": bundle(inputs), "outputs": regular_outputs,
        **({"cap_exempt_outputs": exempt_outputs} if exempt_outputs else {}),
        "max_per_move": _integer(raw.get("max_per_move", 0)),
        "revision": _integer(raw.get("revision", 1), positive=True),
    }
