import asyncio
import importlib
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
main = importlib.import_module("bot.main")
admin_countries = importlib.import_module("bot.telegram.admin_countries")
trade_workflow = importlib.import_module("bot.telegram.trades")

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
        enable_i18n=True,
        default_language="uk",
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
    manager = main.I18nManager(config)
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": db,
                "tradable_resources": db.list_tradable_resources(),
                "resource_emojis": {"uranium": "☢️"},
                "i18n": manager,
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
    db = main.Database(path=tmp_path / "db.json", default_language="uk")  # type: ignore[attr-defined]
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
            if "Уран" in button.text:
                uranium_button = button
                break
        if uranium_button:
            break

    assert uranium_button is not None
    assert "☢️ Уран" in uranium_button.text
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
    assert "<b>Торгові ресурси</b>" in overview_text
    assert "Зараз увімкнено:" in overview_text
    assert "увімкнено для торгівлі" in overview_text
    assert "💰 Фінанси" in overview_text
    assert "🔩 Сталь" in overview_text
    assert "☢️ Уран" in overview_text
    assert "enabled" not in overview_text.lower()
    assert "Money" not in overview_text
    assert "Steel" not in overview_text
    assert "Uranium" not in overview_text


def test_admin_countries_table_localizes_resource_labels(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", default_language="uk")  # type: ignore[attr-defined]
    db.update(
        lambda data: data.update(
            {
                "countries": {
                    "Testland": {
                        "name": "Testland",
                        "flag": "🏳️",
                        "resources": {"money": 5},
                        "extra_resources": {"uranium": 2},
                        "disabled_resources": ["steel"],
                        "modifiers": {},
                        "players": [],
                    }
                }
            }
        )
    )

    context = _context(db, config)
    query = _query()

    asyncio.run(
        admin_countries._admin_countries_table(
            query, config, db, context
        )
    )

    text = query.edit_message_text.await_args.args[0]
    assert "💰 Фінанси" in text
    assert "☢️ Уран" in text
    assert "🔩 Сталь" in text
    assert "<code>steel</code>" in text


def test_trade_resource_validation_respects_runtime_list(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json", default_language="uk")  # type: ignore[attr-defined]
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

    db.register_player(USER_ID)
    db.add_player_country(USER_ID, "Origin")
    context = _context(db, config)
    context.user_data["trade_draft"] = {
        "actor": USER_ID, "id": "draft",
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
        trade_workflow.handle_trade_actions(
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
        trade_workflow.handle_trade_actions(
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
