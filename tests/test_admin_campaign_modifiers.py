from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application.spirits import SpiritService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.campaign_modifiers import SUPPORTED_MODIFIER_KEYS
from bot.i18n import I18nManager
from bot.telegram.admin_campaign_modifiers import (
    _apply_campaign_modifier_conditions,
    _apply_campaign_modifier_multiplier,
    _apply_campaign_modifier_name,
)
from bot.telegram.admin_router import handle_admin_actions


ADMIN_ID = 100


def _config():
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        enable_i18n=True,
        default_language="en",
    )


def _country(name):
    return {
        "name": name,
        "flag": "🏳️",
        "resources": {"money": 0, "happiness": 100},
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": {},
        "players": [],
    }


def _context(config, db):
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"config": config, "db": db, "i18n": I18nManager(config)}
        ),
        user_data={},
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )


def _query(user_id=ADMIN_ID):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        message=SimpleNamespace(chat_id=1, message_id=2),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


def _message():
    return SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        reply_text=AsyncMock(),
    )


def _callbacks(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    ]


def _bot_callbacks(context):
    markup = context.bot.edit_message_text.await_args.kwargs["reply_markup"]
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    ]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_campaign_modifier_detail_renders_current_spirit_name(tmp_path, language):
    config = BotConfig(bot_token="token", admins=[ADMIN_ID], enable_i18n=True,
                       default_language=language)
    db = Database(path=tmp_path / "database.json", default_language=language,
                  remote_mirror=None)
    db.create_country("A & B", _country("A & B"))
    spirit = SpiritService(db, config=config).save(actor_user_id=ADMIN_ID, candidate={
        "country": "A & B", "name": "Current & Spirit", "description": "Manual",
        "active": True, "modifiers": {},
    }).spirit
    db.create_campaign_modifier({
        "name": "Spirit modifier", "enabled": True, "target_mode": "one",
        "target_countries": ["A & B"], "modifier_key": "factory_production",
        "multiplier": 2, "conditions": [
            {"spirit": {"id": spirit["id"], "state": "active"}}
        ],
    })
    context, query = _context(config, db), _query()
    await handle_admin_actions(query, "campaign_modifiers", context, config, db)
    callback = next(value for value in _callbacks(query) if ":list:select:" in value)
    await handle_admin_actions(query, callback.removeprefix("admin:"), context, config, db)
    text = query.edit_message_text.await_args.args[0]
    assert "A &amp; B" in text
    assert f"Current &amp; Spirit [{spirit['id']}]" in text
    assert ("є активним" if language == "uk" else "is active") in text


def test_campaign_modifier_locales_cover_admin_entry_and_wizard() -> None:
    manager = I18nManager(_config())

    assert manager.get_translator("en")(
        "admin_panel", "campaign_modifiers"
    ) == "✳️ Conditional modifiers"
    assert manager.get_translator("uk")(
        "admin_panel", "campaign_modifiers"
    ) == "✳️ Умовні модифікатори"
    assert "Попередній перегляд" in manager.get_translator("uk")(
        "campaign_modifiers", "preview_header"
    )


