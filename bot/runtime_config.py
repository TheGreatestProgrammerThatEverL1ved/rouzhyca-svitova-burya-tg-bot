"""Resolved runtime configuration and setting ownership.

Secrets and locked role IDs remain environment/config owned. Admin and
sysadmin membership, registration controls, i18n switches, rules, caps,
tradable resources, passive effects, and locale overrides are JSON-owned after
bootstrap. Resource emojis are presentation defaults: bundled locale values
are overlaid by checked-in config values. Runtime consumers read this boundary
instead of maintaining independently mutable ``bot_data`` copies.
"""
from __future__ import annotations

from typing import Any

from .config import BotConfig, passive_effects_to_dict, resource_caps_to_dict
from .database import Database
from .i18n import I18nManager


class RuntimeConfig:
    """Resolve bootstrap configuration and persisted mutable settings."""

    def __init__(self, config: BotConfig, database: Database, i18n: I18nManager) -> None:
        self.config = config
        self.database = database
        self.i18n = i18n

    def initialise(self) -> None:
        snapshot = self.database.snapshot()
        settings = snapshot.get("settings")
        if not isinstance(settings, dict):
            settings = {}
        missing_i18n = not isinstance(settings.get("enable_i18n"), bool)
        missing_language = not (
            isinstance(settings.get("default_language"), str)
            and settings["default_language"].strip()
        )
        if missing_i18n or missing_language:
            def mutator(data: dict[str, Any]) -> None:
                target = data.setdefault("settings", {})
                if missing_i18n:
                    target["enable_i18n"] = bool(self.config.enable_i18n)
                if missing_language:
                    target["default_language"] = (self.config.default_language or "en").strip() or "en"

            self.database.update(mutator)
        if not self.database.has_tradable_resource_config():
            self.database.set_tradable_resources(self.config.tradable_resources or [])
        self.refresh_i18n()

    def refresh_i18n(self) -> None:
        self.config.enable_i18n = self.database.get_enable_i18n()
        self.config.default_language = self.database.get_default_language()
        self.database.default_language = self.config.default_language

    @property
    def rules(self) -> dict[str, Any]:
        value = self.database.snapshot().get("rules")
        if isinstance(value, dict):
            return value
        return {name: rule.dict() for name, rule in self.config.rules.items()}

    @property
    def resource_caps(self) -> dict[str, dict[str, Any]]:
        return self.database.get_resource_caps() or resource_caps_to_dict(self.config.resource_caps)

    @property
    def passive_effects(self) -> list[dict[str, Any]]:
        value = self.database.snapshot().get("passive_effects")
        if isinstance(value, list) and value:
            return value
        return passive_effects_to_dict(self.config.passive_effects)

    @property
    def tradable_resources(self) -> list[str]:
        return self.database.list_tradable_resources()

    @property
    def registration_password(self) -> str:
        return self.database.get_registration_password().strip()

    @property
    def registration_password_required(self) -> bool:
        return self.database.get_registration_password_required()

    @property
    def locale_overrides(self) -> dict[str, Any]:
        return self.database.get_locale_overrides()

    @property
    def resource_emojis(self) -> dict[str, str]:
        language = self.i18n.resolve_language(self.config.default_language)
        translations = self.i18n.available_translations().get(language, {})
        emojis = dict(translations.get("resource_emojis", {}))
        emojis.update(self.config.resource_emojis)
        return emojis


def runtime_config(context) -> RuntimeConfig | None:
    application = getattr(context, "application", None)
    if application is None:
        return None
    candidate = application.bot_data.get("runtime_config")
    return candidate if isinstance(candidate, RuntimeConfig) else None
