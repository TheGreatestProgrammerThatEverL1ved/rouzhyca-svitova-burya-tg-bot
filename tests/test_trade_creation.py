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
trade_workflow = importlib.import_module("bot.telegram.trades")
i18n_module = importlib.import_module("bot.i18n")
database_module = importlib.import_module("bot.database")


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


def test_trade_draft_description_localized():
    config = _config()
    manager = i18n_module.I18nManager(config)
    translator = manager.get_translator("uk")
    draft = {
        "origin": "Alpha",
        "target": "Bravo",
        "offer_from": {"steel": 5},
        "offer_to": {},
    }
    context = SimpleNamespace(application=None)

    description = trade_workflow._trade_draft_description(
        context, draft, translator
    )

    assert "Чернетка угоди" in description
    assert "Сталь" in description


def test_handle_trade_amount_input_refreshes_localized_keyboard(tmp_path):
    config = _config()
    manager = i18n_module.I18nManager(config)
    db = database_module.Database(path=tmp_path / "db.json", default_language="uk")
    user_id = 42

    draft = {
        "actor": user_id,
        "id": "test-draft",
        "origin": "Alpha",
        "target": "Bravo",
        "offer_from": defaultdict(int),
        "offer_to": defaultdict(int),
    }
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"i18n": manager, "db": db, "resource_emojis": {}}),
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
        user_data={
            "awaiting_amount": {"side": "from", "resource": "steel", "draft_id": "test-draft", "actor": user_id},
            "trade_draft": draft,
            "trade_message": {"chat_id": 1, "message_id": 2},
        },
    )
    message = SimpleNamespace(
        text="5",
        reply_text=AsyncMock(),
    )
    update = SimpleNamespace(
        message=message,
        effective_user=SimpleNamespace(id=user_id),
    )

    asyncio.run(trade_workflow.handle_trade_amount_input(update, context))

    assert context.user_data.get("awaiting_amount") is None

    resource_ack = message.reply_text.await_args.args[0]
    assert "🔩" in resource_ack
    assert "Сталь" in resource_ack

    edit_call = context.bot.edit_message_text.await_args
    edited_text = edit_call.kwargs["text"]
    assert "Чернетка угоди" in edited_text
    assert "Сталь" in edited_text

    keyboard = edit_call.kwargs["reply_markup"]
    first_button = keyboard.inline_keyboard[0][0]
    assert first_button.text == "➕ Сторона 1"
