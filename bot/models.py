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

    def all_resources(self) -> Dict[str, int]:
        merged = dict(self.resources)
        merged.update(self.extra_resources)
        return merged

    def describe(self, global_vars: Dict[str, int]) -> str:
        resource_lines = [
            f"{key.replace('_', ' ').title()}: {value}"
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

    def summary(self) -> str:
        def fmt(resources: Dict[str, int]) -> str:
            if not resources:
                return "Nothing"
            return ", ".join(f"{amount} {name.replace('_', ' ')}" for name, amount in resources.items())

        signature_lines = []
        for country, players in self.signatures.items():
            player_text = ", ".join(
                f"{'✅' if signed else '❌'} {player_id}" for player_id, signed in players.items()
            )
            signature_lines.append(f"{country}: {player_text}")

        return (
            f"Trade #{self.trade_id}\n"
            f"{self.from_country} offers: {fmt(self.offer_from)}\n"
            f"{self.to_country} offers: {fmt(self.offer_to)}\n\n"
            + "\n".join(signature_lines)
        )


__all__ = [
    "Country",
    "Player",
    "Trade",
    "TRADABLE_RESOURCES",
    "BASE_RESOURCES",
]
