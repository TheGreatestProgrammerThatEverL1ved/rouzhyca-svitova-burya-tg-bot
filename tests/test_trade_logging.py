import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock


PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
main = importlib.import_module("bot.main")
trade_workflow = importlib.import_module("bot.telegram.trades")
models = importlib.import_module("bot.models")


def _config():
    return config_module.BotConfig(
        bot_token="token",
        admins=[],
        registration_password=None,
        trade_timeout_seconds=300,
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


def _seed_country(db, name, resources):
    country_data = {
        "name": name,
        "flag": "🏳️",
        "resources": resources,
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": config_module.CountryModifiers().dict(),
        "players": [],
    }
    db.create_country(name, country_data)


def test_execute_trade_logs_audit(tmp_path):
    config = _config()
    db = main.Database(path=tmp_path / "db.json")
    first_country = "Alpha"
    second_country = "Bravo"
    _seed_country(db, first_country, {"steel": 5, "oil": 0})
    _seed_country(db, second_country, {"steel": 1, "oil": 3})

    trade = models.Trade(
        trade_id="T-1",
        from_country=first_country,
        to_country=second_country,
        offer_from={"steel": 2},
        offer_to={"oil": 1},
        signatures={first_country: {1: True}, second_country: {2: True}},
        created_at=0,
        expires_at=0,
        notifications=[],
    )
    db.upsert_trade(trade.trade_id, trade_workflow.trade_to_record(trade))

    logger_mock = Mock()
    trade_workflow.game_logger = logger_mock

    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "db": db,
                "config": config,
                "resource_emojis": {},
            }
        ),
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )

    asyncio.run(trade_workflow.execute_trade(context, config, db, trade))

    assert logger_mock.info.call_count == 2
    events = [call.kwargs["extra"]["event"] for call in logger_mock.info.call_args_list]
    assert {event["target_country"] for event in events} == {first_country, second_country}
    for event in events:
        assert event["metadata"]["trade_id"] == trade.trade_id
        assert event["action"] == "trade_execution"
