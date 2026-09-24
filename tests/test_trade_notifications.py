import asyncio
import importlib
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
main = importlib.import_module("bot.main")
trade_workflow = importlib.import_module("bot.telegram.trades")
i18n_module = importlib.import_module("bot.i18n")
database_module = importlib.import_module("bot.database")
models_module = importlib.import_module("bot.models")
utils_module = importlib.import_module("bot.utils")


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
        enable_i18n=True,
        default_language="en",
    )


def test_broadcast_trade_localizes_summary(tmp_path):
    config = _config()
    manager = i18n_module.I18nManager(config)
    db = database_module.Database(path=tmp_path / "db.json", default_language="uk")

    def seed(data):
        data.setdefault("players", {})["123"] = {"name": "Іван"}
        data.setdefault("players", {})["456"] = {"name": "Анна"}

    db.update(seed)

    trade = models_module.Trade(
        trade_id="1",
        from_country="Alpha",
        to_country="Bravo",
        offer_from={"steel": 3},
        offer_to={"oil": 1},
        signatures={
            "Alpha": {123: True},
            "Bravo": {456: False},
        },
        created_at=0.0,
        expires_at=100.0,
    )
    db.upsert_trade(trade.trade_id, utils_module.trade_to_record(trade))

    send_message = AsyncMock()
    send_message.return_value = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        message_id=1,
    )
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"db": db, "i18n": manager, "resource_emojis": {}},
        ),
        bot=SimpleNamespace(send_message=send_message),
    )

    snapshot = {
        "players": {
            "123": {"name": "Іван"},
            "456": {"name": "Анна"},
        },
        "countries": {
            "Alpha": {"flag": "🇦🇱", "name": "Alpha"},
            "Bravo": {"flag": "🇧🇷", "name": "Bravo"},
        },
    }

    asyncio.run(trade_workflow.broadcast_trade(context, trade, snapshot))

    send_calls = context.bot.send_message.await_args_list
    assert send_calls, "broadcast should send notifications"
    first_call = send_calls[0]
    text = first_call.kwargs["text"]
    assert "Надсилає" in text
    assert "Сталь" in text


def test_show_current_trades_lists_localized_summary(tmp_path):
    config = _config()
    manager = i18n_module.I18nManager(config)
    db = database_module.Database(path=tmp_path / "db.json", default_language="uk")

    def seed(data):
        data.setdefault("players", {})["123"] = {"name": "Іван"}

    db.update(seed)

    trade = models_module.Trade(
        trade_id="7",
        from_country="Alpha",
        to_country="Bravo",
        offer_from={"steel": 2},
        offer_to={},
        signatures={
            "Alpha": {123: True},
            "Bravo": {},
        },
        created_at=0.0,
        expires_at=200.0,
    )

    trade_record = utils_module.trade_to_record(trade)

    snapshot = {
        "players": {"123": {"name": "Іван", "registered": True, "countries": ["Alpha"]}},
        "countries": {
            "Alpha": {"flag": "🇦🇱", "name": "Alpha"},
            "Bravo": {"flag": "🇧🇷", "name": "Bravo"},
        },
        "trades": {trade.trade_id: trade_record},
    }

    query = SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        edit_message_text=AsyncMock(),
    )

    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={"db": db, "i18n": manager, "resource_emojis": {}},
        )
    )

    asyncio.run(
        trade_workflow.show_current_trades(query, context, snapshot)
    )

    edit_call = query.edit_message_text.await_args
    text = edit_call.args[0]
    assert "Надсилає" in text
    assert "Сталь" in text


def test_former_controller_notification_has_no_trade_action(tmp_path):
    config = _config()
    db = database_module.Database(path=tmp_path / "db.json", remote_mirror=None)
    for name in ("Alpha", "Bravo"):
        db.create_country(name, {"name": name, "resources": {"money": 100}, "players": []})
    db.register_player(123, "Former")
    db.register_player(456, "Other")
    db.add_player_country(123, "Alpha")
    db.add_player_country(456, "Bravo")
    trade = models_module.Trade(
        trade_id="9", from_country="Alpha", to_country="Bravo",
        offer_from={"money": 1}, offer_to={},
        signatures={"Alpha": {123: False}, "Bravo": {456: False}},
        created_at=0.0, expires_at=100.0,
        notifications=[{"chat_id": 123, "message_id": 1}, {"chat_id": 456, "message_id": 2}],
    )
    db.upsert_trade(trade.trade_id, utils_module.trade_to_record(trade))
    db.remove_player_country(123, "Alpha")
    edit = AsyncMock()
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"db": db, "i18n": i18n_module.I18nManager(config), "resource_emojis": {}}),
        bot=SimpleNamespace(edit_message_text=edit),
    )
    asyncio.run(trade_workflow.update_trade_notifications(context, trade))
    former_markup = edit.await_args_list[0].kwargs["reply_markup"]
    other_markup = edit.await_args_list[1].kwargs["reply_markup"]
    assert all(not button.callback_data.startswith("trade:sign:") for row in former_markup.inline_keyboard for button in row)
    assert any(button.callback_data.startswith("trade:sign:") for row in other_markup.inline_keyboard for button in row)
