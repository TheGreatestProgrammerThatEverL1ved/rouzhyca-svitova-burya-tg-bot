import importlib
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

config_module = importlib.import_module("bot.config")
database_module = importlib.import_module("bot.database")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")

BotConfig = config_module.BotConfig
Database = database_module.Database
I18nManager = i18n_module.I18nManager


class DummyMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.replies = []

    async def reply_text(self, text: str, **kwargs):
        self.replies.append({"text": text, "kwargs": kwargs})


def _make_update(user_id: int = 1, full_name: str = "Test User", message=None):
    user = SimpleNamespace(id=user_id, full_name=full_name)
    message = message or DummyMessage()
    return SimpleNamespace(
        effective_user=user,
        effective_message=message,
        message=message,
        callback_query=None,
    )


def _make_context(config, db):
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"config": config, "db": db, "i18n": I18nManager(config)}
        ),
        user_data={},
    )


@pytest.fixture()
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio("asyncio")
async def test_language_command_disabled(tmp_path):
    config = BotConfig(bot_token="token", admins=[], enable_i18n=False)
    db = Database(path=tmp_path / "database.json")
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db)

    await main.language(update, context)  # type: ignore[attr-defined]

    assert message.replies
    assert "disabled" in message.replies[-1]["text"].lower()


@pytest.mark.anyio("asyncio")
async def test_language_selection_updates_preference(tmp_path):
    config = BotConfig(bot_token="token", admins=[], enable_i18n=True)
    db = Database(path=tmp_path / "database.json")
    db.register_player(1, name="Test User")
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db)

    await main.language(update, context)  # type: ignore[attr-defined]

    assert message.replies
    keyboard = message.replies[-1]["kwargs"].get("reply_markup")
    assert keyboard is not None
    assert keyboard.inline_keyboard[0][0].text.startswith("✅")

    query = SimpleNamespace(
        data="language:set:uk",
        from_user=SimpleNamespace(id=update.effective_user.id),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
        message=SimpleNamespace(chat_id=1, message_id=1),
    )

    callback_update = SimpleNamespace(callback_query=query)

    await main.handle_callback(callback_update, context)  # type: ignore[attr-defined]

    assert db.get_player_language(update.effective_user.id) == "uk"
    assert context.user_data.get("language") == "uk"
    assert query.edit_message_text.await_count == 1
    edited_text = query.edit_message_text.await_args.args[0]
    edited_keyboard = query.edit_message_text.await_args.kwargs.get("reply_markup")
    assert "Мову" in edited_text or "мову" in edited_text
    assert edited_keyboard is not None
    uk_button = edited_keyboard.inline_keyboard[1][0]
    assert uk_button.text.startswith("✅")

    followup_message = DummyMessage()
    followup_update = _make_update(message=followup_message)

    await main.start(followup_update, context)  # type: ignore[attr-defined]

    expected_intro = context.application.bot_data["i18n"].get_translator("uk")(
        "welcome", "intro"
    )
    assert any(expected_intro in reply["text"] for reply in followup_message.replies)


@pytest.mark.anyio("asyncio")
async def test_language_command_requires_registration(tmp_path):
    config = BotConfig(bot_token="token", admins=[], enable_i18n=True)
    db = Database(path=tmp_path / "database.json")
    message = DummyMessage()
    update = _make_update(message=message)
    context = _make_context(config, db)

    await main.language(update, context)  # type: ignore[attr-defined]

    assert message.replies
    response = message.replies[-1]
    assert "register" in response["text"].lower()
    assert "reply_markup" not in response["kwargs"]


@pytest.mark.anyio("asyncio")
async def test_language_action_requires_registration(tmp_path):
    config = BotConfig(bot_token="token", admins=[], enable_i18n=True)
    db = Database(path=tmp_path / "database.json")
    context = _make_context(config, db)

    query = SimpleNamespace(
        data="language:set:uk",
        from_user=SimpleNamespace(id=1),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
        message=SimpleNamespace(chat_id=1, message_id=1),
    )

    await main.handle_language_actions(
        query, ["language", "set", "uk"], context, config, db
    )  # type: ignore[attr-defined]

    assert context.user_data.get("menu_history") == ["main"]
    assert query.answer.await_args.kwargs.get("show_alert") is True
    alert_text = query.answer.await_args.args[0]
    assert "register" in alert_text.lower()
    assert query.edit_message_text.await_count == 1
    edit_args = query.edit_message_text.await_args
    assert "reply_markup" in edit_args.kwargs
    assert edit_args.kwargs.get("parse_mode") == main.ParseMode.HTML
