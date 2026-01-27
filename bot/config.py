"""Configuration loading for the Telegram strategy bot."""
from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field, ValidationError, root_validator, validator

from .models import DEFAULT_TRADABLE_RESOURCES

CONFIG_PATH = Path(__file__).resolve().parent.parent / "config.json"
LOGGER = logging.getLogger(__name__)


class CountryModifiers(BaseModel):
    """Runtime multipliers applied to a country."""

    factory_production: float = 1.0
    military_factory_production: float = 1.0
    shipyard_production: float = 1.0
    division_cap_multiplier: float = 1.0
    ship_cap_multiplier: float = 1.0
    factory_cost_multiplier: float = 1.0
    military_factory_cost_multiplier: float = 1.0
    shipyard_cost_multiplier: float = 1.0

    @root_validator(pre=True)
    def _alias_income_multiplier(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values
        if "factory_production" not in values and "income_multiplier" in values:
            values = dict(values)
            values["factory_production"] = values["income_multiplier"]
        return values


class PurchasePrices(BaseModel):
    """Base purchase costs for production buildings."""

    factories: int = 200
    military_factories: int = 250
    shipyards: int = 250


class DealConfig(BaseModel):
    """Configuration for a single country deal entry."""

    id: str
    label: str
    resource: str
    price_per_unit: int
    max_per_move: int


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
    description: str = ""
    extra_resources: Dict[str, int] = Field(default_factory=dict)
    disabled_resources: List[str] = Field(default_factory=list)
    modifiers: Optional[CountryModifiers] = None
    deals: List[DealConfig] = Field(default_factory=list)


class PlayerSeed(BaseModel):
    """Initial player data to populate the database with."""

    user_id: int
    name: Optional[str] = None
    country: Optional[str] = None


class RuleConfig(BaseModel):
    """Configuration for a single global rule."""

    enabled: bool = True
    modifiers: Dict[str, Any] = Field(default_factory=dict)


class ResourceCapConfig(BaseModel):
    """Resource cap definition supporting static and dynamic limits."""

    min: Optional[int] = None
    max: Optional[int] = None
    per_resource: Dict[str, float] = Field(default_factory=dict)

    @validator("min", "max", pre=True, allow_reuse=True)
    def _coerce_int(cls, value: Any) -> Optional[int]:
        if value is None or value == "":
            return None
        if isinstance(value, (int, float)):
            return int(value)
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            try:
                return int(float(stripped))
            except ValueError as exc:  # pragma: no cover - defensive
                raise ValueError("min/max must be numeric") from exc
        if isinstance(value, bool):  # pragma: no cover - bools behave like ints
            return int(value)
        raise ValueError("min/max must be numeric")

    @validator("per_resource", pre=True, allow_reuse=True)
    def _coerce_per_resource(cls, value: Any) -> Dict[str, float]:
        if value in (None, ""):
            return {}
        if not isinstance(value, Mapping):
            raise ValueError("per_resource must be a mapping")
        normalized: Dict[str, float] = {}
        for resource, ratio in value.items():
            if resource is None:
                continue
            key = str(resource).strip()
            if not key:
                continue
            if ratio in (None, ""):
                continue
            if isinstance(ratio, str):
                ratio = ratio.strip()
                if not ratio:
                    continue
            try:
                normalized[key] = float(ratio)
            except (TypeError, ValueError) as exc:
                raise ValueError(
                    f"per_resource ratio for '{key}' must be numeric"
                ) from exc
        return normalized

    @root_validator(allow_reuse=True)
    def _validate_bounds(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        min_value = values.get("min")
        max_value = values.get("max")
        if min_value is not None and max_value is not None and min_value > max_value:
            raise ValueError("min cannot exceed max")
        return values


class PassiveEffectConfig(BaseModel):
    """Configuration for a passive effect applied on intervals."""

    id: str
    enabled: bool = True
    scope: str = "country"
    countries: List[str] = Field(default_factory=list)
    interval: int = 1
    start_move: int = 1
    end_move: Optional[int] = None
    resource_changes: Dict[str, int] = Field(default_factory=dict)
    global_changes: Dict[str, int] = Field(default_factory=dict)
    per_resource: Dict[str, float] = Field(default_factory=dict)
    per_building: Dict[str, float] = Field(default_factory=dict)

    @validator("id", pre=True, allow_reuse=True)
    def _coerce_id(cls, value: Any) -> str:
        if value is None:
            raise ValueError("id is required")
        key = str(value).strip()
        if not key:
            raise ValueError("id is required")
        return key

    @validator("scope", pre=True, allow_reuse=True)
    def _coerce_scope(cls, value: Any) -> str:
        scope = str(value or "").strip().lower() or "country"
        if scope not in {"country", "global"}:
            return "country"
        return scope

    @validator("countries", pre=True, allow_reuse=True)
    def _coerce_countries(cls, value: Any) -> List[str]:
        return _coerce_string_list(value)

    @validator("interval", "start_move", "end_move", pre=True, allow_reuse=True)
    def _coerce_move_ints(cls, value: Any, field) -> Optional[int]:
        allow_none = field.name == "end_move"
        return _coerce_int(value, default=field.default, allow_none=allow_none)

    @validator(
        "resource_changes",
        "global_changes",
        pre=True,
        allow_reuse=True,
    )
    def _coerce_change_map(cls, value: Any) -> Dict[str, int]:
        return _coerce_int_map(value)

    @validator("per_resource", "per_building", pre=True, allow_reuse=True)
    def _coerce_ratio_map(cls, value: Any) -> Dict[str, float]:
        return _coerce_float_map(value)

    @root_validator(allow_reuse=True)
    def _validate_move_bounds(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        interval = values.get("interval") or 1
        if interval < 1:
            values["interval"] = 1
        start_move = values.get("start_move") or 1
        if start_move < 1:
            values["start_move"] = 1
        end_move = values.get("end_move")
        if end_move is not None and end_move < values["start_move"]:
            values["end_move"] = None
        return values


def _coerce_int(
    value: Any, *, default: Optional[int], allow_none: bool = False
) -> Optional[int]:
    if value in (None, ""):
        return None if allow_none else default
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return None if allow_none else default
        try:
            return int(float(stripped))
        except ValueError:
            return None if allow_none else default
    return None if allow_none else default


def _coerce_string_list(value: Any) -> List[str]:
    if value in (None, ""):
        return []
    entries: List[Any]
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.lower() in {"all", "none", "clear", "empty"}:
            return []
        entries = [segment.strip() for segment in re.split(r"[,\n]+", stripped)]
    elif isinstance(value, (list, tuple, set)):
        entries = list(value)
    else:
        entries = [value]
    normalized: List[str] = []
    seen: set[str] = set()
    for entry in entries:
        if entry is None:
            continue
        name = str(entry).strip()
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(name)
    return normalized


def _coerce_int_map(value: Any) -> Dict[str, int]:
    if value in (None, ""):
        return {}
    if not isinstance(value, Mapping):
        return {}
    normalized: Dict[str, int] = {}
    for resource, delta in value.items():
        if resource is None:
            continue
        key = str(resource).strip()
        if not key:
            continue
        if delta in (None, ""):
            continue
        try:
            normalized[key] = int(float(delta))
        except (TypeError, ValueError):
            continue
    return normalized


def _coerce_float_map(value: Any) -> Dict[str, float]:
    if value in (None, ""):
        return {}
    if not isinstance(value, Mapping):
        return {}
    normalized: Dict[str, float] = {}
    for resource, delta in value.items():
        if resource is None:
            continue
        key = str(resource).strip()
        if not key:
            continue
        if delta in (None, ""):
            continue
        try:
            normalized[key] = float(delta)
        except (TypeError, ValueError):
            continue
    return normalized


def _merge_cap_ratios(
    existing: ResourceCapConfig, ratios: Mapping[str, float]
) -> ResourceCapConfig:
    payload = existing.dict()
    merged = dict(existing.per_resource)
    merged.update(ratios)
    payload["per_resource"] = merged
    return ResourceCapConfig(**payload)


def parse_resource_caps(
    value: Optional[Mapping[str, Any]]
) -> Dict[str, ResourceCapConfig]:
    """Normalise *value* into ``ResourceCapConfig`` entries."""

    if not value:
        return {}

    normalized: Dict[str, ResourceCapConfig] = {}
    pending_ratios: Dict[str, Dict[str, float]] = {}

    for raw_key, raw_value in value.items():
        if raw_key is None:
            continue
        key = str(raw_key).strip()
        if not key:
            continue
        if "_per_" in key:
            head, tail = key.split("_per_", 1)
            target = head.strip()
            ratio_resource = tail.strip()
            if not target or not ratio_resource:
                continue
            if isinstance(raw_value, str):
                raw_value = raw_value.strip()
            try:
                ratio_value = float(raw_value)
            except (TypeError, ValueError):
                continue
            pending = pending_ratios.setdefault(target, {})
            pending[ratio_resource] = ratio_value
            continue

        try:
            if isinstance(raw_value, ResourceCapConfig):
                entry = raw_value
            elif isinstance(raw_value, Mapping):
                entry = ResourceCapConfig(**dict(raw_value))
            elif raw_value in (None, ""):
                entry = ResourceCapConfig()
            elif isinstance(raw_value, (int, float)):
                entry = ResourceCapConfig(max=int(raw_value))
            elif isinstance(raw_value, str):
                stripped = raw_value.strip()
                if not stripped:
                    entry = ResourceCapConfig()
                else:
                    entry = ResourceCapConfig(max=int(float(stripped)))
            else:
                continue
        except (ValueError, ValidationError):
            continue
        normalized[key] = entry

    for resource, ratios in pending_ratios.items():
        existing = normalized.get(resource)
        if existing is None:
            try:
                normalized[resource] = ResourceCapConfig(per_resource=ratios)
            except (ValueError, ValidationError):
                continue
            continue
        normalized[resource] = _merge_cap_ratios(existing, ratios)

    return normalized


def resource_cap_to_dict(cap: ResourceCapConfig) -> Dict[str, Any]:
    data = cap.dict(exclude_none=True)
    if not data.get("per_resource"):
        data.pop("per_resource", None)
    return data


def resource_caps_to_dict(
    caps: Mapping[str, ResourceCapConfig]
) -> Dict[str, Dict[str, Any]]:
    payload: Dict[str, Dict[str, Any]] = {}
    for name, cap in caps.items():
        if not isinstance(cap, ResourceCapConfig):
            try:
                cap_model = ResourceCapConfig(**cap)
            except (TypeError, ValidationError):
                continue
        else:
            cap_model = cap
        payload[name] = resource_cap_to_dict(cap_model)
    return payload


def parse_passive_effects(value: Optional[Any]) -> List[PassiveEffectConfig]:
    """Normalise *value* into ``PassiveEffectConfig`` entries."""

    if not value:
        return []

    entries: List[Any]
    if isinstance(value, Mapping):
        entries = []
        for key, entry in value.items():
            if isinstance(entry, PassiveEffectConfig):
                if not entry.id and key:
                    entry = entry.copy(update={"id": str(key).strip()})
                entries.append(entry)
                continue
            if isinstance(entry, Mapping):
                payload = dict(entry)
                payload.setdefault("id", key)
                entries.append(payload)
        value = entries
    if isinstance(value, list):
        entries = value
    else:
        return []

    normalized: List[PassiveEffectConfig] = []
    for entry in entries:
        if isinstance(entry, PassiveEffectConfig):
            normalized.append(entry)
            continue
        if isinstance(entry, Mapping):
            payload = dict(entry)
            if not payload.get("id"):
                continue
            payload["interval"] = _coerce_int(
                payload.get("interval"), default=1, allow_none=False
            )
            payload["start_move"] = _coerce_int(
                payload.get("start_move"), default=1, allow_none=False
            )
            payload["end_move"] = _coerce_int(
                payload.get("end_move"), default=None, allow_none=True
            )
            payload["resource_changes"] = _coerce_int_map(
                payload.get("resource_changes")
            )
            payload["global_changes"] = _coerce_int_map(
                payload.get("global_changes")
            )
            payload["countries"] = _coerce_string_list(payload.get("countries"))
            payload["per_resource"] = _coerce_float_map(payload.get("per_resource"))
            payload["per_building"] = _coerce_float_map(payload.get("per_building"))
            try:
                normalized.append(PassiveEffectConfig(**payload))
            except (TypeError, ValueError, ValidationError):
                continue
    return normalized


def passive_effect_to_dict(effect: PassiveEffectConfig) -> Dict[str, Any]:
    data = effect.dict(exclude_none=True)
    if not data.get("resource_changes"):
        data.pop("resource_changes", None)
    if not data.get("global_changes"):
        data.pop("global_changes", None)
    if not data.get("countries"):
        data.pop("countries", None)
    if not data.get("per_resource"):
        data.pop("per_resource", None)
    if not data.get("per_building"):
        data.pop("per_building", None)
    return data


def passive_effects_to_dict(
    effects: Iterable[PassiveEffectConfig],
) -> List[Dict[str, Any]]:
    payload: List[Dict[str, Any]] = []
    for entry in effects:
        if not isinstance(entry, PassiveEffectConfig):
            try:
                entry = PassiveEffectConfig(**dict(entry))
            except (TypeError, ValidationError):
                continue
        payload.append(passive_effect_to_dict(entry))
    return payload


class LanguageMetadata(BaseModel):
    """User-facing description of a supported language."""

    name: str
    flag: str


class BotConfig(BaseModel):
    """Top-level configuration model."""

    bot_token: str
    admins: List[int] = Field(default_factory=list)
    sysadmins: List[int] = Field(default_factory=list)
    registration_password: Optional[str] = None
    trade_timeout_seconds: int = 300
    rules: Dict[str, RuleConfig] = Field(default_factory=dict)
    resource_caps: Dict[str, ResourceCapConfig] = Field(default_factory=dict)
    default_country: Dict[str, int] = Field(default_factory=dict)
    default_modifiers: CountryModifiers = Field(default_factory=CountryModifiers)
    purchase_prices: PurchasePrices = Field(default_factory=PurchasePrices)
    purchase_price_modifiers: PurchasePriceModifiers = Field(
        default_factory=PurchasePriceModifiers
    )
    passive_effects: List[PassiveEffectConfig] = Field(default_factory=list)
    resource_emojis: Dict[str, str] = Field(default_factory=dict)
    tradable_resources: List[str] = Field(
        default_factory=lambda: list(DEFAULT_TRADABLE_RESOURCES)
    )
    countries: List[CountryConfig] = Field(default_factory=list)
    seed_countries: List[str] = Field(default_factory=list)
    seed_players: List[PlayerSeed] = Field(default_factory=list)
    seed_global_variables: Dict[str, int] = Field(default_factory=dict)
    enable_i18n: bool = False
    default_language: str = "en"
    languages: Dict[str, LanguageMetadata] = Field(default_factory=dict)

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

    @validator("resource_caps", pre=True, allow_reuse=True)
    def _coerce_resource_caps(
        cls, value: Optional[Mapping[str, Any]]
    ) -> Dict[str, ResourceCapConfig]:
        if value is None:
            return {}
        if isinstance(value, dict):
            return parse_resource_caps(value)
        raise ValueError("resource_caps must be a mapping")

    @validator("passive_effects", pre=True, allow_reuse=True)
    def _coerce_passive_effects(cls, value: Optional[Any]) -> List[PassiveEffectConfig]:
        if not value:
            return []
        return parse_passive_effects(value)

    @validator("languages", pre=True, allow_reuse=True)
    def _coerce_languages(
        cls, value: Optional[Mapping[str, Any]]
    ) -> Dict[str, LanguageMetadata]:
        if not value:
            return {}
        if isinstance(value, Mapping):
            normalized: Dict[str, LanguageMetadata] = {}
            for code, meta in value.items():
                if code is None:
                    continue
                key = str(code).strip()
                if not key:
                    continue
                if isinstance(meta, LanguageMetadata):
                    normalized[key] = meta
                    continue
                if isinstance(meta, Mapping):
                    try:
                        normalized[key] = LanguageMetadata(**meta)
                    except (TypeError, ValueError) as exc:
                        raise ValueError(
                            f"Invalid language metadata for '{key}'"
                        ) from exc
            return normalized
        raise ValueError("languages must be a mapping of language codes")

    @root_validator(allow_reuse=True)
    def _ensure_default_language(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        languages: Dict[str, LanguageMetadata] = values.get("languages", {})
        default_language = (values.get("default_language") or "en").strip()
        if not default_language:
            default_language = "en"
        values["default_language"] = default_language
        if not languages:
            languages = {
                "en": LanguageMetadata(name="English", flag="🇬🇧"),
                "uk": LanguageMetadata(name="Українська", flag="🇺🇦"),
            }
            values["languages"] = languages
        if default_language not in languages:
            languages = dict(languages)
            languages.setdefault(
                default_language,
                LanguageMetadata(name=default_language.upper(), flag="🏳️"),
            )
            values["languages"] = languages
        return values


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
    "factory_production": 1.0,
    "military_factory_production": 1.0,
    "shipyard_production": 1.0,
    "division_cap_multiplier": 1.0,
    "ship_cap_multiplier": 1.0,
    "factory_cost_multiplier": 1.0,
    "military_factory_cost_multiplier": 1.0,
    "shipyard_cost_multiplier": 1.0,
}

DEFAULT_CONFIG = {
    "trade_timeout_seconds": 300,
    "rules": {
        "double_money_on_full_happiness": {
            "enabled": True,
            "modifiers": {"multiplier": 2.0, "happiness_threshold": 100},
        },
        "broadcast_standard_trades": {
            "enabled": True,
            "modifiers": {},
        },
    },
    "resource_caps": {
        "happiness": {"min": 0, "max": 100},
        "divisions": {"per_resource": {"steel": 1.0}},
        "ships": {"per_resource": {"oil": 1.0}},
    },
    "passive_effects": [
        {
            "id": "factory_wages",
            "enabled": True,
            "scope": "country",
            "interval": 1,
            "start_move": 1,
            "resource_changes": {"money": -5},
            "per_building": {"factories": 2.0},
        },
        {
            "id": "global_unrest",
            "enabled": True,
            "scope": "global",
            "interval": 2,
            "start_move": 2,
            "end_move": 10,
            "global_changes": {"tension": -1},
            "per_resource": {"happiness": 0.1},
        },
    ],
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
            "name": "Exampleland",
            "flag": "🇺🇳",
            "resources": dict(_DEFAULT_COUNTRY_RESOURCES),
            "description": "",
            "extra_resources": {},
            "disabled_resources": [],
            "modifiers": None,
        }
    ],
    "seed_countries": [],
    "seed_players": [],
    "seed_global_variables": {"tension": 0},
    "enable_i18n": False,
    "default_language": "en",
    "languages": {
        "en": {"name": "English", "flag": "🇬🇧"},
        "uk": {"name": "Українська", "flag": "🇺🇦"},
    },
}


def _parse_admin_ids(raw_admins: Any, *, source: str) -> List[int]:
    """Normalize admin identifiers from JSON or environment variables.

    Accepts integers or strings (comma-separated or space-separated). Invalid
    values are ignored with a warning so a bad token does not crash startup on
    Heroku.
    """

    if raw_admins in (None, ""):
        return []

    candidates: List[Any]
    if isinstance(raw_admins, str):
        tokens = [token.strip() for token in raw_admins.replace(",", " ").split()]
        candidates = [token for token in tokens if token]
    elif isinstance(raw_admins, (list, tuple, set)):
        candidates = list(raw_admins)
    else:
        candidates = [raw_admins]

    admin_ids: List[int] = []
    invalid: List[str] = []
    for value in candidates:
        if value in (None, ""):
            continue
        try:
            admin_ids.append(int(str(value).strip()))
        except (TypeError, ValueError):
            invalid.append(str(value))

    if invalid:
        LOGGER.warning(
            "Ignoring invalid admin IDs from %s: %s", source, ", ".join(invalid)
        )

    return admin_ids


def load_config(path: Optional[Path] = None) -> BotConfig:
    """Load the bot configuration from JSON and environment variables.

    The bot token and admin IDs are sourced from environment variables
    (``BOT_TOKEN``, ``ADMIN_IDS``, and ``SYSADMIN_IDS``). Admin IDs accept
    comma-separated or space-separated values and are not written back to disk.
    """

    load_dotenv()

    env_bot_token = os.getenv("BOT_TOKEN")
    env_admin_ids = os.getenv("ADMIN_IDS")
    env_sysadmin_ids = os.getenv("SYSADMIN_IDS")
    env_registration_password = os.getenv("REGISTRATION_PASSWORD")

    config_path = path or CONFIG_PATH
    payload: Optional[Dict[str, Any]] = None

    if config_path.exists():
        try:
            raw_data = config_path.read_text(encoding="utf-8")
            payload = json.loads(raw_data)
        except json.JSONDecodeError:
            LOGGER.warning(
                "Invalid JSON in config file %s. Recreating with default configuration.",
                config_path,
            )
        except OSError as exc:
            LOGGER.warning(
                "Failed to read config file %s (%s). Recreating with default configuration.",
                config_path,
                exc,
            )

    def _require_env_value(name: str, raw_value: Optional[str]) -> str:
        value = (raw_value or "").strip()
        if not value:
            raise RuntimeError(
                f"{name} environment variable is required and must not be empty."
            )
        return value

    def _build_config(config_payload: Dict[str, Any]) -> BotConfig:
        resolved_payload = dict(config_payload)

        bot_token = _require_env_value("BOT_TOKEN", env_bot_token)

        try:
            admin_ids = _parse_admin_ids(env_admin_ids, source="ADMIN_IDS")
            sysadmin_ids = _parse_admin_ids(env_sysadmin_ids, source="SYSADMIN_IDS")
        except ValueError as exc:
            raise RuntimeError(f"Invalid admin configuration: {exc}") from exc

        registration_password = (env_registration_password or "").strip()

        resolved_payload.update({"bot_token": bot_token})
        if registration_password:
            resolved_payload["registration_password"] = registration_password
        if admin_ids:
            resolved_payload["admins"] = admin_ids
        if sysadmin_ids:
            resolved_payload["sysadmins"] = sysadmin_ids

        try:
            config = BotConfig(**resolved_payload)
        except ValidationError as exc:
            LOGGER.warning(
                "Config file %s has invalid structure. Recreating with default configuration: %s",
                config_path,
                exc,
            )
            raise

        return config

    if payload is not None:
        try:
            return _build_config(payload)
        except ValidationError:
            payload = None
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

    return _build_config(default_payload)


__all__ = [
    "BotConfig",
    "CountryConfig",
    "CountryModifiers",
    "DealConfig",
    "LanguageMetadata",
    "PlayerSeed",
    "PurchasePrices",
    "PurchasePriceModifiers",
    "ResourceCapConfig",
    "PassiveEffectConfig",
    "DEFAULT_TRADABLE_RESOURCES",
    "parse_passive_effects",
    "passive_effect_to_dict",
    "passive_effects_to_dict",
    "parse_resource_caps",
    "resource_cap_to_dict",
    "resource_caps_to_dict",
    "load_config",
]
