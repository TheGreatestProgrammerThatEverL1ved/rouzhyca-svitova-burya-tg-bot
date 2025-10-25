"""Core models for the Telegram strategy bot."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

TRADABLE_RESOURCES = ["money", "steel", "oil", "divisions", "ships"]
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
    modifiers: Dict[str, float] = field(default_factory=dict)
    players: List[int] = field(default_factory=list)
    disabled_resources: List[str] = field(default_factory=list)

    def all_resources(self, include_disabled: bool = False) -> Dict[str, int]:
        merged = {
            key: value
            for key, value in self.resources.items()
            if include_disabled or key not in self.disabled_resources
        }
        merged.update(self.extra_resources)
        return merged

    def describe(
        self,
        global_vars: Dict[str, int],
        resource_emojis: Optional[Dict[str, str]] = None,
    ) -> str:
        emoji_map = resource_emojis or {}

        def decorate(key: str) -> str:
            emoji = emoji_map.get(key, "✨" if key in self.extra_resources else "")
            label = key.replace("_", " ").title()
            return f"{emoji} {label}".strip()

        resource_lines = [
            f"{decorate(key)}: {value}"
            for key, value in self.all_resources().items()
        ]
        modifiers = ", ".join(f"{k}: x{v}" for k, v in self.modifiers.items()) or "None"
        globals_text = "\n".join(f"{k.replace('_', ' ').title()}: {v}" for k, v in global_vars.items())
        return (
            f"{self.flag} <b>{self.name}</b>\n\n"
            f"<b>Resources</b>:\n" + "\n".join(resource_lines) + "\n\n"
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
        players_lookup: Optional[Dict[int, str]] = None,
        resource_emojis: Optional[Dict[str, str]] = None,
        country_flags: Optional[Dict[str, str]] = None,
    ) -> str:
        players_lookup = players_lookup or {}
        resource_emojis = resource_emojis or {}
        country_flags = country_flags or {}

        def fmt(resources: Dict[str, int]) -> str:
            if not resources:
                return "Nothing"
            return "\n".join(
                f"{resource_emojis.get(name, '📦')} {name.replace('_', ' ').title()}: {amount}"
                for name, amount in resources.items()
            )

        separator = "=" * 24
        header = (
            f"Trade #{self.trade_id}\n"
            f"{country_flags.get(self.from_country, '')} {self.from_country}"
            f" ↔ {country_flags.get(self.to_country, '')} {self.to_country}\n"
            f"{separator}\n"
            f"{fmt(self.offer_from)}\n"
            f"{separator}\n"
            f"{fmt(self.offer_to)}"
        )

        signature_lines = []
        for country, players in self.signatures.items():
            player_text = "\n".join(
                f"{'✅' if signed else '❌'} {players_lookup.get(player_id, str(player_id))}"
                for player_id, signed in players.items()
            ) or "No players"
            signature_lines.append(f"{country} signatures:\n{player_text}")

        return f"{header}\n\n" + "\n\n".join(signature_lines)


__all__ = [
    "Country",
    "Player",
    "Trade",
    "TRADABLE_RESOURCES",
    "BASE_RESOURCES",
]
