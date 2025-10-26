import asyncio
import importlib.util
import sys
from collections import defaultdict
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

ADMIN_ID = 999
CHAT_ID = 123
MESSAGE_ID = 456
USER_ID = 555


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
        resource_emojis={"uranium": "☢️"},
        tradable_resources=list(config_module.DEFAULT_TRADABLE_RESOURCES),
        countries=[],
        seed_countries=[],
        seed_players=[],
        seed_global_variables={},
    )


def _query(user_id=ADMIN_ID):
    query = SimpleNamespace(
        from_user=SimpleNamespace(id=user_id),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
    )
    query.edit_message_text = AsyncMock()
    query.answer = AsyncMock()
    return query


def _context(db, config):
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": db,
                "tradable_resources": db.list_tradable_resources(),
                "resource_emojis": {"uranium": "☢️"},
            }
        ),
    )


def _seed_country_with_extra(db):
    db.create_country(
        "Testland",
        {
            "name": "Testland",
            "flag": "🏳️",
            "resources": {"money": 10, "steel": 5},
            "extra_resources": {"uranium": 3},
            "disabled_resources": [],
            "modifiers": {},
            "players": [],
        },
    )


def test_admin_toggle_tradable_resource_updates_db_and_cache(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json")  # type: ignore[attr-defined]
    db.set_tradable_resources(["money", "steel"])
    _seed_country_with_extra(db)

    context = _context(db, config)
    query = _query()

    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            query, "tradable_resources", context, config, db
        )
    )

    keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    uranium_button = None
    for row in keyboard.inline_keyboard:
        for button in row:
            if "Uranium" in button.text:
                uranium_button = button
                break
        if uranium_button:
            break

    assert uranium_button is not None
    token = uranium_button.callback_data.split(":")[-1]

    toggle_query = _query()
    asyncio.run(
        main.handle_admin_actions(  # type: ignore[attr-defined]
            toggle_query,
            f"tradable_resources:toggle:{token}",
            context,
            config,
            db,
        )
    )

    updated = db.list_tradable_resources()
    assert "uranium" in updated
    assert context.application.bot_data["tradable_resources"] == updated

    overview_text = toggle_query.edit_message_text.call_args.args[0]
    assert "enabled" in overview_text.lower()


def test_trade_resource_validation_respects_runtime_list(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json")  # type: ignore[attr-defined]
    db.set_tradable_resources(["money"])
    db.update(
        lambda data: data.update(
            {
                "countries": {
                    "Origin": {"name": "Origin", "flag": "🏳️", "players": [USER_ID], "resources": {}, "extra_resources": {}, "disabled_resources": [], "modifiers": {}},
                    "Target": {"name": "Target", "flag": "🏳️", "players": [], "resources": {}, "extra_resources": {}, "disabled_resources": [], "modifiers": {}},
                },
                "players": {str(USER_ID): {"user_id": USER_ID, "country": "Origin"}},
            }
        )
    )

    context = _context(db, config)
    context.user_data["trade_draft"] = {
        "origin": "Origin",
        "target": "Target",
        "offer_from": defaultdict(int),
        "offer_to": defaultdict(int),
    }

    invalid_query = SimpleNamespace(
        from_user=SimpleNamespace(id=USER_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
    )
    invalid_query.edit_message_text = AsyncMock()
    invalid_query.answer = AsyncMock()

    asyncio.run(
        main.handle_trade_actions(  # type: ignore[attr-defined]
            invalid_query,
            ["resource", "from", "uranium"],
            context,
            config,
            db,
        )
    )

    invalid_query.answer.assert_called()
    assert "awaiting_amount" not in context.user_data

    db.set_tradable_resources(["money", "uranium"])
    context.application.bot_data["tradable_resources"] = ["money", "uranium"]

    valid_query = SimpleNamespace(
        from_user=SimpleNamespace(id=USER_ID),
        message=SimpleNamespace(chat_id=CHAT_ID, message_id=MESSAGE_ID),
    )
    valid_query.edit_message_text = AsyncMock()
    valid_query.answer = AsyncMock()

    asyncio.run(
        main.handle_trade_actions(  # type: ignore[attr-defined]
            valid_query,
            ["resource", "from", "uranium"],
            context,
            config,
            db,
        )
    )

    valid_query.answer.assert_not_called()
    assert context.user_data["awaiting_amount"]["resource"] == "uranium"
    assert context.user_data["trade_message"] == {"chat_id": CHAT_ID, "message_id": MESSAGE_ID}
