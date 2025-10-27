"""Configuration loading for the Telegram strategy bot."""
from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field, ValidationError, validator

from models import DEFAULT_TRADABLE_RESOURCES

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"
LOGGER = logging.getLogger(__name__)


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


class RuleConfig(BaseModel):
    """Configuration for a single global rule."""

    enabled: bool = True
    modifiers: Dict[str, Any] = Field(default_factory=dict)


class BotConfig(BaseModel):
    """Top-level configuration model."""

    bot_token: str
    admins: List[int]
    registration_password: Optional[str] = None
    trade_timeout_seconds: int = 300
    rules: Dict[str, RuleConfig] = Field(default_factory=dict)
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

    @validator("rules", pre=True, allow_reuse=True)
    def _coerce_rules(
        cls, value: Optional[Dict[str, Any]]
    ) -> Dict[str, Dict[str, Any]]:
        if not value:
            return {}
        normalized: Dict[str, Dict[str, Any]] = {}
        if not isinstance(value, dict):
            raise ValueError("rules must be a mapping of rule names to configuration")
        for name, entry in value.items():
            if isinstance(entry, RuleConfig):
                normalized[name] = entry.dict()
                continue
            if isinstance(entry, dict):
                enabled = bool(entry.get("enabled", True))
                modifiers = entry.get("modifiers", {})
                if not isinstance(modifiers, dict):
                    modifiers = {}
                normalized[name] = {"enabled": enabled, "modifiers": modifiers}
                continue
            if isinstance(entry, bool):
                normalized[name] = {"enabled": bool(entry), "modifiers": {}}
                continue
            raise ValueError(f"Invalid rule configuration for '{name}'")
        return normalized


_DEFAULT_COUNTRY_RESOURCES = {
    "money": 1000,
    "happiness": 85,
    "factories": 5,
    "military_factories": 2,
    "shipyards": 1,
    "divisions": 10,
    "ships": 2,
    "steel": 20,
    "oil": 10,
}

_DEFAULT_MODIFIERS = {
    "income_multiplier": 1.0,
    "division_cap_multiplier": 1.0,
    "ship_cap_multiplier": 1.0,
    "factory_cost_multiplier": 1.0,
    "military_factory_cost_multiplier": 1.0,
    "shipyard_cost_multiplier": 1.0,
}

DEFAULT_CONFIG = {
    "bot_token": "REPLACE_WITH_TELEGRAM_BOT_TOKEN",
    "admins": [],
    "registration_password": None,
    "trade_timeout_seconds": 300,
    "rules": {
        "double_money_on_full_happiness": {
            "enabled": True,
            "modifiers": {"multiplier": 2.0, "happiness_threshold": 100},
        }
    },
    "resource_caps": {"divisions_per_steel": 1.0, "ships_per_oil": 1.0},
    "resource_emojis": {
        "money": "💰",
        "steel": "🔩",
        "oil": "🛢️",
        "divisions": "🪖",
        "ships": "🚢",
        "factories": "🏦",
        "happiness": "😊",
        "military_factories": "🏭",
        "shipyards": "⚓️",
    },
    "tradable_resources": list(DEFAULT_TRADABLE_RESOURCES),
    "default_country": dict(_DEFAULT_COUNTRY_RESOURCES),
    "default_modifiers": dict(_DEFAULT_MODIFIERS),
    "purchase_prices": {
        "factories": 200,
        "military_factories": 250,
        "shipyards": 250,
    },
    "purchase_price_modifiers": {
        "factories": 1.0,
        "military_factories": 1.0,
        "shipyards": 1.0,
    },
    "countries": [
        {
            "name": "Template Nation",
            "flag": "🏳️",
            "resources": dict(_DEFAULT_COUNTRY_RESOURCES),
            "extra_resources": {},
            "disabled_resources": [],
            "modifiers": None,
        }
    ],
    "seed_countries": [],
    "seed_players": [],
    "seed_global_variables": {"tension": 0},
}


def load_config(path: Optional[Path] = None) -> BotConfig:
    """Load the bot configuration from JSON."""

    config_path = path or CONFIG_PATH

    if config_path.exists():
        try:
            data = config_path.read_text(encoding="utf-8")
            return BotConfig.parse_raw(data)
        except json.JSONDecodeError:
            LOGGER.warning(
                "Invalid JSON in config file %s. Recreating with default configuration.",
                config_path,
            )
        except ValidationError as exc:
            LOGGER.warning(
                "Config file %s has invalid structure. Recreating with default configuration: %s",
                config_path,
                exc,
            )
        except OSError as exc:
            LOGGER.warning(
                "Failed to read config file %s (%s). Recreating with default configuration.",
                config_path,
                exc,
            )
    else:
        LOGGER.warning(
            "Config file %s not found. Creating default configuration.", config_path
        )

    default_payload = json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            json.dumps(default_payload, indent=2, ensure_ascii=False), encoding="utf-8"
        )
    except OSError as exc:
        LOGGER.warning("Failed to write default config file %s (%s).", config_path, exc)

    return BotConfig(**default_payload)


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
