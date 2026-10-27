from __future__ import annotations

from copy import deepcopy
from html import unescape
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.domain.state_changes import (
    condition_is_supported,
    condition_key,
    condition_passes,
    conditions_pass,
)
from bot.i18n import I18nManager
from bot.telegram.admin_campaign_effects import _apply_campaign_effect_name
from bot.telegram.admin_campaign_modifiers import _apply_campaign_modifier_name
from bot.telegram.admin_decisions import (
    _apply_control_decision_description,
    _apply_control_decision_name,
)
from bot.telegram.admin_help import admin_help_text, topic_text
from bot.telegram.admin_router import handle_admin_actions


ADMIN_ID = 100


def _config(*, admins=None) -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID] if admins is None else admins,
        enable_i18n=True,
        default_language="en",
    )


def _country(name: str, **resources: int) -> dict:
    return {
        "name": name,
        "flag": "🏳️",
        "resources": resources or {"money": 0},
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": {},
        "players": [],
    }


def _context(config: BotConfig, db: Database):
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": db,
                "i18n": I18nManager(config),
                "resource_emojis": {},
                "resource_caps": db.get_resource_caps(),
            }
        ),
        user_data={},
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )


def _query(user_id: int = ADMIN_ID):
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


def _callbacks(mock: AsyncMock) -> list[str]:
    markup = mock.await_args.kwargs["reply_markup"]
    return [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    ]


def _help_destinations(mock, context):
    state = context.user_data["admin_state"]
    tokens = state["keyboard_tokens"]["help_topics"]["values"]
    return [state["help_session"]["back"] for callback in _callbacks(mock)
            if tokens.get(callback.rsplit(":", 1)[-1]) == "back"]


def test_localized_help_examples_match_the_real_condition_engine() -> None:
    manager = I18nManager(_config())
    english = manager.get_translator("en")
    ukrainian = manager.get_translator("uk")

    for topic in (
        "control_decisions",
        "campaign_effects",
        "campaign_modifiers",
        "resource_caps",
        "trade_access",
    ):
        en_text = admin_help_text(english, topic)
        uk_text = admin_help_text(ukrainian, topic)
        assert en_text != uk_text
        assert len(en_text) < 4096
        assert len(uk_text) < 4096
        assert "_normalise_condition_key" not in en_text + uk_text

    assert "Control Decisions" in admin_help_text(english, "control_decisions")
    assert "Контрольні рішення" in admin_help_text(
        ukrainian, "control_decisions"
    )
    decision_help = topic_text(english, "decision_changes")
    for change_example in ("money:100", "oil:-5", "global.tension:2"):
        assert change_example in decision_help
    assert "button editor" in decision_help
    assert "cross-country changes" in decision_help

    effect_help = topic_text(english, "campaign") + topic_text(english, "schedule_start") + topic_text(english, "conditions")
    assert "2, 5, 8" in effect_help
    assert "once per eligible move" in effect_help
    assert "one, selected or all" in effect_help

    modifier_help = admin_help_text(english, "campaign_modifiers")
    assert "multiply together" in modifier_help
    assert "not written into Base country modifiers" in modifier_help
    assert "income_multiplier" not in modifier_help

    cap_help = topic_text(english, "ratios")
    assert "tightest limit wins" in cap_help
    assert "lower effective maximum wins" in cap_help
    assert "steel 20" in cap_help

    condition_help = unescape(effect_help)
    examples = (
        "happiness >= 100",
        "global.tension >= 3",
        "Germany.oil < 10",
        "France.money < Germany.money",
        "at war",
        "at war with Germany",
    )
    state = {
        "countries": {
            "France": _country("France", happiness=100, money=20),
            "Germany": _country("Germany", oil=5, money=100),
        },
        "global_variables": {"tension": 3, "move_number": 5},
        "wars": {
            "war": {
                "countries": ["France", "Germany"],
                "ended_at": None,
            }
        },
    }
    for example in examples:
        assert example in condition_help
        assert condition_is_supported(example)
        assert condition_passes(example, state, "France")
    assert conditions_pass({"conditions": list(examples)}, state, "France")
    assert condition_passes("gErMaNy.oil < 10", state, "France")
    assert not condition_passes("Missing.oil < 10", state, "France")
    assert condition_key("Heavy Industry") == condition_key("heavy-industry")
    assert condition_key("heavy-industry") == condition_key("heavy_industry")

    assert condition_is_supported("global.tension >= 3", global_only=True)
    for invalid_global in (
        "happiness >= 100",
        "Germany.oil < 10",
        "France.money < Germany.money",
        "at war",
        "at war with Germany",
    ):
        assert not condition_is_supported(invalid_global, global_only=True)

    for unsupported_semantics in (
        "happiness >= 100 or oil < 10",
        "money + 10 > 20",
        "__import__('os') == 1",
    ):
        assert not condition_passes(unsupported_semantics, state, "France")


