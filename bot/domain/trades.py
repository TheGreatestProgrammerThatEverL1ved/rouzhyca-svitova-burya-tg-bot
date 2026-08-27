from __future__ import annotations

from typing import Any, Mapping, Protocol


class TradeState(Protocol):
    from_country: str
    to_country: str
    offer_from: dict[str, int]
    offer_to: dict[str, int]


def validate_trade(state: Mapping[str, Any], trade: TradeState) -> str | None:
    countries = state.get("countries", {})
    origin = countries.get(trade.from_country)
    target = countries.get(trade.to_country)
    if not origin or not target:
        return "missing_country"
    if not trade.offer_from and not trade.offer_to:
        return "no_resources_exchanged"
    for country, offer in ((origin, trade.offer_from), (target, trade.offer_to)):
        resources = country.get("resources", {})
        for resource, amount in offer.items():
            if resources.get(resource, 0) < amount:
                return "insufficient_resources"
    return None


def apply_trade(state: dict[str, Any], trade: TradeState) -> None:
    origin = state["countries"][trade.from_country]["resources"]
    target = state["countries"][trade.to_country]["resources"]
    for resource, amount in trade.offer_from.items():
        origin[resource] = origin.get(resource, 0) - amount
        target[resource] = target.get(resource, 0) + amount
    for resource, amount in trade.offer_to.items():
        target[resource] = target.get(resource, 0) - amount
        origin[resource] = origin.get(resource, 0) + amount
