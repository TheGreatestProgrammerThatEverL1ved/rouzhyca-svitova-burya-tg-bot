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
BOT_ROOT = PROJECT_ROOT / "bot"
if str(BOT_ROOT) not in sys.path:
    sys.path.append(str(BOT_ROOT))

CONFIG_PATH = BOT_ROOT / "config.py"
DATABASE_PATH = BOT_ROOT / "database.py"
MODELS_PATH = BOT_ROOT / "models.py"
UTILS_PATH = BOT_ROOT / "utils.py"
MAIN_PATH = BOT_ROOT / "main.py"

config_spec = importlib.util.spec_from_file_location("config", CONFIG_PATH)
assert config_spec and config_spec.loader
config_module = importlib.util.module_from_spec(config_spec)
sys.modules["config"] = config_module
config_spec.loader.exec_module(config_module)

models_spec = importlib.util.spec_from_file_location("models", MODELS_PATH)
assert models_spec and models_spec.loader
models_module = importlib.util.module_from_spec(models_spec)
sys.modules["models"] = models_module
models_spec.loader.exec_module(models_module)

utils_spec = importlib.util.spec_from_file_location("bot.utils", UTILS_PATH)
assert utils_spec and utils_spec.loader
utils_module = importlib.util.module_from_spec(utils_spec)
sys.modules["bot.utils"] = utils_module
utils_spec.loader.exec_module(utils_module)

main_spec = importlib.util.spec_from_file_location("bot.main", MAIN_PATH)
assert main_spec and main_spec.loader
main = importlib.util.module_from_spec(main_spec)
sys.modules["bot.main"] = main
main_spec.loader.exec_module(main)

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
        self.replies = []

    async def reply_text(self, text: str, **kwargs):
        self.replies.append({"text": text, "kwargs": kwargs})


def _config_with_caps():
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        rules={},
        resource_caps={
            "happiness": ResourceCapConfig(min=0, max=100),
        },
    )


def _context(config, db):
    bot_data = {
        "config": config,
        "db": db,
        "resource_emojis": {},
        "resource_caps": db.get_resource_caps(),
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
        rules={},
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
        modifiers={"division_cap_multiplier": 2.0, "ship_cap_multiplier": 1.0},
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
    assert country.resources["ships"] == 6
    assert country.resources["happiness"] == 100
    assert country.resources["money"] == 0


def test_admin_resource_caps_flow(tmp_path):
    config = _config_with_caps()
    db = Database(path=tmp_path / "db.json")
    db.set_resource_cap("happiness", {"min": 0, "max": 100})
    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "resource_caps", context, config, db))
    text = query.edit_message_text.call_args.args[0]
    assert "Resource caps" in text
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
