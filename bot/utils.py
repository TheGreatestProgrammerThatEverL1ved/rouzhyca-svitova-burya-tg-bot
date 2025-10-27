"""Utility helpers for the Telegram strategy bot."""
from __future__ import annotations

import time
from typing import Any, Dict, Optional, Tuple

from models import BASE_RESOURCES, Country, Trade, DEFAULT_RESOURCE_EMOJIS


def _resolved_resource_emojis(
    resource_emojis: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    if not resource_emojis:
        return DEFAULT_RESOURCE_EMOJIS
    if all(key in resource_emojis for key in DEFAULT_RESOURCE_EMOJIS):
        return resource_emojis
    combined = dict(DEFAULT_RESOURCE_EMOJIS)
    combined.update(resource_emojis)
    return combined


def _humanize_resource_name(resource: str) -> str:
    normalized = resource.replace("_", " ").strip()
    if not normalized:
        return ""
    return normalized.title() if normalized.islower() else normalized


def format_resource_label(
    resource: str, resource_emojis: Optional[Dict[str, str]] = None
) -> str:
    emoji_map = _resolved_resource_emojis(resource_emojis)
    emoji = emoji_map.get(resource, "⚙️")
    label = _humanize_resource_name(resource)
    return f"{emoji} {label}".strip()


def build_country(data: Dict) -> Country:
    return Country(
        name=data["name"],
        flag=data.get("flag", ""),
        resources={key: int(data.get("resources", {}).get(key, 0)) for key in BASE_RESOURCES},
        extra_resources=data.get("extra_resources", {}),
        disabled_resources=list(data.get("disabled_resources", [])),
        modifiers=data.get("modifiers", {}),
        players=list(data.get("players", [])),
    )


def format_trade_offer(
    offer_from: Dict[str, int],
    offer_to: Dict[str, int],
    *,
    from_country: str,
    to_country: str,
    country_flags: Optional[Dict[str, str]] = None,
    resource_emojis: Optional[Dict[str, str]] = None,
) -> str:
    country_flags = country_flags or {}
    emoji_map = _resolved_resource_emojis(resource_emojis)

    def format_block(country: str, resources: Dict[str, int]) -> str:
        flag = country_flags.get(country, "🏳️")
        lines = [f"==== {flag} {country} ====", "➡️ Sends:"]
        if resources:
            for resource, amount in resources.items():
                label = format_resource_label(resource, emoji_map)
                lines.append(f"{label}: {amount}")
        else:
            lines.append("🚫 Nothing offered")
        return "\n".join(lines)

    return "\n\n".join(
        [
            format_block(from_country, offer_from),
            format_block(to_country, offer_to),
        ]
    )


def calculate_production(country: Country, rules: Dict[str, Any]) -> Tuple[int, int, int]:
    """Return (money_income, divisions_gain, ships_gain)."""

    income_multiplier = country.modifiers.get("income_multiplier", 1.0)
    base_money = float(country.resources.get("factories", 0) * 50 * income_multiplier)
    rule_entry = rules.get("double_money_on_full_happiness", {}) if rules else {}
    enabled = False
    multiplier = 2.0
    threshold = 100.0
    if isinstance(rule_entry, dict):
        enabled = bool(rule_entry.get("enabled", True))
        modifiers = rule_entry.get("modifiers", {})
        if isinstance(modifiers, dict):
            try:
                multiplier = float(modifiers.get("multiplier", multiplier))
            except (TypeError, ValueError):
                multiplier = 2.0
            try:
                threshold = float(modifiers.get("happiness_threshold", threshold))
            except (TypeError, ValueError):
                threshold = 100.0
    elif isinstance(rule_entry, bool):
        enabled = rule_entry
    happiness = float(country.resources.get("happiness", 0))
    money_income = base_money
    if enabled and happiness >= threshold:
        money_income = base_money * multiplier
    money_income = int(money_income)

    divisions_gain = int(country.resources.get("military_factories", 0) * 10)
    ships_gain = int(country.resources.get("shipyards", 0) * 10)
    return money_income, divisions_gain, ships_gain


def enforce_caps(country: Country, resource_caps: Dict[str, float]) -> None:
    """Enforce division and ship caps based on steel and oil availability."""

    ratio_divisions = float(resource_caps.get("divisions_per_steel", 1.0))
    ratio_ships = float(resource_caps.get("ships_per_oil", 1.0))
    division_cap = int(country.resources.get("steel", 0) * ratio_divisions * country.modifiers.get("division_cap_multiplier", 1.0))
    ship_cap = int(country.resources.get("oil", 0) * ratio_ships * country.modifiers.get("ship_cap_multiplier", 1.0))
    if country.resources.get("divisions", 0) > division_cap:
        country.resources["divisions"] = division_cap
    if country.resources.get("ships", 0) > ship_cap:
        country.resources["ships"] = ship_cap

    happiness = country.resources.get("happiness")
    if happiness is not None:
        if happiness < 0:
            country.resources["happiness"] = 0
        elif happiness > 100:
            country.resources["happiness"] = 100


def trade_from_record(record: Dict) -> Trade:
    return Trade(
        trade_id=record["trade_id"],
        from_country=record["from_country"],
        to_country=record["to_country"],
        offer_from=dict(record.get("offer_from", {})),
        offer_to=dict(record.get("offer_to", {})),
        signatures={country: {int(pid): bool(signed) for pid, signed in players.items()} for country, players in record.get("signatures", {}).items()},
        created_at=float(record.get("created_at", time.time())),
        expires_at=float(record.get("expires_at", time.time())),
        notifications=list(record.get("notifications", [])),
    )


def trade_to_record(trade: Trade) -> Dict:
    return {
        "trade_id": trade.trade_id,
        "from_country": trade.from_country,
        "to_country": trade.to_country,
        "offer_from": trade.offer_from,
        "offer_to": trade.offer_to,
        "signatures": {country: {str(pid): signed for pid, signed in players.items()} for country, players in trade.signatures.items()},
        "created_at": trade.created_at,
        "expires_at": trade.expires_at,
        "notifications": trade.notifications,
    }


def player_country(snapshot: Dict, user_id: int) -> Optional[str]:
    info = snapshot.get("players", {}).get(str(user_id))
    if not info:
        return None
    return info.get("country")


__all__ = [
    "build_country",
    "format_trade_offer",
    "format_resource_label",
    "calculate_production",
    "enforce_caps",
    "trade_from_record",
    "trade_to_record",
    "player_country",
]
