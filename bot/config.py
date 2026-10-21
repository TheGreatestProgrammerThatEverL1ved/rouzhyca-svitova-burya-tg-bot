"""Configuration loading for the Telegram strategy bot."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

from dotenv import load_dotenv
from pydantic import BaseModel, Field, StrictBool, StrictStr, ValidationError, root_validator, validator

from .domain.campaign_modifiers import SUPPORTED_MODIFIER_KEYS
from .domain.deals import normalize_deal
from .domain.economy import finite_cap_ratio
from .domain.pricing import pricing_number
from .domain.wars import require_playable_country_name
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

    @validator("factory_cost_multiplier", "military_factory_cost_multiplier",
               "shipyard_cost_multiplier", pre=True)
    def _validate_price_factor(cls, value: Any) -> float:
        return pricing_number(value)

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

    @validator("factories", "military_factories", "shipyards", pre=True)
    def _validate_price(cls, value: Any) -> Any:
        number = pricing_number(value)
        if number != int(number):
            raise ValueError("base building price must be an integer")
        return value


class DealConfig(BaseModel):
    """Configuration for a single country deal entry."""

    id: str
    label: str
    inputs: Dict[str, int]
    outputs: Dict[str, int]
    cap_exempt_outputs: Dict[str, int] = Field(default_factory=dict)
    max_per_move: int = 0
    revision: int = 1

    @root_validator(pre=True)
    def _normalize_format(cls, values: Any) -> Any:
        return normalize_deal(values)


class PurchasePriceModifiers(BaseModel):
    """Global multipliers applied to purchase prices."""

    factories: float = 1.0
    military_factories: float = 1.0
    shipyards: float = 1.0

    @validator("factories", "military_factories", "shipyards", pre=True)
    def _validate_price_factor(cls, value: Any) -> float:
        return pricing_number(value)


class PlayerSeed(BaseModel):
    """Initial player data to populate the database with."""

    user_id: int
    name: Optional[str] = None
    countries: List[str] = Field(default_factory=list)

    @validator("countries", each_item=True)
    def _reserve_non_player_country(cls, value: str) -> str:
        require_playable_country_name(value)
        return value

    @root_validator(pre=True)
    def _migrate_singular_country(cls, values: Any) -> Any:
        if not isinstance(values, dict):
            return values
        values = dict(values)
        country = values.pop("country", None)
        if "countries" not in values:
            values["countries"] = (
                [country] if isinstance(country, str) and country else []
            )
        return values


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
            try:
                return int(value)
            except (ValueError, OverflowError) as exc:
                raise ValueError("min/max must be finite numeric values") from exc
        if isinstance(value, str):
            stripped = value.strip()
            if not stripped:
                return None
            try:
                return int(float(stripped))
            except (ValueError, OverflowError) as exc:  # pragma: no cover - defensive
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
            normalized[key] = finite_cap_ratio(ratio)
        return normalized

    @root_validator(allow_reuse=True)
    def _validate_bounds(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        min_value = values.get("min")
        max_value = values.get("max")
        if min_value is not None and max_value is not None and min_value > max_value:
            raise ValueError("min cannot exceed max")
        return values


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
            ratio_value = finite_cap_ratio(raw_value)
            pending = pending_ratios.setdefault(target, {})
            pending[ratio_resource] = ratio_value
            continue

        # Invalid ratios must fail load/import rather than silently erase a policy.
        raw_ratios = (raw_value.per_resource if isinstance(raw_value, ResourceCapConfig)
                      else raw_value.get("per_resource") if isinstance(raw_value, Mapping)
                      else None)
        ResourceCapConfig._coerce_per_resource(raw_ratios)
        try:
            if isinstance(raw_value, ResourceCapConfig):
                entry = ResourceCapConfig(**raw_value.dict())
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
        except (ValueError, OverflowError, ValidationError):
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
    # Models are mutable; validate again before crossing the persistence boundary.
    data = ResourceCapConfig(**cap.dict()).dict(exclude_none=True)
    if not data.get("per_resource"):
        data.pop("per_resource", None)
    return data


def resource_caps_to_dict(
    caps: Mapping[str, ResourceCapConfig]
) -> Dict[str, Dict[str, Any]]:
    payload: Dict[str, Dict[str, Any]] = {}
    for name, cap in caps.items():
        if not isinstance(cap, ResourceCapConfig):
            ResourceCapConfig._coerce_per_resource(
                cap.get("per_resource") if isinstance(cap, Mapping) else None)
            try:
                cap_model = ResourceCapConfig(**cap)
            except (TypeError, ValidationError):
                continue
        else:
            cap_model = cap
        payload[name] = resource_cap_to_dict(cap_model)
    return payload


def parse_country_resource_caps(value: Any) -> Dict[str, ResourceCapConfig]:
    """Strict fixed-bound subset of the shared cap format for country state."""
    from .domain.resources import is_reserved_pool_name
    if not isinstance(value, Mapping):
        raise ValueError("country resource_caps must be a mapping")
    parsed = {}
    for name, raw in value.items():
        if (not isinstance(name, str) or not name.strip() or name != name.strip()
                or is_reserved_pool_name(name)):
            raise ValueError("invalid country cap resource")
        payload = resource_cap_to_dict(raw) if isinstance(raw, ResourceCapConfig) else raw
        if not isinstance(payload, Mapping) or set(payload) - {"min", "max", "per_resource"}:
            raise ValueError("country resource caps support only fixed min/max bounds")
        if payload.get("per_resource"):
            raise ValueError("country resource caps support only fixed min/max bounds")
        try:
            parsed[name] = ResourceCapConfig(**payload)
        except (OverflowError, TypeError) as exc:
            raise ValueError("invalid country resource cap bounds") from exc
    return parsed


def normalize_country_resource_caps(
    country: Mapping[str, Any], defaults: Mapping[str, Any],
) -> Dict[str, Dict[str, Any]]:
    from .domain.economy import effective_resource_caps
    normalized = resource_caps_to_dict(parse_country_resource_caps(country.get("resource_caps", {})))
    if normalized:
        effective = effective_resource_caps({"resource_caps": normalized}, defaults)
        for resource in normalized:
            ResourceCapConfig(**effective[resource])
    return normalized


class CountryConfig(BaseModel):
    """Configuration for a single country entry."""

    name: str
    flag: str
    resources: Dict[str, int]
    description: str = ""
    national_goal: str = ""
    cap_exempt: Dict[str, int] = Field(default_factory=dict)
    extra_resources: Dict[str, int] = Field(default_factory=dict)
    disabled_resources: List[str] = Field(default_factory=list)
    can_trade: StrictBool = True
    resource_caps: Dict[str, ResourceCapConfig] = Field(default_factory=dict)
    modifiers: Optional[CountryModifiers] = None
    deals: List[DealConfig] = Field(default_factory=list)

    @validator("cap_exempt", pre=True)
    def _exempt_pools(cls, value: Any) -> Dict[str, int]:
        from .domain.resources import normalize_cap_exempt
        return normalize_cap_exempt(value)

    @validator("resource_caps", pre=True)
    def _fixed_caps(cls, value: Any) -> Dict[str, ResourceCapConfig]:
        return parse_country_resource_caps(value)

    @validator("name")
    def _reserve_non_player_name(cls, value: str) -> str:
        require_playable_country_name(value)
        return value


class CampaignBootstrap(BaseModel):
    """Opt-in, one-time complete campaign definitions; never a runtime mirror."""

    dataset_id: StrictStr
    countries: List[CountryConfig]
    control_decisions: Dict[str, List[Dict[str, Any]]] = Field(default_factory=dict)
    spirits: Dict[str, Dict[str, Any]] = Field(default_factory=dict)
    trigger_definitions: Dict[str, Dict[str, Any]] = Field(default_factory=dict)

    class Config:
        extra = "forbid"

    @validator("countries", pre=True, each_item=True)
    def _country_fields(cls, value: Any) -> Any:
        # Inspect raw keys before legacy models/normalizers can discard them.
        if isinstance(value, CountryConfig):
            return value
        if not isinstance(value, Mapping):
            raise ValueError("bootstrap country must be a mapping")
        unknown = set(value) - {
            "name", "flag", "resources", "description", "national_goal",
            "cap_exempt", "extra_resources", "disabled_resources", "can_trade",
            "resource_caps", "modifiers", "deals",
        }
        if unknown:
            raise ValueError(f"unknown bootstrap country fields: {sorted(unknown)}")
        modifiers = value.get("modifiers")
        if isinstance(modifiers, Mapping):
            unknown = set(modifiers) - set(SUPPORTED_MODIFIER_KEYS)
            if unknown:
                raise ValueError(f"unknown bootstrap modifier fields: {sorted(unknown)}")
        elif modifiers is not None and not isinstance(modifiers, CountryModifiers):
            raise ValueError("bootstrap modifiers must be a mapping")
        deals = value.get("deals", [])
        if not isinstance(deals, (list, tuple)):
            raise ValueError("bootstrap deals must be a list")
        for deal in deals:
            if not isinstance(deal, Mapping):
                continue  # DealConfig's normalizer validates the shape.
            allowed = {"id", "label", "max_per_move", "revision"}
            if "inputs" in deal or "outputs" in deal or "cap_exempt_outputs" in deal:
                allowed.update({"inputs", "outputs", "cap_exempt_outputs"})
            else:
                allowed.update({"resource", "price_per_unit"})
            unknown = set(deal) - allowed
            if unknown:
                raise ValueError(f"unknown bootstrap Deal fields: {sorted(unknown)}")
        return value

    @validator("dataset_id")
    def _identity(cls, value: str) -> str:
        if not value.strip() or value != value.strip():
            raise ValueError("dataset_id must be a stable non-empty identifier (include version)")
        return value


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
    resource_caps: Dict[str, ResourceCapConfig] = Field(default_factory=dict)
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
    campaign_bootstrap: Optional[CampaignBootstrap] = None
    countries: List[CountryConfig] = Field(default_factory=list)
    seed_countries: List[str] = Field(default_factory=list)
    seed_players: List[PlayerSeed] = Field(default_factory=list)
    seed_global_variables: Dict[str, int] = Field(default_factory=dict)
    enable_i18n: bool = False
    default_language: str = "en"
    languages: Dict[str, LanguageMetadata] = Field(default_factory=dict)

    @root_validator
    def _separate_campaign_seeds(cls, values: Dict[str, Any]) -> Dict[str, Any]:
        if values.get("campaign_bootstrap") is not None and any(
            values.get(key) for key in ("seed_countries", "seed_players", "seed_global_variables")
        ):
            raise ValueError("campaign_bootstrap cannot be combined with legacy gameplay seeds")
        return values

    @validator("seed_countries", each_item=True)
    def _reserve_non_player_seed_country(cls, value: str) -> str:
        require_playable_country_name(value)
        return value

    @validator("resource_caps", pre=True, allow_reuse=True)
    def _coerce_resource_caps(
        cls, value: Optional[Mapping[str, Any]]
    ) -> Dict[str, ResourceCapConfig]:
        if value is None:
            return {}
        if isinstance(value, dict):
            return parse_resource_caps(value)
        raise ValueError("resource_caps must be a mapping")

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
    "resource_caps": {
        "happiness": {"min": 0, "max": 100},
        "divisions": {"per_resource": {"steel": 1.0}},
        "ships": {"per_resource": {"oil": 1.0}},
    },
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


def _unique_config_object(items: List[Any]) -> Dict[str, Any]:
    result = {}
    for key, value in items:
        if key in result:
            raise ValueError(f"duplicate campaign configuration key: {key}")
        result[key] = value
    return result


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
            if config_payload.get("campaign_bootstrap") is not None:
                LOGGER.error("Invalid campaign bootstrap configuration %s: %s", config_path, exc)
            else:
                LOGGER.warning(
                    "Config file %s has invalid structure. Recreating with default configuration: %s",
                    config_path, exc,
                )
            raise

        return config

    if isinstance(payload, Mapping) and payload.get("campaign_bootstrap") is not None:
        payload = json.loads(raw_data, object_pairs_hook=_unique_config_object)

    if isinstance(payload, Mapping):
        templates = payload.get("countries")
        for template in (templates if isinstance(templates, list) else []):
            if isinstance(template, Mapping):
                require_playable_country_name(template.get("name"))
        seed_countries = payload.get("seed_countries")
        for name in (seed_countries if isinstance(seed_countries, list) else []):
            require_playable_country_name(name)
        seed_players = payload.get("seed_players")
        for player in (seed_players if isinstance(seed_players, list) else []):
            if not isinstance(player, Mapping):
                continue
            player_countries = player.get("countries")
            for name in (player_countries if isinstance(player_countries, list) else []):
                require_playable_country_name(name)
            require_playable_country_name(player.get("country"))

    if payload is not None:
        try:
            return _build_config(payload)
        except ValidationError:
            if isinstance(payload, Mapping) and payload.get("campaign_bootstrap") is not None:
                raise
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
    "SUPPORTED_MODIFIER_KEYS",
    "DEFAULT_TRADABLE_RESOURCES",
    "parse_resource_caps",
    "resource_cap_to_dict",
    "resource_caps_to_dict",
    "load_config",
]
