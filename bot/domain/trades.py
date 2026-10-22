from __future__ import annotations

import math
from typing import Any, Mapping, Protocol

from .resources import MILITARY_RESOURCES, apply_resource_change, regular_balance, is_reserved_pool_name
from .ownership import player_controls_country
from .country_flags import trade_access
from .completed_trades import TRADE_TYPES


class TradeState(Protocol):
    from_country: str
    to_country: str
    offer_from: dict[str, int]
    offer_to: dict[str, int]


def validate_peace_offer_terminals(state: Mapping[str, Any]) -> None:
    """Terminal identities cannot reappear in pending or completed trades."""
    records = state.get("terminated_peace_offers", {})
    if not isinstance(records, dict):
        raise ValueError("invalid peace offer terminals")
    for trade_id, entry in records.items():
        if (not isinstance(trade_id, str) or not trade_id or not isinstance(entry, dict)
                or entry.get("trade_id") != trade_id
                or entry.get("status") not in ("rejected", "withdrawn")
                or any(not isinstance(entry.get(key), str) or not entry[key]
                       for key in ("from_country", "to_country"))
                or entry["from_country"] == entry["to_country"]
                or type(entry.get("actor_user_id")) is not int or entry["actor_user_id"] <= 0
                or type(entry.get("terminated_at")) not in (int, float)
                or not math.isfinite(entry["terminated_at"])
                or any(trade_id in state.get(key, {}) for key in ("trades", "completed_trades"))):
            raise ValueError("invalid peace offer terminal")


def peace_offer_actions(state: Mapping[str, Any], trade: Any, user_id: int) -> tuple[str, ...]:
    if trade.trade_type != "peace":
        return ()
    return tuple(action for action, country in (
        ("reject", trade.to_country), ("withdraw", trade.from_country)
    ) if player_controls_country(state, user_id, country))


def valid_trade_offers(offer_from: Any, offer_to: Any, trade_type: str) -> bool:
    """Only explicit, valid mappings may represent a zero-resource peace."""
    return (
        isinstance(trade_type, str) and trade_type in TRADE_TYPES
        and isinstance(offer_from, dict) and isinstance(offer_to, dict)
        and (bool(offer_from or offer_to) or trade_type == "peace")
        and all(
            isinstance(resource, str) and bool(resource) and not is_reserved_pool_name(resource)
            and type(amount) is int and amount > 0
            for offer in (offer_from, offer_to) for resource, amount in offer.items()
        )
    )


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
    # Legacy resource-only callers omit the type; only explicit peace may be empty.
    trade_type = getattr(trade, "trade_type", "silent")
    if not isinstance(trade_type, str) or trade_type not in TRADE_TYPES:
        return "invalid_trade"
    if not isinstance(trade.offer_from, dict) or not isinstance(trade.offer_to, dict):
        return "invalid_offers"
    if not trade.offer_from and not trade.offer_to and trade_type != "peace":
        return "no_resources_exchanged"
    if not valid_trade_offers(trade.offer_from, trade.offer_to, trade_type):
        return "invalid_offers"
    for country, offer in ((origin, trade.offer_from), (target, trade.offer_to)):
        for resource, amount in offer.items():
            if (resource not in country.get("resources", {})
                    and resource not in country.get("extra_resources", {})):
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
