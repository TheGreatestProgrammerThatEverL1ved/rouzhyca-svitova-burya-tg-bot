"""Core models for the Telegram strategy bot."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .domain.resources import BASE_RESOURCES, MILITARY_RESOURCES, is_reserved_pool_name

DEFAULT_TRADABLE_RESOURCES = [
    "money",
    "steel",
    "oil",
    "divisions",
    "ships",
]
@dataclass
class Deal:
    id: str
    label: str
    inputs: Dict[str, int]
    outputs: Dict[str, int]
    max_per_move: int
    revision: int = 1
    cap_exempt_outputs: Dict[str, int] = field(default_factory=dict)


@dataclass
class NationalSpirit:
    id: str
    name: str
    description: str
    modifiers: Dict[str, float] = field(default_factory=dict)
    manual_action: Dict[str, str] = field(default_factory=dict)


@dataclass
class Country:
    name: str
    flag: str
    resources: Dict[str, int]
    national_goal: str = ""
    description: str = ""
    extra_resources: Dict[str, int] = field(default_factory=dict)
    disabled_resources: List[str] = field(default_factory=list)
    modifiers: Dict[str, float] = field(default_factory=dict)
    players: List[int] = field(default_factory=list)
    deals: List[Deal] = field(default_factory=list)
    active_spirits: List[NationalSpirit] = field(default_factory=list)
    cap_exempt: Dict[str, int] = field(default_factory=lambda: {"divisions": 0, "ships": 0})
    can_trade: bool = True
    resource_caps: Dict[str, Dict[str, int]] = field(default_factory=dict)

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
        base.update({key: value for key, value in extras.items()
                     if key not in MILITARY_RESOURCES and not is_reserved_pool_name(key)})
        return base

@dataclass
class Player:
    user_id: int
    countries: List[str] = field(default_factory=list)
    registered: bool = True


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
    trade_type: str = "silent"
    notifications: List[Dict[str, int]] = field(default_factory=list)
    broadcasted_at: Optional[float] = None

    def has_valid_electorate(self) -> bool:
        if self.from_country == self.to_country:
            return False
        if not isinstance(self.signatures, dict) or set(self.signatures) != {self.from_country, self.to_country}:
            return False
        return all(
            isinstance(players, dict)
            and bool(players)
            and all(isinstance(player_id, int) and not isinstance(player_id, bool)
                    and isinstance(signed, bool)
                    for player_id, signed in players.items())
            for players in self.signatures.values()
        )

    def is_fully_signed(self) -> bool:
        return self.has_valid_electorate() and all(
            all(players.values()) for players in self.signatures.values()
        )

__all__ = [
    "Country",
    "NationalSpirit",
    "Player",
    "Trade",
    "DEFAULT_TRADABLE_RESOURCES",
    "BASE_RESOURCES",
]
