import asyncio
import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")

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
    return main._format_language_label(code, config)  # type: ignore[attr-defined]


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
