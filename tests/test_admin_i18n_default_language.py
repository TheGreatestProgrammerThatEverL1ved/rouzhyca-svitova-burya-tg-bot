import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")
admin_localization = importlib.import_module("bot.telegram.admin_localization")

BotConfig = config_module.BotConfig
Database = database_module.Database
I18nManager = i18n_module.I18nManager
LanguageMetadata = config_module.LanguageMetadata
initialise_from_config = database_module.initialise_from_config

ADMIN_ID = 501
CHAT_ID = 600
MESSAGE_ID = 700


def _config() -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        enable_i18n=True,
        default_language="en",
        languages={
            "en": LanguageMetadata(name="English", flag="🇬🇧"),
            "uk": LanguageMetadata(name="Українська", flag="🇺🇦"),
        },
    )


def _config_with_spanish_default() -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        enable_i18n=True,
        default_language="es",
        languages={
            "en": LanguageMetadata(name="English", flag="🇬🇧"),
            "uk": LanguageMetadata(name="Українська", flag="🇺🇦"),
            "es": LanguageMetadata(name="Español", flag="🇪🇸"),
        },
    )


def _context(config: BotConfig, db: Database):
    bot_data = {"config": config, "db": db, "i18n": I18nManager(config)}
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data=bot_data),
        bot=SimpleNamespace(edit_message_text=AsyncMock(), send_message=AsyncMock()),
    )


def _query():
    return SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


def _language_label(code: str, config: BotConfig) -> str:
    return admin_localization._format_language_label(code, config)


def test_setting_default_language_renders_menu(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")

    for language_code in ("en", "uk"):
        context = _context(config, db)
        query = _query()

        asyncio.run(
            main.handle_admin_actions(  # type: ignore[attr-defined]
                query, f"i18n:set:{language_code}", context, config, db
            )
        )

        assert query.edit_message_text.await_count == 1
        text = query.edit_message_text.await_args.args[0]
        assert _language_label(language_code, config) in text
        keyboard = query.edit_message_text.await_args.kwargs.get("reply_markup")
        assert keyboard is not None
        assert keyboard.inline_keyboard


def test_setting_default_language_uses_fallback_template(tmp_path):
    config = _config_with_spanish_default()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")

    context = _context(config, db)
    query = _query()

    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query, "i18n:set:es", context, config, db
        )
    )

    assert query.edit_message_text.await_count == 1
    text = query.edit_message_text.await_args.args[0]
    assert "Default language updated to" in text
    assert _language_label("es", config) in text
    keyboard = query.edit_message_text.await_args.kwargs.get("reply_markup")
    assert keyboard is not None
    assert keyboard.inline_keyboard
