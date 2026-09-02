import asyncio
import importlib
import json
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
models_module = importlib.import_module("bot.models")
utils_module = importlib.import_module("bot.utils")
main = importlib.import_module("bot.main")

BotConfig = config_module.BotConfig
ResourceCapConfig = config_module.ResourceCapConfig
Database = main.Database
Country = models_module.Country
enforce_caps = utils_module.enforce_caps

ADMIN_ID = 999
CHAT_ID = 1001
MESSAGE_ID = 123


class DummyMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.entities = None
        self.caption_entities = None
        self.replies = []

    async def reply_text(self, text: str, **kwargs):
        self.replies.append({"text": text, "kwargs": kwargs})


def _config_with_caps():
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        resource_caps={
            "happiness": ResourceCapConfig(min=0, max=100),
        },
        enable_i18n=True,
        default_language="uk",
    )


def _context(config, db):
    manager = main.I18nManager(config)
    bot_data = {
        "config": config,
        "db": db,
        "resource_emojis": {},
        "resource_caps": db.get_resource_caps(),
        "i18n": manager,
    }
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data=bot_data),
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )


def _query():
    return SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


def _update(message):
    user = SimpleNamespace(id=ADMIN_ID)
    return SimpleNamespace(effective_user=user, message=message, effective_message=message, callback_query=None)


def test_config_resource_caps_parsing():
    cfg = BotConfig(
        bot_token="token",
        admins=[],
        resource_caps={
            "divisions_per_steel": 1.5,
            "ships": {"per_resource": {"oil": "2"}},
            "happiness": {"min": 0, "max": 100},
        },
    )

    caps = cfg.resource_caps
    assert "divisions" in caps
    assert pytest.approx(caps["divisions"].per_resource["steel"], rel=1e-6) == 1.5
    assert pytest.approx(caps["ships"].per_resource["oil"], rel=1e-6) == 2.0
    assert caps["happiness"].min == 0
    assert caps["happiness"].max == 100


def test_database_resource_caps_migration_and_updates(tmp_path):
    legacy_payload = {
        "resource_caps": {"divisions_per_steel": 2.0, "happiness": {"min": -10, "max": 110}},
    }
    db_path = tmp_path / "db.json"
    db_path.write_text(json.dumps(legacy_payload))

    db = Database(path=db_path)
    caps = db.get_resource_caps()
    assert caps["divisions"]["per_resource"]["steel"] == 2.0
    assert caps["happiness"]["min"] == -10
    assert caps["happiness"]["max"] == 110

    db.set_resource_cap("ships", {"per_resource": {"oil": 1.25}})
    caps = db.get_resource_caps()
    assert pytest.approx(caps["ships"]["per_resource"]["oil"], rel=1e-6) == 1.25

    assert db.delete_resource_cap("ships")
    caps = db.get_resource_caps()
    assert "ships" not in caps


def test_enforce_caps_with_generic_and_ratio_limits():
    country = Country(
        name="Testland",
        flag="🏳️",
        resources={
            "divisions": 20,
            "steel": 5,
            "ships": 9,
            "oil": 4,
            "happiness": 150,
            "money": -5,
        },
        extra_resources={},
        disabled_resources=[],
        modifiers={"division_cap_multiplier": 2.0, "ship_cap_multiplier": 0.5},
        players=[],
    )
    caps = {
        "divisions": {"max": 30, "per_resource": {"steel": 1.0}},
        "ships": {"per_resource": {"oil": 1.5}},
        "happiness": {"min": 0, "max": 100},
        "money": {"min": 0},
    }

    enforce_caps(country, caps)
    assert country.resources["divisions"] == 10
    assert country.resources["ships"] == 3
    assert country.resources["happiness"] == 100
    assert country.resources["money"] == 0


def test_admin_resource_caps_flow(tmp_path):
    config = _config_with_caps()
    db = Database(path=tmp_path / "db.json")
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    db.set_resource_cap("happiness", {"min": 0, "max": 100})
    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps", context, config, db))
    text = query.edit_message_text.call_args.args[0]
    translate = main._get_translator(context, ADMIN_ID)
    expected_heading = translate(
        "admin_resource_caps",
        "overview_heading",
        default="<b>Resource caps</b>",
    )
    assert expected_heading in text
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    add_callback = keyboard.inline_keyboard[-2][0].callback_data
    assert add_callback == "admin:resource_caps:add"

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps:add", context, config, db))
    awaiting = context.user_data.get("awaiting_input")
    assert awaiting["handler"] == "resource_caps_add"

    message = DummyMessage(text="uranium")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))
    caps = db.get_resource_caps()
    assert "uranium" in caps
    assert context.application.bot_data["resource_caps"].get("uranium") == {}
    assert "створено" in context.bot.edit_message_text.call_args.kwargs["text"]

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps:set_min", context, config, db))
    awaiting = context.user_data.get("awaiting_input")
    assert awaiting["handler"] == "resource_caps_set_min"

    message = DummyMessage(text="15")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))
    caps = db.get_resource_caps()
    assert caps["uranium"]["min"] == 15

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps:ratio:add", context, config, db))
    awaiting = context.user_data.get("awaiting_input")
    assert awaiting["handler"] == "resource_caps_ratio_add"

    message = DummyMessage(text="steel 2")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))
    caps = db.get_resource_caps()
    assert pytest.approx(caps["uranium"]["per_resource"]["steel"], rel=1e-6) == 2.0

    detail_call = context.bot.edit_message_text.call_args
    detail_keyboard = detail_call.kwargs["reply_markup"]
    ratio_callback = None
    for row in detail_keyboard.inline_keyboard:
        button = row[0]
        if button.callback_data.startswith("admin:resource_caps:ratio:select"):
            assert "🔩 Сталь" in button.text
            assert "Steel" not in button.text
            ratio_callback = button.callback_data
            break
    assert ratio_callback is not None

    query = _query()
    asyncio.run(
        main.handle_admin_actions(
            query,
            ratio_callback[len("admin:"):],
            context,
            config,
            db,
        )
    )

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps:ratio:edit", context, config, db))
    awaiting = context.user_data.get("awaiting_input")
    assert awaiting["handler"] == "resource_caps_ratio_update"

    message = DummyMessage(text="3.5")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))
    caps = db.get_resource_caps()
    assert pytest.approx(caps["uranium"]["per_resource"]["steel"], rel=1e-6) == 3.5

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps:ratio:remove", context, config, db))
    caps = db.get_resource_caps()
    assert "steel" not in caps["uranium"].get("per_resource", {})


def test_resource_cap_name_validation_is_localized(tmp_path):
    config = _config_with_caps()
    db = Database(path=tmp_path / "db.json")
    db.register_player(ADMIN_ID, name="Admin")
    db.set_player_language(ADMIN_ID, "uk")
    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps:add", context, config, db))
    message = DummyMessage(text="!!!")

    asyncio.run(main.handle_text_message(_update(message), context))

    assert message.replies[0]["text"] == (
        "Вкажіть назву ресурсу, використовуючи літери, цифри або підкреслення."
    )
