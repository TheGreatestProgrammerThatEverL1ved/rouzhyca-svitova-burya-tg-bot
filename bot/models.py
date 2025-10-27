"""Core models for the Telegram strategy bot."""
from __future__ import annotations

from dataclasses import dataclass, field
from html import escape
from typing import Dict, List, Optional

DEFAULT_TRADABLE_RESOURCES = [
    "money",
    "steel",
    "oil",
    "divisions",
    "ships",
]
DEFAULT_RESOURCE_EMOJIS = {
    "money": "💰",
    "steel": "🔩",
    "oil": "🛢️",
    "divisions": "🪖",
    "ships": "🚢",
}
BASE_RESOURCES = [
    "money",
    "happiness",
    "factories",
    "military_factories",
    "shipyards",
    "divisions",
    "ships",
    "steel",
    "oil",
]


@dataclass
class Country:
    name: str
    flag: str
    resources: Dict[str, int]
    extra_resources: Dict[str, int] = field(default_factory=dict)
    disabled_resources: List[str] = field(default_factory=list)
    modifiers: Dict[str, float] = field(default_factory=dict)
    players: List[int] = field(default_factory=list)

    def all_resources(self, *, include_disabled: bool = False) -> Dict[str, int]:
        disabled = set(self.disabled_resources)
        if include_disabled:
            base = dict(self.resources)
            extras = dict(self.extra_resources)
        else:
            base = {key: value for key, value in self.resources.items() if key not in disabled}
            extras = {
                key: value for key, value in self.extra_resources.items() if key not in disabled
            }
        base.update(extras)
        return base

    def describe(
        self,
        global_vars: Dict[str, int],
        *,
        resource_emojis: Optional[Dict[str, str]] = None,
    ) -> str:
        from .utils import format_resource_label  # local import to avoid circular dependency

        resource_lines = [
            f"{escape(format_resource_label(key, resource_emojis))}: {value}"
            for key, value in self.all_resources().items()
        ]
        disabled_entries = [
            f"{escape(format_resource_label(name, resource_emojis))} (<code>{escape(name)}</code>)"
            for name in sorted(self.disabled_resources)
        ]
        disabled_text = ", ".join(disabled_entries) if disabled_entries else "None"
        modifiers = ", ".join(f"{k}: x{v}" for k, v in self.modifiers.items()) or "None"
        globals_text = "\n".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in global_vars.items())
        return (
            f"{self.flag} <b>{self.name}</b>\n\n"
            f"<b>Resources</b>:\n" + "\n".join(resource_lines) + "\n\n"
            f"<b>Disabled Resources</b>: {disabled_text}\n\n"
            f"<b>Modifiers</b>: {modifiers}\n\n"
            f"<b>Global Variables</b>:\n{globals_text}"
        )


@dataclass
class Player:
    user_id: int
    country: Optional[str] = None


@dataclass
class Trade:
    trade_id: str
    from_country: str
    to_country: str
    offer_from: Dict[str, int]
    offer_to: Dict[str, int]
    signatures: Dict[str, Dict[int, bool]]
    created_at: float
    expires_at: float
    notifications: List[Dict[str, int]] = field(default_factory=list)

    def mark_signature(self, user_id: int, country: str, signed: bool) -> None:
        if country not in self.signatures:
            return
        if user_id not in self.signatures[country]:
            return
        self.signatures[country][user_id] = signed

    def is_fully_signed(self) -> bool:
        return all(all(status for status in players.values()) for players in self.signatures.values())

    def summary(
        self,
        *,
        country_flags: Optional[Dict[str, str]] = None,
        player_names: Optional[Dict[int, str]] = None,
        resource_emojis: Optional[Dict[str, str]] = None,
    ) -> str:
        from .utils import format_resource_label  # local import to avoid circular dependency

        country_flags = country_flags or {}
        player_names = player_names or {}
        emoji_map = (
            DEFAULT_RESOURCE_EMOJIS
            if not resource_emojis
            else {**DEFAULT_RESOURCE_EMOJIS, **resource_emojis}
        )

        def format_block(country: str, resources: Dict[str, int]) -> str:
            flag = country_flags.get(country, "🏳️")
            header = f"==== {flag} {country} ===="
            lines = [header, "➡️ Sends:"]
            if resources:
                for resource, amount in resources.items():
                    label = format_resource_label(resource, emoji_map)
                    lines.append(f"{label}: {amount}")
            else:
                lines.append("🚫 Nothing offered")
            return "\n".join(lines)

        offer_sections = [
            format_block(self.from_country, self.offer_from),
            format_block(self.to_country, self.offer_to),
        ]

        signature_lines: List[str] = []
        for country, players in self.signatures.items():
            flag = country_flags.get(country, "🏳️")
            entries = []
            for player_id, signed in players.items():
                name = player_names.get(player_id, str(player_id))
                status = "✅" if signed else "❌"
                entries.append(f"{status} {name}")
            if not entries:
                entries.append("No players")
            signature_lines.append(f"{flag} {country}: " + ", ".join(entries))

        header = (
            f"Trade #{self.trade_id}\n"
            f"{country_flags.get(self.from_country, '🏳️')} {self.from_country} ⇄ "
            f"{country_flags.get(self.to_country, '🏳️')} {self.to_country}"
        )

        body = "\n\n".join(offer_sections)
        signature_text = "\n".join(signature_lines)
        if signature_text:
            return f"{header}\n\n{body}\n\nSignatures:\n{signature_text}"
        return f"{header}\n\n{body}"


__all__ = [
    "Country",
    "Player",
    "Trade",
    "DEFAULT_TRADABLE_RESOURCES",
    "BASE_RESOURCES",
    "DEFAULT_RESOURCE_EMOJIS",
]