@pytest.mark.anyio("asyncio")
async def test_campaign_modifier_full_create_edit_toggle_delete_lifecycle(tmp_path) -> None:
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A"))
    db.create_country("B", _country("B"))
    context = _context(config, db)
    query = _query()
    message = _message()

    await handle_admin_actions(query, "campaign_modifiers", context, config, db)
    assert "admin:campaign_modifiers:new" in _callbacks(query)

    await handle_admin_actions(
        query, "campaign_modifiers:new", context, config, db
    )
    assert context.user_data["awaiting_input"]["handler"] == "campaign_modifier_name"
    await _apply_campaign_modifier_name(context, db, "Happy industry", message)
    assert "admin:campaign_modifiers:target_mode:one" in _bot_callbacks(context)

    await handle_admin_actions(
        query, "campaign_modifiers:target_mode:one", context, config, db
    )
    country_callback = next(
        callback
        for callback in _callbacks(query)
        if callback.startswith("admin:campaign_modifiers:targets:select:")
    )
    await handle_admin_actions(
        query, country_callback.removeprefix("admin:"), context, config, db
    )
    key_callbacks = [
        callback
        for callback in _callbacks(query)
        if callback.startswith("admin:campaign_modifiers:keys:select:")
    ]
    assert len(key_callbacks) == len(SUPPORTED_MODIFIER_KEYS)
    token_values = context.user_data["admin_state"]["keyboard_tokens"][
        "admin:campaign_modifiers:keys"
    ]["values"]
    assert set(token_values.values()) == set(SUPPORTED_MODIFIER_KEYS)
    assert "income_multiplier" not in token_values.values()

    await handle_admin_actions(
        query, key_callbacks[0].removeprefix("admin:"), context, config, db
    )
    assert context.user_data["awaiting_input"]["handler"] == (
        "campaign_modifier_multiplier"
    )
    await _apply_campaign_modifier_multiplier(context, db, 2.0, message)
    await _apply_campaign_modifier_conditions(
        context,
        db,
        "happiness >= 100\nglobal.tension < 10\nB.money >= 0\nat war",
        message,
    )
    assert db.list_campaign_modifiers() == []
    assert "Preview before save" in context.bot.edit_message_text.await_args.kwargs[
        "text"
    ]

    await handle_admin_actions(
        query, "campaign_modifiers:preview:save", context, config, db
    )
    saved = db.list_campaign_modifiers()[0]
    assert saved["name"] == "Happy industry"
    assert saved["target_mode"] == "one"
    assert saved["target_countries"] == ["A"]
    assert saved["modifier_key"] == "factory_production"
    assert saved["multiplier"] == 2.0

    await handle_admin_actions(
        query, "campaign_modifiers:detail:toggle", context, config, db
    )
    assert db.get_campaign_modifier(saved["id"])["enabled"] is False

    await handle_admin_actions(
        query, "campaign_modifiers:detail:edit", context, config, db
    )
    await _apply_campaign_modifier_name(context, db, "Edited caps", message)
    assert context.user_data["admin_state"]["draft"]["id"] == saved["id"]
    await handle_admin_actions(
        query, "campaign_modifiers:target_mode:all", context, config, db
    )
    key_values = context.user_data["admin_state"]["keyboard_tokens"][
        "admin:campaign_modifiers:keys"
    ]["values"]
    token = next(
        token
        for token, value in key_values.items()
        if value == "division_cap_multiplier"
    )
    await handle_admin_actions(
        query,
        f"campaign_modifiers:keys:select:{token}",
        context,
        config,
        db,
    )
    await _apply_campaign_modifier_multiplier(context, db, 1.5, message)
    await _apply_campaign_modifier_conditions(context, db, "none", message)
    await handle_admin_actions(
        query, "campaign_modifiers:preview:save", context, config, db
    )
    edited = db.list_campaign_modifiers()
    assert len(edited) == 1
    assert edited[0]["id"] == saved["id"]
    assert edited[0]["name"] == "Edited caps"
    assert edited[0]["target_mode"] == "all"
    assert edited[0]["modifier_key"] == "division_cap_multiplier"

    await handle_admin_actions(
        query, "campaign_modifiers:detail:delete", context, config, db
    )
    assert db.get_campaign_modifier(saved["id"]) is not None
    assert "admin:campaign_modifiers:detail:delete_confirm" in _callbacks(query)
    await handle_admin_actions(
        query,
        "campaign_modifiers:detail:delete_confirm",
        context,
        config,
        db,
    )
    assert db.list_campaign_modifiers() == []


