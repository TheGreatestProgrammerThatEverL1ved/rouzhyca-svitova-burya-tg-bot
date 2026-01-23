"""Utility helpers for the Telegram strategy bot."""
from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Dict, Mapping, Optional, Tuple

from .models import BASE_RESOURCES, Country, Deal, Trade
from .i18n import Translator

if TYPE_CHECKING:  # pragma: no cover - typing only
    from .i18n import I18nManager


def _resolved_resource_emojis(
    resource_emojis: Optional[Dict[str, str]] = None,
) -> Dict[str, str]:
    return dict(resource_emojis or {})


def _humanize_resource_name(resource: str) -> str:
    normalized = resource.replace("_", " ").strip()
    if not normalized:
        return ""
    return normalized.title() if normalized.islower() else normalized


def format_resource_label(
    resource: str,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    translator: Optional[Translator] = None,
    i18n: Optional["I18nManager"] = None,
    language: Optional[str] = None,
) -> str:
    emoji_map = _resolved_resource_emojis(resource_emojis)
    emoji = emoji_map.get(resource)

    if translator is None and i18n is not None:
        translator = i18n.get_translator(language)

    if not emoji and translator:
        translated = translator("resource_emojis", resource)
        if translated and translated != resource:
            emoji = translated
    if not emoji:
        emoji = "⚙️"

    label = ""
    if translator:
        translated = translator("resources", resource)
        if translated and translated != resource:
            label = translated

    if not label:
        label = _humanize_resource_name(resource)

    return f"{emoji} {label}".strip()


_DEFAULT_TRADE_BLOCK_TEMPLATES: Dict[str, str] = {
    "section_header": "==== {flag} {country} ====",
    "sends_header": "➡️ {sends_label}:",
    "sends_label": "Sends",
    "resource_line": "{label}: {amount}",
    "nothing": "🚫 Nothing offered",
}


def _format_trade_block(
    country: str,
    resources: Mapping[str, int],
    *,
    country_flags: Optional[Mapping[str, str]] = None,
    resource_emojis: Optional[Dict[str, str]] = None,
    templates: Optional[Mapping[str, str]] = None,
    translator: Optional[Translator] = None,
) -> str:
    """Return a formatted trade section for *country* and *resources*.

    The ``templates`` mapping allows localization by overriding individual
    snippets. Supported keys are ``section_header``, ``sends_header``,
    ``sends_label``, ``resource_line``, and ``nothing``. Alternatively a
    ``translator`` can be provided (for example from :class:`I18nManager`) to
    fetch localized templates while preserving the English fallbacks.
    """

    resolved_templates = dict(_DEFAULT_TRADE_BLOCK_TEMPLATES)
    if translator:
        for key in resolved_templates:
            translated = translator("trade_templates", key)
            if translated != key:
                resolved_templates[key] = translated
    if templates:
        resolved_templates.update(templates)

    flag_lookup = country_flags or {}
    flag = flag_lookup.get(country, "🏳️")
    emoji_map = _resolved_resource_emojis(resource_emojis)

    context = {"flag": flag, "country": country, "sends_label": resolved_templates["sends_label"]}
    lines = [
        resolved_templates["section_header"].format_map(context),
        resolved_templates["sends_header"].format_map(context),
    ]

    if resources:
        for resource, amount in resources.items():
            label = format_resource_label(resource, emoji_map, translator=translator)
            resource_context = {
                **context,
                "label": label,
                "amount": amount,
                "resource_key": resource,
            }
            lines.append(resolved_templates["resource_line"].format_map(resource_context))
    else:
        lines.append(resolved_templates["nothing"].format_map(context))

    return "\n".join(lines)


def build_country(data: Dict) -> Country:
    deals: list[Deal] = []
    for entry in data.get("deals", []) or []:
        if not isinstance(entry, dict):
            continue
        deal_id = str(entry.get("id", "")).strip()
        label = str(entry.get("label", "")).strip()
        resource = str(entry.get("resource", "")).strip()
        if not deal_id or not label or not resource:
            continue
        try:
            price_per_unit = int(entry.get("price_per_unit", 0))
        except (TypeError, ValueError):
            price_per_unit = 0
        try:
            max_per_move = int(entry.get("max_per_move", 0))
        except (TypeError, ValueError):
            max_per_move = 0
        deals.append(
            Deal(
                id=deal_id,
                label=label,
                resource=resource,
                price_per_unit=price_per_unit,
                max_per_move=max_per_move,
            )
        )
    return Country(
        name=data["name"],
        flag=data.get("flag", ""),
        resources={key: int(data.get("resources", {}).get(key, 0)) for key in BASE_RESOURCES},
        national_goal=data.get("national_goal", ""),
        description=data.get("description", ""),
        extra_resources=data.get("extra_resources", {}),
        disabled_resources=list(data.get("disabled_resources", [])),
        modifiers=data.get("modifiers", {}),
        players=list(data.get("players", [])),
        deals=deals,
    )


