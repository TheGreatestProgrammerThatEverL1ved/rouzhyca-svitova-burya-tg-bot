from __future__ import annotations

from typing import Any, Mapping, Protocol

from .resources import MILITARY_RESOURCES, apply_resource_change, regular_balance, is_reserved_pool_name
from .ownership import player_controls_country
from .country_flags import trade_access


class TradeState(Protocol):
    from_country: str
    to_country: str
    offer_from: dict[str, int]
    offer_to: dict[str, int]


def participating_signature_sides(state: Mapping[str, Any], trade: Any, user_id: int) -> tuple[str, ...]:
    return tuple(
        country for country in (trade.from_country, trade.to_country)
        if user_id in trade.signatures.get(country, {})
        and player_controls_country(state, user_id, country)
    )


def validate_trade(state: Mapping[str, Any], trade: TradeState) -> str | None:
    countries = state.get("countries", {})
    if trade.from_country == trade.to_country:
        return "invalid_countries"
    origin = countries.get(trade.from_country)
    target = countries.get(trade.to_country)
    if not origin or not target:
        return "missing_country"
    if not trade_access(origin) or not trade_access(target):
        return "trade_blocked"
    if not trade.offer_from and not trade.offer_to:
        return "no_resources_exchanged"
    for country, offer in ((origin, trade.offer_from), (target, trade.offer_to)):
        for resource, amount in offer.items():
            if (is_reserved_pool_name(resource)
                    or (resource not in country.get("resources", {})
                        and resource not in country.get("extra_resources", {}))):
                return "invalid_offers"
            if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
                return "invalid_offers"
            if regular_balance(country, resource) < amount:
                return "insufficient_resources"
    return None


def apply_trade(state: dict[str, Any], trade: TradeState) -> None:
    origin = state["countries"][trade.from_country]
    target = state["countries"][trade.to_country]
    if not trade_access(origin) or not trade_access(target):
        raise ValueError("trade_blocked")
    for resource, amount in trade.offer_from.items():
        _transfer(origin, target, resource, amount)
    for resource, amount in trade.offer_to.items():
        _transfer(target, origin, resource, amount)


def _transfer(origin: dict[str, Any], target: dict[str, Any], resource: str, amount: int) -> None:
    if resource in MILITARY_RESOURCES:
        origin["resources"][resource] -= amount
        target.setdefault("resources", {})[resource] = regular_balance(target, resource) + amount
    else:
        apply_resource_change(origin, resource, -amount)
        apply_resource_change(target, resource, amount)
