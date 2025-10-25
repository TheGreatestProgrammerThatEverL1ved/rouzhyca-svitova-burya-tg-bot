"""Configuration loading for the Telegram strategy bot."""
from __future__ import annotations

from pathlib import Path
from typing import Dict, List, Optional

from pydantic import BaseModel, Field


CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"


class CountryModifiers(BaseModel):
    """Runtime multipliers applied to a country."""

    income_multiplier: float = 1.0
    division_cap_multiplier: float = 1.0
    ship_cap_multiplier: float = 1.0


class CountryConfig(BaseModel):
    """Configuration for a single country entry."""

    name: str
    flag: str
    resources: Dict[str, int]
    extra_resources: Dict[str, int] = Field(default_factory=dict)
    disabled_resources: List[str] = Field(default_factory=list)
    modifiers: Optional[CountryModifiers] = None


class BotConfig(BaseModel):
    """Top-level configuration model."""

    bot_token: str
    admins: List[int]
    trade_timeout_seconds: int = 300
    registration_password: Optional[str] = None
    rules: Dict[str, bool] = Field(default_factory=dict)
    resource_caps: Dict[str, float] = Field(default_factory=dict)
    default_country: Dict[str, int] = Field(default_factory=dict)
    default_modifiers: CountryModifiers = Field(default_factory=CountryModifiers)
    countries: List[CountryConfig] = Field(default_factory=list)
    global_variables: Dict[str, int] = Field(default_factory=dict)
    resource_emojis: Dict[str, str] = Field(default_factory=dict)
    purchase_prices: Dict[str, int] = Field(default_factory=dict)
    purchase_modifiers: Dict[str, float] = Field(default_factory=dict)


def load_config(path: Optional[Path] = None) -> BotConfig:
    """Load the bot configuration from JSON."""

    config_path = path or CONFIG_PATH
    data = config_path.read_text(encoding="utf-8")
    return BotConfig.parse_raw(data)


__all__ = ["BotConfig", "CountryConfig", "CountryModifiers", "load_config"]