@pytest.mark.anyio("asyncio")
async def test_campaign_modifier_selected_targets_and_invalid_inputs(tmp_path) -> None:
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A"))
    db.create_country("B", _country("B"))
    context = _context(config, db)
    query = _query()
    message = _message()

    await handle_admin_actions(
        query, "campaign_modifiers:new", context, config, db
    )
    await _apply_campaign_modifier_name(context, db, "Selected", message)
    await handle_admin_actions(
        query, "campaign_modifiers:target_mode:selected", context, config, db
    )
    callbacks = [
        callback
        for callback in _callbacks(query)
        if callback.startswith("admin:campaign_modifiers:targets:toggle:")
    ]
    assert len(callbacks) == 2
    await handle_admin_actions(
        query, callbacks[0].removeprefix("admin:"), context, config, db
    )
    # Toggling A re-renders the selector, so B must use its new button.
    await handle_admin_actions(
        query, callbacks[1].removeprefix("admin:"), context, config, db
    )
    assert context.user_data["admin_state"]["draft"]["target_countries"] == ["A"]
    query.answer.assert_awaited_with("Country selection expired.", show_alert=True)
    current_b = next(
        button.callback_data
        for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row if button.text.endswith(" B")
    )
    await handle_admin_actions(
        query, current_b.removeprefix("admin:"), context, config, db
    )
    await handle_admin_actions(
        query, "campaign_modifiers:targets:done", context, config, db
    )
    key_callback = next(
        callback
        for callback in _callbacks(query)
        if callback.startswith("admin:campaign_modifiers:keys:select:")
    )
    await handle_admin_actions(
        query, key_callback.removeprefix("admin:"), context, config, db
    )

    await _apply_campaign_modifier_multiplier(context, db, float("nan"), message)
    assert context.user_data["awaiting_input"]["handler"] == (
        "campaign_modifier_multiplier"
    )
    await _apply_campaign_modifier_multiplier(context, db, 2, message)
    await _apply_campaign_modifier_conditions(context, db, "unsafe text", message)
    assert context.user_data["awaiting_input"]["handler"] == (
        "campaign_modifier_conditions"
    )
    await _apply_campaign_modifier_conditions(context, db, "none", message)
    await handle_admin_actions(
        query, "campaign_modifiers:preview:save", context, config, db
    )
    assert db.list_campaign_modifiers()[0]["target_countries"] == ["A", "B"]


@pytest.mark.anyio("asyncio")
async def test_tampered_modifier_key_stale_callbacks_and_authorization_are_safe(
    tmp_path,
) -> None:
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A"))
    context = _context(config, db)
    query = _query()
    message = _message()

    await handle_admin_actions(
        query, "campaign_modifiers:new", context, config, db
    )
    await _apply_campaign_modifier_name(context, db, "Tampered", message)
    await handle_admin_actions(
        query, "campaign_modifiers:target_mode:all", context, config, db
    )
    key_callback = next(
        callback
        for callback in _callbacks(query)
        if callback.startswith("admin:campaign_modifiers:keys:select:")
    )
    context.user_data["admin_state"].pop("keyboard_tokens")
    await handle_admin_actions(
        query, key_callback.removeprefix("admin:"), context, config, db
    )
    assert query.answer.await_args.kwargs["show_alert"] is True

    state = context.user_data["admin_state"]
    state["draft"].update(
        {
            "modifier_key": "income_multiplier",
            "multiplier": 2,
            "conditions": [],
        }
    )
    await handle_admin_actions(
        query, "campaign_modifiers:preview:save", context, config, db
    )
    assert db.list_campaign_modifiers() == []
    assert query.answer.await_args.kwargs["show_alert"] is True

    denied_context = _context(config, db)
    denied_query = _query(user_id=999)
    await handle_admin_actions(
        denied_query, "campaign_modifiers", denied_context, config, db
    )
    assert "admin_state" not in denied_context.user_data

    stale_context = _context(config, db)
    stale_context.user_data["awaiting_input"] = {
        "flow": "admin",
        "handler": "campaign_modifier_name",
    }
    await _apply_campaign_modifier_name(stale_context, db, "Late input", message)
    assert "awaiting_input" not in stale_context.user_data
