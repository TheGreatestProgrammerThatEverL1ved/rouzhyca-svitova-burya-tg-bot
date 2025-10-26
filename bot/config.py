"""Configuration loading for the Telegram strategy bot."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

from models import DEFAULT_TRADABLE_RESOURCES

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


class CountryModifiers(BaseModel):
    """Runtime multipliers applied to a country."""

    income_multiplier: float = 1.0
    division_cap_multiplier: float = 1.0
    ship_cap_multiplier: float = 1.0
    factory_cost_multiplier: float = 1.0
    military_factory_cost_multiplier: float = 1.0
    shipyard_cost_multiplier: float = 1.0


class PurchasePrices(BaseModel):
    """Base purchase costs for production buildings."""

    factories: int = 200
    military_factories: int = 250
    shipyards: int = 250

class PurchasePriceModifiers(BaseModel):
    """Global multipliers applied to purchase prices."""

    factories: float = 1.0
    military_factories: float = 1.0
    shipyards: float = 1.0


class CountryConfig(BaseModel):
    """Configuration for a single country entry."""

    name: str
    flag: str
    resources: Dict[str, int]
    extra_resources: Dict[str, int] = Field(default_factory=dict)
    disabled_resources: List[str] = Field(default_factory=list)
    modifiers: Optional[CountryModifiers] = None


class PlayerSeed(BaseModel):
    """Initial player data to populate the database with."""

    user_id: int
    name: Optional[str] = None
    country: Optional[str] = None


class BotConfig(BaseModel):
    """Top-level configuration model."""

    bot_token: str
    admins: List[int]
    registration_password: Optional[str] = None
    trade_timeout_seconds: int = 300
    rules: Dict[str, bool] = Field(default_factory=dict)
    resource_caps: Dict[str, float] = Field(default_factory=dict)
    default_country: Dict[str, int] = Field(default_factory=dict)
    default_modifiers: CountryModifiers = Field(default_factory=CountryModifiers)
    purchase_prices: PurchasePrices = Field(default_factory=PurchasePrices)
    purchase_price_modifiers: PurchasePriceModifiers = Field(
        default_factory=PurchasePriceModifiers
    )
    resource_emojis: Dict[str, str] = Field(default_factory=dict)
    tradable_resources: List[str] = Field(
        default_factory=lambda: list(DEFAULT_TRADABLE_RESOURCES)
    )
    countries: List[CountryConfig] = Field(default_factory=list)
    seed_countries: List[str] = Field(default_factory=list)
    seed_players: List[PlayerSeed] = Field(default_factory=list)
    seed_global_variables: Dict[str, int] = Field(default_factory=dict)


def load_config(path: Optional[Path] = None) -> BotConfig:
    """Load the bot configuration from JSON."""

    config_path = path or CONFIG_PATH
    data = config_path.read_text(encoding="utf-8")
    return BotConfig.parse_raw(data)


__all__ = [
    "BotConfig",
    "CountryConfig",
    "CountryModifiers",
    "PlayerSeed",
    "PurchasePrices",
    "PurchasePriceModifiers",
    "DEFAULT_TRADABLE_RESOURCES",
    "load_config",
]
