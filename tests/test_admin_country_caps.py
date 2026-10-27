"""Reachable EN/UK country-cap editing, stale controls and role boundaries."""
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.main import handle_admin_actions, handle_text_message
from bot.telegram.admin_help import admin_help_text


@pytest.fixture(params=["en", "uk"])
def ui(tmp_path, request, monkeypatch):
    monkeypatch.delenv("ADMIN_IDS", raising=False)
    monkeypatch.delenv("SYSADMIN_IDS", raising=False)
    config = BotConfig(bot_token="token", admins=[10], enable_i18n=True,
                       default_language=request.param)
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.set_resource_cap("steel", {"min": 0, "max": 500})
    db.create_country("A<&", {"name": "A<&", "flag": "🏳️", "resources": {"steel": 50},
                              "extra_resources": {}, "modifiers": {}, "players": []})
    db.create_country("B", {"name": "B", "flag": "🏳️", "resources": {"steel": 250},
                            "resource_caps": {"steel": {"max": 200}},
                            "extra_resources": {}, "modifiers": {}, "players": []})
    db.register_player(10)
    db.set_player_language(10, request.param)
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={
        "db": db, "config": config, "i18n": I18nManager(config), "resource_emojis": {},
        "resource_caps": db.get_resource_caps()}),
        bot=SimpleNamespace(edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=10),
                            message=SimpleNamespace(chat_id=1, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    return db, config, context, query, request.param


def buttons(mock):
    return [b for row in mock.call_args.kwargs["reply_markup"].inline_keyboard for b in row]


def find_callback(ui, *, label=None, op=None, country=None, resource=None):
    db, config, context, query, language = ui
    source = query.edit_message_text if query.edit_message_text.call_args else context.bot.edit_message_text
    for button in buttons(source):
        assert len(button.callback_data.encode("utf-8")) <= 64
        if label is not None and button.text == label:
            return button.callback_data
        action = context.user_data.get("admin_state", {}).get("country_cap_tokens", {}).get(
            button.callback_data.rsplit(":", 1)[-1], {})
        if op is not None and action.get("op") == op:
            return button.callback_data
        if country is not None and action.get("country") == country and action.get("resource") == resource:
            return button.callback_data
    raise AssertionError((label, op, country, resource))


async def click(ui, callback):
    db, config, context, query, language = ui
    assert callback.startswith("admin:")
    query.edit_message_text.reset_mock()
    await handle_admin_actions(query, callback.removeprefix("admin:"), context, config, db)


async def text(ui, value, actor=10):
    db, config, context, query, language = ui
    message = SimpleNamespace(text=str(value), entities=None, caption_entities=None,
                              reply_text=AsyncMock())
    user = SimpleNamespace(id=actor)
    update = SimpleNamespace(effective_user=user, message=message, effective_message=message,
                             callback_query=None)
    context.bot.edit_message_text.reset_mock()
    query.edit_message_text.reset_mock()
    await handle_text_message(update, context)
    return message


async def open_country(ui, name="B"):
    await click(ui, "admin:resource_caps")
    assert any(b.callback_data == "admin:resource_caps:country" for b in buttons(ui[3].edit_message_text))
    await click(ui, "admin:resource_caps:country")
    await click(ui, find_callback(ui, country=name))


@pytest.mark.anyio
async def test_admin_inspect_effective_set_clear_remove_and_help(ui):
    db, config, context, query, language = ui
    await open_country(ui)
    await click(ui, find_callback(ui, country="B", resource="steel"))
    rendered = query.edit_message_text.call_args.args[0]
    assert "500" in rendered and "200" in rendered
    assert ("min" if language == "en" else "мін") in rendered.lower()
    help_callback = find_callback(ui, op="help")
    await click(ui, help_callback)
    help_text = query.edit_message_text.call_args.args[0]
    assert ("political status" if language == "en" else "політичний статус") in help_text
    state = context.user_data["admin_state"]
    token = next(k for k, value in state["keyboard_tokens"]["help_topics"]["values"].items() if value == "back")
    back = f"admin:help_topic:{token}"
    assert back in [button.callback_data for button in buttons(query.edit_message_text)]
    await click(ui, back)
    await click(ui, find_callback(ui, op="set_max"))
    await text(ui, 45)
    assert db.snapshot()["countries"]["B"]["resource_caps"] == {"steel": {"max": 45}}
    assert db.snapshot()["countries"]["B"]["resources"]["steel"] == 45
    assert db.snapshot()["countries"]["A<&"]["resources"]["steel"] == 50
    await click(ui, find_callback(ui, op="set_max"))
    await text(ui, 85)
    assert db.snapshot()["countries"]["B"]["resource_caps"]["steel"]["max"] == 85
    await click(ui, find_callback(ui, op="set_min"))
    await text(ui, 10)
    await click(ui, find_callback(ui, op="clear_min"))
    assert db.snapshot()["countries"]["B"]["resource_caps"]["steel"] == {"max": 85}
    await click(ui, find_callback(ui, op="clear_max"))
    assert db.snapshot()["countries"]["B"]["resource_caps"]["steel"] == {}
    await click(ui, find_callback(ui, op="delete"))
    assert db.snapshot()["countries"]["B"]["resource_caps"] == {}
    assert "85" not in query.edit_message_text.call_args.args[0]


@pytest.mark.anyio
async def test_admin_can_add_extra_resource_override_and_country_names_are_escaped(ui):
    db, config, context, query, language = ui
    await open_country(ui, "A<&")
    assert "A&lt;&amp;" in query.edit_message_text.call_args.args[0]
    await click(ui, find_callback(ui, op="add"))
    await text(ui, "influence")
    await click(ui, find_callback(ui, op="set_max"))
    await text(ui, 100)
    assert db.snapshot()["countries"]["A<&"]["resource_caps"] == {"influence": {"max": 100}}
    assert db.get_resource_caps() == {"steel": {"min": 0, "max": 500}}


@pytest.mark.anyio
async def test_expired_callbacks_and_prompt_cannot_edit_a_new_country(ui):
    db, config, context, query, language = ui
    await open_country(ui)
    await click(ui, find_callback(ui, country="B", resource="steel"))
    stale = find_callback(ui, op="clear_max")
    await click(ui, find_callback(ui, op="set_max"))
    await open_country(ui, "A<&")
    before = db.snapshot()
    await click(ui, stale)
    await text(ui, 85)
    assert db.snapshot() == before
    assert query.answer.called


@pytest.mark.anyio
async def test_country_or_global_edit_expires_pending_input(ui):
    db, config, context, query, language = ui
    await open_country(ui)
    await click(ui, find_callback(ui, country="B", resource="steel"))
    await click(ui, find_callback(ui, op="set_max"))
    db.set_resource_cap("steel", {"min": 0, "max": 600})
    before = db.snapshot()
    await text(ui, 85)
    assert db.snapshot() == before
    assert "awaiting_input" not in context.user_data


@pytest.mark.anyio
async def test_unauthorized_callback_and_revoked_role_text_cannot_edit(ui):
    db, config, context, query, language = ui
    await open_country(ui)
    await click(ui, find_callback(ui, country="B", resource="steel"))
    mutation = find_callback(ui, op="clear_max")
    before = db.snapshot()
    query.from_user.id = 123456
    await click(ui, mutation)
    assert db.snapshot() == before
    query.from_user.id = 10
    await open_country(ui)
    await click(ui, find_callback(ui, country="B", resource="steel"))
    await click(ui, find_callback(ui, op="set_max"))
    config.admins = []
    await text(ui, 85)
    assert db.snapshot() == before
    assert "awaiting_input" not in context.user_data


@pytest.mark.anyio
async def test_invalid_bounds_and_write_error_preserve_edit_and_state(ui, monkeypatch):
    db, config, context, query, language = ui
    await open_country(ui)
    await click(ui, find_callback(ui, country="B", resource="steel"))
    await click(ui, find_callback(ui, op="set_max"))
    before = db.snapshot()
    message = await text(ui, -1)
    assert message.reply_text.called
    assert db.snapshot() == before
    assert "awaiting_input" in context.user_data
    monkeypatch.setattr(db._store, "save", lambda state: (_ for _ in ()).throw(OSError("full")))
    message = await text(ui, 45)
    assert message.reply_text.called
    assert db.snapshot() == before


def test_both_languages_explain_defaults_country_isolation_and_human_status(ui):
    db, config, context, query, language = ui
    translate = context.application.bot_data["i18n"].get_translator(language)
    help_text = admin_help_text(translate, "resource_caps")
    assert "45 → 85" in help_text
    assert ("Only that country" if language == "en" else "лише на цю країну") in help_text
    assert ("human gameplay decision" if language == "en" else "рішення людей") in help_text
