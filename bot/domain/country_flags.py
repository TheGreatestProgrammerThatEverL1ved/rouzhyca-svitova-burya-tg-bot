"""Persisted country policy flags."""
from __future__ import annotations

from typing import Any, Mapping


def trade_access(country: Mapping[str, Any]) -> bool:
    value = country.get("can_trade", True)
    if type(value) is not bool:
        raise ValueError("can_trade must be a boolean")
    return value


def set_country_flag(country: dict[str, Any], flag: str, value: bool) -> None:
    if flag != "can_trade" or type(value) is not bool:
        raise ValueError("invalid country flag")
    trade_access(country)
    country[flag] = value
