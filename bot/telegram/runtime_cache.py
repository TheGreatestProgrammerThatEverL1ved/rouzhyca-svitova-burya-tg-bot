"""Runtime cache synchronization used by composition and database replacement."""
from __future__ import annotations

from typing import Any, Dict, List

from ..config import BotConfig, resource_caps_to_dict
from ..database import Database
from ..i18n import I18nManager


def _refresh_resource_caps_cache(context, db: Database) -> None:
    if context.application:
        context.application.bot_data["resource_caps"] = db.get_resource_caps()


def _refresh_locale_overrides_cache(context, db: Database) -> None:
    if context.application:
        context.application.bot_data["locale_overrides"] = db.get_locale_overrides()


def _refresh_application_cache(context, config: BotConfig, db: Database) -> None:
    if not context.application:
        return
    _sync_i18n_settings(config, db)
    tradable_resources = _initialise_tradable_resources(db, config)
    context.application.bot_data["tradable_resources"] = list(tradable_resources)
    snapshot = db.snapshot()
    context.application.bot_data["rules"] = dict(snapshot.get("rules", {}))
    context.application.bot_data["registration_password"] = db.get_registration_password()
    caps_snapshot = db.get_resource_caps()
    if not caps_snapshot and config.resource_caps:
        caps_snapshot = resource_caps_to_dict(config.resource_caps)
    context.application.bot_data["resource_caps"] = caps_snapshot
    _refresh_locale_overrides_cache(context, db)
    manager = context.application.bot_data.get("i18n")
    if isinstance(manager, I18nManager):
        default_language = manager.resolve_language(config.default_language)
        translations = manager.available_translations().get(default_language, {})
        emoji_map = dict(translations.get("resource_emojis", {})) if isinstance(translations, dict) else {}
        if config.resource_emojis:
            emoji_map.update(config.resource_emojis)
        context.application.bot_data["resource_emojis"] = emoji_map


def _initialise_tradable_resources(database: Database, config: BotConfig) -> List[str]:
    if database.has_tradable_resource_config():
        return database.list_tradable_resources()
    configured = list(config.tradable_resources or [])
    return database.set_tradable_resources(configured)


def _sync_i18n_settings(config: BotConfig, database: Database) -> None:
    """Align persisted i18n settings with the live configuration."""

    snapshot = database.snapshot()
    settings = snapshot.get("settings") if isinstance(snapshot, dict) else {}
    if not isinstance(settings, dict):
        settings = {}

    updated = False
    stored_enable = settings.get("enable_i18n")
    if isinstance(stored_enable, bool):
        config.enable_i18n = stored_enable
    else:
        stored_enable = bool(config.enable_i18n)
        updated = True

    stored_default = settings.get("default_language")
    if isinstance(stored_default, str) and stored_default.strip():
        config.default_language = stored_default.strip()
    else:
        stored_default = (config.default_language or "en").strip() or "en"
        updated = True

    if updated:
        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["enable_i18n"] = stored_enable
            settings["default_language"] = stored_default

        database.update(mutator)

    database.default_language = config.default_language


