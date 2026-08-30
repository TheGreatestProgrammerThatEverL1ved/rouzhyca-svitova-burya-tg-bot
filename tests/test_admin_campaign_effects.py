from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.telegram.admin_campaign_effects import (
    _apply_campaign_effect_changes,
    _apply_campaign_effect_conditions,
    _apply_campaign_effect_end,
    _apply_campaign_effect_every,
    _apply_campaign_effect_name,
    _apply_campaign_effect_start,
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
        "resources": {"money": 0},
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


def test_campaign_effect_locales_cover_the_admin_entry_and_wizard():
    manager = I18nManager(_config())

    assert manager.get_translator("en")(
        "admin_panel", "campaign_effects"
    ) == "⏱️ Scheduled effects"
    assert manager.get_translator("uk")(
        "admin_panel", "campaign_effects"
    ) == "⏱️ Заплановані ефекти"
    assert "Попередній перегляд" in manager.get_translator("uk")(
        "campaign_effects", "preview_header"
    )


@pytest.mark.anyio("asyncio")
async def test_campaign_effect_wizard_preview_save_toggle_edit_and_delete(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A"))
    context = _context(config, db)
    query = _query()
    message = _message()

    await handle_admin_actions(query, "campaign_effects", context, config, db)
    assert "admin:campaign_effects:new" in _callbacks(query)

    await handle_admin_actions(query, "campaign_effects:new", context, config, db)
    assert context.user_data["awaiting_input"]["handler"] == "campaign_effect_name"

    await _apply_campaign_effect_name(context, db, "Income pulse", message)
    assert "admin:campaign_effects:scope:country" in context.bot.edit_message_text.await_args.kwargs[
        "reply_markup"
    ].inline_keyboard[0][0].callback_data

    await handle_admin_actions(
        query, "campaign_effects:scope:country", context, config, db
    )
    await handle_admin_actions(
        query, "campaign_effects:target_mode:one", context, config, db
    )
    country_callback = next(
        callback
        for callback in _callbacks(query)
        if callback.startswith("admin:campaign_effects:targets:select:")
    )
    await handle_admin_actions(
        query, country_callback.removeprefix("admin:"), context, config, db
    )

    await _apply_campaign_effect_start(context, db, 2, message)
    await _apply_campaign_effect_end(context, db, "6", message)
    await _apply_campaign_effect_every(context, db, 2, message)
    await _apply_campaign_effect_conditions(
        context, db, "money >= 0\nglobal.tension < 10", message
    )
    await _apply_campaign_effect_changes(context, db, "money:25", message)

    assert db.list_scheduled_effects() == []
    preview_text = context.bot.edit_message_text.await_args.kwargs["text"]
    assert "Preview before save" in preview_text
    assert "Income pulse" in preview_text

    await handle_admin_actions(
        query, "campaign_effects:preview:save", context, config, db
    )
    saved = db.list_scheduled_effects()[0]
    assert saved["target_countries"] == ["A"]
    assert saved["start_move"] == 2
    assert saved["end_move"] == 6
    assert saved["every_moves"] == 2
    assert saved["resource_changes"] == {"money": 25}

    await handle_admin_actions(
        query, "campaign_effects:detail:toggle", context, config, db
    )
    assert db.get_scheduled_effect(saved["id"])["enabled"] is False

    await handle_admin_actions(
        query, "campaign_effects:detail:edit", context, config, db
    )
    await _apply_campaign_effect_name(context, db, "Edited pulse", message)
    assert context.user_data["admin_state"]["draft"]["id"] == saved["id"]

    await handle_admin_actions(
        query, "campaign_effects:scope:global", context, config, db
    )
    await _apply_campaign_effect_start(context, db, 3, message)
    await _apply_campaign_effect_end(context, db, "none", message)
    await _apply_campaign_effect_every(context, db, 3, message)
    await _apply_campaign_effect_conditions(context, db, "none", message)
    await _apply_campaign_effect_changes(context, db, "tension:-1", message)
    await handle_admin_actions(
        query, "campaign_effects:preview:save", context, config, db
    )
    edited = db.list_scheduled_effects()
    assert len(edited) == 1
    assert edited[0]["id"] == saved["id"]
    assert edited[0]["name"] == "Edited pulse"
    assert edited[0]["scope"] == "global"
    assert edited[0]["global_changes"] == {"tension": -1}

    await handle_admin_actions(
        query, "campaign_effects:detail", context, config, db
    )
    await handle_admin_actions(
        query, "campaign_effects:detail:delete", context, config, db
    )
    assert db.get_scheduled_effect(saved["id"]) is not None
    assert "admin:campaign_effects:detail:delete_confirm" in _callbacks(query)

    await handle_admin_actions(
        query, "campaign_effects:detail:delete_confirm", context, config, db
    )
    assert db.list_scheduled_effects() == []


@pytest.mark.anyio("asyncio")
async def test_campaign_effect_global_flow_and_invalid_input_stays_in_wizard(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "database.json")
    context = _context(config, db)
    query = _query()
    message = _message()

    await handle_admin_actions(query, "campaign_effects:new", context, config, db)
    await _apply_campaign_effect_name(context, db, "Tension", message)
    await handle_admin_actions(
        query, "campaign_effects:scope:global", context, config, db
    )
    await _apply_campaign_effect_start(context, db, 1, message)
    await _apply_campaign_effect_end(context, db, "none", message)
    await _apply_campaign_effect_every(context, db, 1, message)

    await _apply_campaign_effect_conditions(context, db, "money > 0", message)
    message.reply_text.assert_awaited()
    assert context.user_data["awaiting_input"]["handler"] == "campaign_effect_conditions"

    await _apply_campaign_effect_conditions(
        context, db, "global.tension >= 0", message
    )
    await _apply_campaign_effect_changes(context, db, "move_number:1", message)
    assert context.user_data["awaiting_input"]["handler"] == "campaign_effect_changes"

    await _apply_campaign_effect_changes(context, db, "tension:3", message)
    await handle_admin_actions(
        query, "campaign_effects:preview:save", context, config, db
    )
    saved = db.list_scheduled_effects()[0]
    assert saved["scope"] == "global"
    assert saved["global_changes"] == {"tension": 3}


@pytest.mark.anyio("asyncio")
async def test_campaign_effect_stale_token_is_safe_and_non_admin_is_rejected(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_scheduled_effect(
        {
            "name": "Effect",
            "enabled": True,
            "scope": "global",
            "target_mode": None,
            "target_countries": [],
            "start_move": 1,
            "end_move": None,
            "every_moves": 1,
            "conditions": [],
            "resource_changes": {},
            "global_changes": {"tension": 1},
        }
    )
    context = _context(config, db)
    query = _query()

    await handle_admin_actions(query, "campaign_effects", context, config, db)
    detail_callback = next(
        callback for callback in _callbacks(query) if ":list:select:" in callback
    )
    await handle_admin_actions(
        query, detail_callback.removeprefix("admin:"), context, config, db
    )
    assert context.user_data["admin_state"]["selected_effect_id"]
    assert "Effect" in query.edit_message_text.await_args.args[0]

    await handle_admin_actions(query, "campaign_effects:list", context, config, db)
    stale_callback = next(
        callback for callback in _callbacks(query) if ":list:select:" in callback
    )
    context.user_data["admin_state"].pop("keyboard_tokens")

    await handle_admin_actions(
        query, stale_callback.removeprefix("admin:"), context, config, db
    )

    query.answer.assert_awaited()
    assert query.answer.await_args.kwargs["show_alert"] is True

    denied_context = _context(config, db)
    denied_query = _query(user_id=999)
    await handle_admin_actions(
        denied_query, "campaign_effects", denied_context, config, db
    )
    assert "admin_state" not in denied_context.user_data
