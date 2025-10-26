import asyncio
import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
BOT_ROOT = PROJECT_ROOT / "bot"
if str(BOT_ROOT) not in sys.path:
    sys.path.append(str(BOT_ROOT))

MODULE_PATH = PROJECT_ROOT / "bot" / "main.py"
CONFIG_PATH = PROJECT_ROOT / "bot" / "config.py"

config_spec = importlib.util.spec_from_file_location("config", CONFIG_PATH)
assert config_spec and config_spec.loader
config_module = importlib.util.module_from_spec(config_spec)
sys.modules["config"] = config_module
config_spec.loader.exec_module(config_module)

spec = importlib.util.spec_from_file_location("bot.main", MODULE_PATH)
assert spec and spec.loader
main = importlib.util.module_from_spec(spec)
sys.modules["bot.main"] = main
spec.loader.exec_module(main)


ADMIN_ID = 12345
CHAT_ID = 999
MESSAGE_ID = 42


def _config():
    return config_module.BotConfig(
        bot_token="token",
        admins=[ADMIN_ID],
        registration_password=None,
        trade_timeout_seconds=300,
        rules={},
        resource_caps={},
        default_country={},
        default_modifiers=config_module.CountryModifiers(),
        purchase_prices=config_module.PurchasePrices(),
        purchase_price_modifiers=config_module.PurchasePriceModifiers(),
        resource_emojis={},
        countries=[],
        seed_countries=[],
        seed_players=[],
        seed_global_variables={},
    )


def _context():
    return SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={}))


def _query():
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=ADMIN_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
    )
    query.edit_message_text = AsyncMock()
    query.answer = AsyncMock()
    return query


def _seed_country(db, config, name="Testland"):
    country_data = {
        "name": name,
        "flag": "🏳️",
        "resources": {"money": 10, "steel": 5},
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": config.default_modifiers.dict(),
        "players": [],
    }
    db.create_country(name, country_data)

def test_give_resources_flow_prompts_for_amount(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json")
    _seed_country(db, config)

    context = _context()

    query = _query()
    asyncio.run(
        main.handle_admin_actions(query, "give_resources", context, config, db)  # type: ignore[attr-defined]
    )

    prompt = query.edit_message_text.call_args.args[0]
    assert "Select a country to give resources" in prompt
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    country_token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"resource_adjust:country:select:{country_token}",
            context,
            config,
            db,
        )
    )

    prompt = query.edit_message_text.call_args.args[0]
    assert "Select a resource (base or extra) to give for" in prompt
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    resource_token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"resource_adjust:resource:select:{resource_token}",
            context,
            config,
            db,
        )
    )

    instructions = query.edit_message_text.call_args.args[0]
    assert "Enter the amount to give for" in instructions
    assert "Send the value as a message." in instructions

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}


def test_give_all_flow_prompts_for_amount(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json")
    _seed_country(db, config)

    context = _context()

    query = _query()
    asyncio.run(
        main.handle_admin_actions(query, "give_all", context, config, db)  # type: ignore[attr-defined]
    )

    prompt = query.edit_message_text.call_args.args[0]
    assert "Select a base resource to give across eligible countries" in prompt
    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    resource_token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}

    query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query,
            f"resource_adjust:resource:select:{resource_token}",
            context,
            config,
            db,
        )
    )

    instructions = query.edit_message_text.call_args.args[0]
    assert "Enter the amount to give across eligible countries" in instructions
    assert "Send the value as a message." in instructions

    state = context.user_data.get("admin_state", {})
    assert state.get("message_context") == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}
