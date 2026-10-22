"""Utility helpers for the Telegram strategy bot."""
from __future__ import annotations

from .campaign_localization import campaign_text

import time
from html import escape
from typing import Any, Dict, Mapping, Optional, Tuple

from .models import BASE_RESOURCES, Country, Deal, NationalSpirit, Trade
from .i18n import I18nManager, Translator
from .domain.economy import calculate_production as _calculate_production
from .domain.economy import enforce_caps as _enforce_caps
from .domain.ownership import (
    player_countries,
)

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
    i18n: Optional[I18nManager] = None,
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
    html_escape: bool = False,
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

    safe = escape if html_escape else str
    context = {"flag": safe(flag), "country": safe(campaign_text(country, translator)), "sends_label": resolved_templates["sends_label"]}
    lines = [
        resolved_templates["section_header"].format_map(context),
        resolved_templates["sends_header"].format_map(context),
    ]

    if resources:
        for resource, amount in resources.items():
            label = format_resource_label(resource, emoji_map, translator=translator)
            resource_context = {
                **context,
                "label": safe(label),
                "amount": amount,
                "resource_key": safe(resource),
            }
            lines.append(resolved_templates["resource_line"].format_map(resource_context))
    else:
        lines.append(resolved_templates["nothing"].format_map(context))

    return "\n".join(lines)


def build_country(data: Dict, *, active_spirits: list[dict] | None = None) -> Country:
    from .domain.deals import normalize_deal

    deals: list[Deal] = []
    for entry in data.get("deals", []) or []:
        if not isinstance(entry, dict):
            continue
        try:
            parsed = normalize_deal(entry)
        except ValueError:
            continue
        deals.append(Deal(**parsed))
    return Country(
        name=data["name"],
        flag=data.get("flag", ""),
        resources={key: int(data.get("resources", {}).get(key, 0)) for key in BASE_RESOURCES},
        cap_exempt={key: int(data.get("cap_exempt", {}).get(key, 0)) for key in ("divisions", "ships")},
        can_trade=data.get("can_trade", True),
        resource_caps=data.get("resource_caps", {}),
        national_goal=data.get("national_goal", ""),
        description=data.get("description", ""),
        extra_resources=data.get("extra_resources", {}),
        disabled_resources=list(data.get("disabled_resources", [])),
        modifiers=data.get("modifiers", {}),
        players=list(data.get("players", [])),
        deals=deals,
        active_spirits=[NationalSpirit(
            id=entry["id"], name=entry["name"], description=entry["description"],
            modifiers=entry["modifiers"], manual_action=entry.get("manual_action", {}),
        ) for entry in (active_spirits or [])],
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
    html_escape: bool = False,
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
                html_escape=html_escape,
            ),
            _format_trade_block(
                to_country,
                offer_to,
                country_flags=country_flags,
                resource_emojis=resource_emojis,
                translator=translator,
                html_escape=html_escape,
            ),
        ]
    )


def calculate_production(country: Country) -> Tuple[int, int, int]:
    return _calculate_production(country)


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


def enforce_caps(
    country: Country,
    resource_caps: Mapping[str, Any],
    modifiers: Optional[Mapping[str, Any]] = None,
) -> None:
    _enforce_caps(country.__dict__, resource_caps, modifiers)


def trade_from_record(record: Dict) -> Trade:
    # Identity-only legacy reads stay empty/invalid; an actual offer needs both objects.
    if record.get("trade_type") == "peace" or any(key in record for key in ("offer_from", "offer_to")):
        if any(not isinstance(record.get(key), dict) for key in ("offer_from", "offer_to")):
            raise ValueError("invalid_offers")
    broadcasted_at = record.get("broadcasted_at")
    if broadcasted_at is not None:
        try:
            broadcasted_at = float(broadcasted_at)
        except (TypeError, ValueError):
            broadcasted_at = None
    signatures = {}
    raw_signatures = record.get("signatures", {})
    if isinstance(raw_signatures, Mapping):
        for country, players in raw_signatures.items():
            if not isinstance(players, Mapping):
                signatures[country] = {}
                continue
            entries = {}
            for player_id, signed in players.items():
                try:
                    player_id = int(player_id)
                except (TypeError, ValueError):
                    pass
                entries[player_id] = signed
            signatures[country] = entries
    return Trade(
        trade_id=record["trade_id"],
        from_country=record["from_country"],
        to_country=record["to_country"],
        offer_from=dict(record.get("offer_from", {})),
        offer_to=dict(record.get("offer_to", {})),
        signatures=signatures,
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


__all__ = [
    "build_country",
    "format_trade_offer",
    "format_resource_label",
    "calculate_production",
    "enforce_caps",
    "trade_from_record",
    "trade_to_record",
    "player_countries",
]
