import asyncio
import importlib.util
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
MAIN_PATH = BOT_ROOT / "main.py"
MODELS_PATH = BOT_ROOT / "models.py"

config_spec = importlib.util.spec_from_file_location("config", CONFIG_PATH)
assert config_spec and config_spec.loader
config_module = importlib.util.module_from_spec(config_spec)
sys.modules["config"] = config_module
config_spec.loader.exec_module(config_module)

main_spec = importlib.util.spec_from_file_location("bot.main", MAIN_PATH)
assert main_spec and main_spec.loader
main = importlib.util.module_from_spec(main_spec)
sys.modules["bot.main"] = main
main_spec.loader.exec_module(main)

models_spec = importlib.util.spec_from_file_location("models", MODELS_PATH)
assert models_spec and models_spec.loader
models_module = importlib.util.module_from_spec(models_spec)
sys.modules["models"] = models_module
models_spec.loader.exec_module(models_module)

Database = main.Database
BotConfig = config_module.BotConfig
Country = models_module.Country

ADMIN_ID = 111
CHAT_ID = 555
MESSAGE_ID = 42


class DummyMessage:
    def __init__(self, text: str = "") -> None:
        self.text = text
        self.replies = []

    async def reply_text(self, text: str, **kwargs):
        self.replies.append({"text": text, "kwargs": kwargs})


def _config() -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        rules={
            "double_money_on_full_happiness": {
                "enabled": True,
                "modifiers": {"multiplier": 2.0, "happiness_threshold": 100},
            }
        },
    )


def _context(config, db):
    bot_data = {"config": config, "db": db, "rules": db.snapshot().get("rules", {})}
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data=bot_data),
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )


def _query():
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )
    return query


def _update(message: DummyMessage):
    user = SimpleNamespace(id=ADMIN_ID, full_name="Admin")
    return SimpleNamespace(effective_user=user, message=message, effective_message=message, callback_query=None)


def _country():
    return Country(
        name="Testland",
        flag="🏳️",
        resources={
            "money": 0,
            "happiness": 100,
            "factories": 2,
            "military_factories": 0,
            "shipyards": 0,
            "divisions": 0,
            "ships": 0,
            "steel": 0,
            "oil": 0,
        },
        extra_resources={},
        disabled_resources=[],
        modifiers={},
    )


def _extract_rule_token(keyboard):
    return keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]


def _strip_admin_prefix(callback: str) -> str:
    return callback[len("admin:") :] if callback.startswith("admin:") else callback


def test_admin_rules_toggle_updates_production(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    main.initialise_from_config(config, db)

    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "rules", context, config, db))
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    rule_token = _extract_rule_token(keyboard)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, f"rules:select:{rule_token}", context, config, db))
    detail_keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    toggle_callback = detail_keyboard.inline_keyboard[0][0].callback_data

    query = _query()
    asyncio.run(
        main.handle_admin_actions(
            query,
            _strip_admin_prefix(toggle_callback),
            context,
            config,
            db,
        )
    )

    snapshot = db.snapshot()
    rule_entry = snapshot.get("rules", {}).get("double_money_on_full_happiness")
    assert rule_entry and rule_entry.get("enabled") is False
    cached_rule = context.application.bot_data["rules"].get("double_money_on_full_happiness")
    assert cached_rule and cached_rule.get("enabled") is False

    country = _country()
    money, divisions, ships = main.calculate_production(country, context.application.bot_data["rules"])
    assert money == 100
    assert divisions == 0
    assert ships == 0


def test_admin_rule_modifier_edit_changes_multiplier(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json")
    main.initialise_from_config(config, db)

    context = _context(config, db)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, "rules", context, config, db))
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    rule_token = _extract_rule_token(keyboard)

    query = _query()
    asyncio.run(main.handle_admin_actions(query, f"rules:select:{rule_token}", context, config, db))
    detail_keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    modifier_callback = None
    for row in detail_keyboard.inline_keyboard:
        button = row[0]
        callback_data = getattr(button, "callback_data", "")
        label = getattr(button, "text", "")
        if "modifier" in callback_data and "multiplier" in label.lower():
            modifier_callback = callback_data
            break
    assert modifier_callback is not None

    query = _query()
    asyncio.run(
        main.handle_admin_actions(
            query,
            _strip_admin_prefix(modifier_callback),
            context,
            config,
            db,
        )
    )

    awaiting = context.user_data.get("awaiting_input")
    assert awaiting and awaiting.get("handler") == "rule_modifier"

    message = DummyMessage(text="3")
    update = _update(message)
    asyncio.run(main.handle_text_message(update, context))

    snapshot = db.snapshot()
    rule_entry = snapshot.get("rules", {}).get("double_money_on_full_happiness")
    assert rule_entry
    assert rule_entry.get("modifiers", {}).get("multiplier") == pytest.approx(3.0, rel=1e-6)
    cached_rule = context.application.bot_data["rules"].get("double_money_on_full_happiness")
    assert cached_rule
    assert cached_rule.get("modifiers", {}).get("multiplier") == pytest.approx(3.0, rel=1e-6)

    country = _country()
    money, _, _ = main.calculate_production(country, context.application.bot_data["rules"])
    assert money == 300
    assert context.user_data.get("awaiting_input") is None
    assert message.replies and "set to" in message.replies[-1]["text"].lower()