def format_trade_offer(
    offer_from: Dict[str, int],
    offer_to: Dict[str, int],
    *,
    from_country: str,
    to_country: str,
    country_flags: Optional[Dict[str, str]] = None,
    resource_emojis: Optional[Dict[str, str]] = None,
    translator: Optional[Translator] = None,
) -> str:
    country_flags = country_flags or {}

    return "\n\n".join(
        [
            _format_trade_block(
                from_country,
                offer_from,
                country_flags=country_flags,
                resource_emojis=resource_emojis,
                translator=translator,
            ),
            _format_trade_block(
                to_country,
                offer_to,
                country_flags=country_flags,
                resource_emojis=resource_emojis,
                translator=translator,
            ),
        ]
    )


def calculate_production(country: Country, rules: Dict[str, Any]) -> Tuple[int, int, int]:
    """Return (money_income, divisions_gain, ships_gain)."""

    disabled = set(country.disabled_resources)
    production_multiplier = country.modifiers.get(
        "factory_production", country.modifiers.get("income_multiplier", 1.0)
    )
    factories = 0 if "factories" in disabled else country.resources.get("factories", 0)
    base_money = float(factories * 50 * production_multiplier)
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

    military_factory_multiplier = float(
        country.modifiers.get("military_factory_production", 1.0)
    )
    shipyard_multiplier = float(country.modifiers.get("shipyard_production", 1.0))
    military_factories = (
        0 if "military_factories" in disabled else country.resources.get("military_factories", 0)
    )
    shipyards = 0 if "shipyards" in disabled else country.resources.get("shipyards", 0)
    divisions_gain = int(military_factories * 10 * military_factory_multiplier)
    ships_gain = int(shipyards * 10 * shipyard_multiplier)
    return money_income, divisions_gain, ships_gain


_CAP_MULTIPLIER_KEYS = {
    "divisions": "division_cap_multiplier",
    "ships": "ship_cap_multiplier",
}


def _coerce_int(value: Any) -> Optional[int]:
    if value is None or value == "":
        return None
    try:
        return int(float(value))
    except (TypeError, ValueError):
        return None


def _coerce_float(value: Any) -> Optional[float]:
    if value is None or value == "":
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def enforce_caps(country: Country, resource_caps: Mapping[str, Any]) -> None:
    """Apply configured resource caps to *country*."""

    if not resource_caps:
        return

    modifiers = country.modifiers or {}
    for resource, config in resource_caps.items():
        if not isinstance(config, Mapping):
            continue
        current_raw = country.resources.get(resource)
        if current_raw is None:
            continue
        try:
            current_value = int(current_raw)
        except (TypeError, ValueError):
            continue

        min_value = _coerce_int(config.get("min"))
        max_value = _coerce_int(config.get("max"))

        per_resource = config.get("per_resource") if isinstance(config, Mapping) else None
        dynamic_limits: list[int] = []
        if isinstance(per_resource, Mapping):
            for base_resource, ratio_value in per_resource.items():
                ratio = _coerce_float(ratio_value)
                if ratio is None:
                    continue
                base_amount_raw = country.resources.get(base_resource, 0)
                try:
                    base_amount = float(base_amount_raw)
                except (TypeError, ValueError):
                    base_amount = 0.0
                limit = max(0.0, base_amount * ratio)
                multiplier_key = _CAP_MULTIPLIER_KEYS.get(resource)
                if multiplier_key:
                    mult_value = _coerce_float(modifiers.get(multiplier_key))
                    if mult_value is not None:
                        limit *= mult_value
                dynamic_limits.append(int(limit))

        dynamic_max: Optional[int] = None
        if dynamic_limits:
            dynamic_max = min(dynamic_limits)

        final_max: Optional[int] = max_value
        if dynamic_max is not None:
            final_max = dynamic_max if final_max is None else min(final_max, dynamic_max)

        updated = current_value
        if min_value is not None and updated < min_value:
            updated = min_value
        if final_max is not None and updated > final_max:
            updated = final_max

        if updated != current_value:
            country.resources[resource] = updated


def trade_from_record(record: Dict) -> Trade:
    broadcasted_at = record.get("broadcasted_at")
    if broadcasted_at is not None:
        try:
            broadcasted_at = float(broadcasted_at)
        except (TypeError, ValueError):
            broadcasted_at = None
    return Trade(
        trade_id=record["trade_id"],
        from_country=record["from_country"],
        to_country=record["to_country"],
        offer_from=dict(record.get("offer_from", {})),
        offer_to=dict(record.get("offer_to", {})),
        signatures={country: {int(pid): bool(signed) for pid, signed in players.items()} for country, players in record.get("signatures", {}).items()},
        created_at=float(record.get("created_at", time.time())),
        expires_at=float(record.get("expires_at", time.time())),
        trade_type=str(record.get("trade_type", "silent") or "silent"),
        notifications=list(record.get("notifications", [])),
        broadcasted_at=broadcasted_at,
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
        "trade_type": trade.trade_type,
        "notifications": trade.notifications,
        "broadcasted_at": trade.broadcasted_at,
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
