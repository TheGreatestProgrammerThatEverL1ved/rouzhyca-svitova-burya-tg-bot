import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")

BotConfig = config_module.BotConfig
LanguageMetadata = config_module.LanguageMetadata
Database = database_module.Database
initialise_from_config = database_module.initialise_from_config
I18nManager = i18n_module.I18nManager


ADMIN_ID = 101
CHAT_ID = 555
MESSAGE_ID = 42


class DummyMessage:
    def __init__(self, text: str = "", user_id: int = ADMIN_ID) -> None:
        self.text = text
        self.entities = None
        self.caption_entities = None
        self.replies = []
        self.from_user = SimpleNamespace(id=user_id)

    async def reply_text(self, text: str, **kwargs) -> None:
        self.replies.append({"text": text, "kwargs": kwargs})


def _config() -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        enable_i18n=True,
        languages={
            "uk": LanguageMetadata(name="Українська", flag="🇺🇦"),
        },
    )


def _context(config: BotConfig, db: Database):
    bot_data = {
        "config": config,
        "db": db,
        "i18n": I18nManager(config),
    }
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


def _update(message: DummyMessage):
    user = SimpleNamespace(id=ADMIN_ID, full_name="Admin")
    return SimpleNamespace(
        effective_user=user,
        effective_message=message,
        message=message,
        callback_query=None,
    )


def _extract_variable_token(keyboard, name: str) -> str:
    for row in keyboard.inline_keyboard:
        for button in row:
            callback = getattr(button, "callback_data", "")
            text = getattr(button, "text", "")
            if callback and callback.startswith("admin:globals:select:"):
                if text.startswith(name):
                    return callback.split(":")[-1]
    raise AssertionError(f"Token for variable '{name}' not found")


def _button_texts(keyboard):
    return [getattr(button, "text", "") for row in keyboard.inline_keyboard for button in row]


def test_global_variables_menu_localizes_unset(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.update_global({"alert": None})

    context = _context(config, db)
    query = _query()

    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))

    text = query.edit_message_text.await_args.args[0]
    assert "<code>не встановлено</code>" in text
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert any("не встановлено" in label for label in _button_texts(keyboard))


def test_global_variable_updates_use_localized_tokens(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.update_global({"alert": False})

    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    token = _extract_variable_token(keyboard, "alert")

    select_query = _query()
    asyncio.run(
        main.handle_admin_actions(
            select_query, f"globals:select:{token}", context, config, db
        )
    )

    message = DummyMessage(text="none")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))

    assert message.replies
    confirmation = message.replies[-1]["text"]
    assert "не встановлено" in confirmation

    assert context.bot.edit_message_text.await_count >= 1
    edit_call = context.bot.edit_message_text.await_args_list[-1]
    updated_text = edit_call.kwargs["text"]
    updated_keyboard = edit_call.kwargs["reply_markup"]
    assert "<code>не встановлено</code>" in updated_text
    assert any("не встановлено" in label for label in _button_texts(updated_keyboard))

    snapshot = db.snapshot()
    assert snapshot.get("global_variables", {}).get("alert") is None


def test_global_variable_boolean_values_are_translated(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    initialise_from_config(config, db)
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.update_global({"alert": None})

    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "globals", context, config, db))
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    token = _extract_variable_token(keyboard, "alert")

    select_query = _query()
    asyncio.run(
        main.handle_admin_actions(
            select_query, f"globals:select:{token}", context, config, db
        )
    )

    message = DummyMessage(text="true")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))

    assert message.replies
    confirmation = message.replies[-1]["text"]
    assert "так" in confirmation

    edit_call = context.bot.edit_message_text.await_args_list[-1]
    updated_text = edit_call.kwargs["text"]
    updated_keyboard = edit_call.kwargs["reply_markup"]
    assert "<code>так</code>" in updated_text
    assert any("так" in label for label in _button_texts(updated_keyboard))

    snapshot = db.snapshot()
    assert snapshot.get("global_variables", {}).get("alert") is True
