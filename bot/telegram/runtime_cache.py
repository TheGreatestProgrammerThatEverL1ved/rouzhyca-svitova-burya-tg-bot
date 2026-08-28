"""Runtime cache synchronization used by composition and database replacement."""
from __future__ import annotations

from ..config import BotConfig
from ..database import Database
from ..runtime_config import runtime_config


def _refresh_resource_caps_cache(context, db: Database) -> None:
    if runtime_config(context) is None and context.application:
        context.application.bot_data["resource_caps"] = db.get_resource_caps()


def _refresh_locale_overrides_cache(context, db: Database) -> None:
    if runtime_config(context) is None and context.application:
        context.application.bot_data["locale_overrides"] = db.get_locale_overrides()


def _refresh_application_cache(context, config: BotConfig, db: Database) -> None:
    if not context.application:
        return
    runtime = runtime_config(context)
    if runtime is not None:
        runtime.refresh_i18n()
        return
    config.enable_i18n = db.get_enable_i18n()
    config.default_language = db.get_default_language()
    db.default_language = config.default_language