@pytest.mark.anyio("asyncio")
async def test_contextual_help_is_reachable_and_preserves_feature_state(
    tmp_path,
) -> None:
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country("France", _country("France", money=20, happiness=100))
    db.create_country("Germany", _country("Germany", money=100, oil=5))
    db.set_resource_cap("divisions", {"per_resource": {"steel": 1.5}})
    context = _context(config, db)
    query = _query()
    message = _message()

    await handle_admin_actions(query, "campaign_effects", context, config, db)
    assert "admin:campaign_effects:help:list" in _callbacks(
        query.edit_message_text
    )
    await handle_admin_actions(
        query, "campaign_effects:new", context, config, db
    )
    await _apply_campaign_effect_name(context, db, "Pulse", message)
    assert "admin:campaign_effects:help:scope" in _callbacks(
        context.bot.edit_message_text
    )
    effect_draft = deepcopy(context.user_data["admin_state"]["draft"])
    await handle_admin_actions(
        query, "campaign_effects:help:scope", context, config, db
    )
    assert context.user_data["admin_state"]["draft"] == effect_draft
    assert "awaiting_input" not in context.user_data
    assert _help_destinations(query.edit_message_text, context) == [
        "admin:campaign_effects:scope"
    ]
    await handle_admin_actions(
        query, "campaign_effects:scope", context, config, db
    )
    assert context.user_data["admin_state"]["draft"] == effect_draft

    await handle_admin_actions(
        query, "campaign_modifiers", context, config, db
    )
    assert "admin:campaign_modifiers:help:list" in _callbacks(
        query.edit_message_text
    )
    await handle_admin_actions(
        query, "campaign_modifiers:new", context, config, db
    )
    await _apply_campaign_modifier_name(context, db, "Happy factories", message)
    assert "admin:campaign_modifiers:help:target_mode" in _callbacks(
        context.bot.edit_message_text
    )
    modifier_draft = deepcopy(context.user_data["admin_state"]["draft"])
    await handle_admin_actions(
        query, "campaign_modifiers:help:target_mode", context, config, db
    )
    assert context.user_data["admin_state"]["draft"] == modifier_draft
    assert _help_destinations(query.edit_message_text, context) == [
        "admin:campaign_modifiers:target_mode"
    ]
    await handle_admin_actions(
        query, "campaign_modifiers:target_mode", context, config, db
    )
    assert context.user_data["admin_state"]["draft"] == modifier_draft

    await handle_admin_actions(query, "resource_caps", context, config, db)
    cap_callback = next(
        callback
        for callback in _callbacks(query.edit_message_text)
        if callback.startswith("admin:resource_caps:select:")
    )
    assert "admin:resource_caps:help:list" in _callbacks(
        query.edit_message_text
    )
    await handle_admin_actions(
        query, cap_callback.removeprefix("admin:"), context, config, db
    )
    assert "admin:resource_caps:help:detail" in _callbacks(
        query.edit_message_text
    )
    selected_resource = context.user_data["admin_state"]["resource"]
    await handle_admin_actions(
        query, "resource_caps:help:detail", context, config, db
    )
    assert context.user_data["admin_state"]["resource"] == selected_resource
    assert _help_destinations(query.edit_message_text, context) == ["admin:resource_caps:detail"]
    await handle_admin_actions(
        query, "resource_caps:detail", context, config, db
    )
    assert context.user_data["admin_state"]["resource"] == selected_resource

    await handle_admin_actions(
        query, "control_decisions", context, config, db
    )
    country_callback = next(
        callback
        for callback in _callbacks(query.edit_message_text)
        if callback.startswith("admin:control_decisions:country:select:")
    )
    await handle_admin_actions(
        query, country_callback.removeprefix("admin:"), context, config, db
    )
    assert "admin:control_decisions:help:list" in _callbacks(
        query.edit_message_text
    )
    await handle_admin_actions(
        query, "control_decisions:add", context, config, db
    )
    await _apply_control_decision_name(context, db, "Mobilize", message)
    await _apply_control_decision_description(context, db, "Prepare", message)
    assert "admin:control_decisions:help:editor" in _callbacks(
        context.bot.edit_message_text
    )
    decision_draft = deepcopy(
        context.user_data["admin_state"]["pending_decision"]
    )
    await handle_admin_actions(
        query, "control_decisions:help:editor", context, config, db
    )
    assert (
        context.user_data["admin_state"]["pending_decision"]
        == decision_draft
    )
    assert _help_destinations(query.edit_message_text, context) == [
        "admin:control_decisions:changes:editor"
    ]
    await handle_admin_actions(
        query, "control_decisions:changes:editor", context, config, db
    )
    assert (
        context.user_data["admin_state"]["pending_decision"]
        == decision_draft
    )


