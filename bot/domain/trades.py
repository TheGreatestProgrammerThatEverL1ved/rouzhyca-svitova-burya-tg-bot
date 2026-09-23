from __future__ import annotations

from typing import Any, Mapping, Protocol

from .resources import apply_resource_change, resource_value
from .ownership import player_controls_country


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
    if not trade.offer_from and not trade.offer_to:
        return "no_resources_exchanged"
    for country, offer in ((origin, trade.offer_from), (target, trade.offer_to)):
        for resource, amount in offer.items():
            if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
                return "invalid_offers"
            if resource_value(country, resource) < amount:
                return "insufficient_resources"
    return None


def apply_trade(state: dict[str, Any], trade: TradeState) -> None:
    origin = state["countries"][trade.from_country]
    target = state["countries"][trade.to_country]
    for resource, amount in trade.offer_from.items():
        apply_resource_change(origin, resource, -amount)
        apply_resource_change(target, resource, amount)
    for resource, amount in trade.offer_to.items():
        apply_resource_change(target, resource, -amount)
        apply_resource_change(origin, resource, amount)