@pytest.mark.anyio("asyncio")
async def test_help_authorization_and_expired_workflows_are_safe(tmp_path) -> None:
    denied_config = _config(admins=[])
    denied_db = Database(path=tmp_path / "denied.json")
    denied_context = _context(denied_config, denied_db)
    denied_query = _query()
    await handle_admin_actions(
        denied_query,
        "campaign_effects:help:list",
        denied_context,
        denied_config,
        denied_db,
    )
    assert "admin_state" not in denied_context.user_data
    denied_query.edit_message_text.assert_awaited_once()

    config = _config()
    for action in (
        "campaign_effects:help:scope",
        "campaign_modifiers:help:target_mode",
        "control_decisions:help:editor",
        "resource_caps:help:detail",
    ):
        db = Database(path=tmp_path / f"{action.split(':')[0]}-{len(action)}.json")
        context = _context(config, db)
        query = _query()

        await handle_admin_actions(query, action, context, config, db)

        query.answer.assert_awaited()
        assert query.answer.await_args.kwargs["show_alert"] is True
        query.edit_message_text.assert_awaited()
        assert "awaiting_input" not in context.user_data


@pytest.mark.anyio("asyncio")
async def test_every_contextual_help_callback_is_routed(tmp_path) -> None:
    config = _config()
    db = Database(path=tmp_path / "database.json")
    db.create_country("France", _country("France", money=20))
    effect = db.create_scheduled_effect(
        {
            "name": "Pulse",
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
    modifier = db.create_campaign_modifier(
        {
            "name": "Factories",
            "enabled": True,
            "target_mode": "all",
            "target_countries": [],
            "modifier_key": "factory_production",
            "multiplier": 2,
            "conditions": [],
        }
    )
    context = _context(config, db)
    query = _query()

    list_routes = (
        ("campaign_effects:help:list", "admin:campaign_effects:list"),
        ("campaign_modifiers:help:list", "admin:campaign_modifiers:list"),
        ("resource_caps:help:list", "admin:resource_caps"),
    )
    for action, expected_back in list_routes:
        await handle_admin_actions(query, action, context, config, db)
        assert _help_destinations(query.edit_message_text, context) == [expected_back]

    context.user_data["admin_state"] = {"selected_effect_id": effect["id"]}
    await handle_admin_actions(
        query, "campaign_effects:help:detail", context, config, db
    )
    assert _help_destinations(query.edit_message_text, context) == [
        "admin:campaign_effects:detail"
    ]

    context.user_data["admin_state"] = {
        "selected_modifier_id": modifier["id"]
    }
    await handle_admin_actions(
        query, "campaign_modifiers:help:detail", context, config, db
    )
    assert _help_destinations(query.edit_message_text, context) == [
        "admin:campaign_modifiers:detail"
    ]

    context.user_data["admin_state"] = {
        "flow": "control_decisions",
        "country": "France",
    }
    await handle_admin_actions(
        query, "control_decisions:help:list", context, config, db
    )
    assert _help_destinations(query.edit_message_text, context) == [
        "admin:control_decisions:list"
    ]
