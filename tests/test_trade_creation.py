import asyncio
from copy import deepcopy
import importlib
import sys
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

from test_trade_multi_country import _database, _telegram_context, _query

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


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("trade_type", ["standard", "silent", "peace"])
@pytest.mark.parametrize("side", ["from", "to"])
@pytest.mark.parametrize("offers", [({}, {}), ({"money": 3}, {}), ({"money": 3, "steel": 7}, {"oil": 4, "ships": 2})])
async def test_amount_prompt_keeps_proposal_and_hides_recipient_stocks(tmp_path, language, side, offers, trade_type):
    db = _database(tmp_path)
    db.set_player_language(1, language)
    db.update(lambda state: state["countries"]["B"]["resources"].update(money=987654321))
    config, context = _telegram_context(db)
    query = _query()
    draft = trade_workflow.ensure_trade_draft(context, 1, "A")
    draft.update(target="B", type=trade_type, offer_from=deepcopy(offers[0]), offer_to=deepcopy(offers[1]))
    translator = context.application.bot_data["i18n"].get_translator(language)
    original = deepcopy(draft)
    for _ in range(2):  # Reopen overview and re-enter editing without losing either side.
        await trade_workflow.handle_trade_actions(query, ["creation"], context, config, db)
        expected = trade_workflow._trade_draft_description(context, draft, translator)
        with patch.object(trade_workflow, "regular_balance", wraps=trade_workflow.regular_balance) as balance:
            await trade_workflow.handle_trade_actions(query, ["resource", side, "money"], context, config, db)
            assert balance.call_count == (1 if side == "from" else 0)
        text = query.edit_message_text.await_args.args[0]
        assert translator("trade_draft", "type_" + trade_type) in text
        assert "<b>A</b>" in text and "<b>B</b>" in text and "🏳️" in text
        for offer in (draft["offer_from"], draft["offer_to"]):
            for resource, amount in offer.items():
                assert translator("resources", resource) in text and str(amount) in text
        assert text.startswith(expected + "\n\n━━━━━━━━━━\n")
        prompt = text.split("━━━━━━━━━━\n")[1]
        assert ("A" if side == "from" else "B") in prompt
        assert ("Side " if language == "en" else "Сторона ") + ("1" if side == "from" else "2") in prompt
        assert translator("resources", "money") in prompt
        assert "987654321" not in text
        assert ("20" in prompt) == (side == "from")
        assert query.edit_message_text.await_args.kwargs["reply_markup"] is None
        assert len(text) <= 4096
        awaiting = deepcopy(context.user_data["awaiting_amount"])
        for invalid in ["abc", "0", "-4"]:
            message = SimpleNamespace(text=invalid, reply_text=AsyncMock())
            await trade_workflow.handle_trade_amount_input(SimpleNamespace(message=message, effective_user=query.from_user), context)
            assert draft == original and context.user_data["awaiting_amount"] == awaiting
            assert "987654321" not in message.reply_text.await_args.args[0]
        message = SimpleNamespace(text="9", reply_text=AsyncMock())
        await trade_workflow.handle_trade_amount_input(SimpleNamespace(message=message, effective_user=query.from_user), context)
        assert context.user_data["trade_draft"] is draft
        assert draft["offer_from" if side == "from" else "offer_to"]["money"] == 9
        assert "awaiting_amount" not in context.user_data
        assert context.bot.edit_message_text.await_args.kwargs["text"] == trade_workflow._trade_draft_description(context, draft, translator)
        original = deepcopy(draft)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_amount_prompt_rejects_forgery_and_stale_input(tmp_path, language):
    db = _database(tmp_path)
    db.set_player_language(1, language)
    config, context = _telegram_context(db)
    draft = trade_workflow.ensure_trade_draft(context, 1, "A")
    draft["target"] = "B"
    original = deepcopy(draft)
    for parts, actor in [(["resource", "to", "private-extra"], 1), (["resource", "other", "money"], 1),
                         (["resource", "from", "money"], 3), (["resource", "to", "money"], 3)]:
        query = _query(actor)
        with patch.object(trade_workflow, "regular_balance", side_effect=AssertionError("Unauthorized balance lookup")):
            await trade_workflow.handle_trade_actions(query, parts, context, config, db)
        query.edit_message_text.assert_not_awaited()
        assert draft == original and "awaiting_amount" not in context.user_data
    query = _query()
    await trade_workflow.handle_trade_actions(query, ["resource", "to", "money"], context, config, db)
    draft["id"] = "replacement"
    message = SimpleNamespace(text="5", reply_text=AsyncMock())
    await trade_workflow.handle_trade_amount_input(SimpleNamespace(message=message, effective_user=query.from_user), context)
    assert draft["offer_to"] == {} and "awaiting_amount" not in context.user_data
    draft["id"] = original["id"]
    await trade_workflow.handle_trade_actions(query, ["resource", "to", "money"], context, config, db)
    await trade_workflow.handle_trade_amount_input(SimpleNamespace(message=message, effective_user=SimpleNamespace(id=3)), context)
    assert draft == original and "awaiting_amount" not in context.user_data


@pytest.mark.anyio
async def test_amount_prompt_html_and_length_safety(tmp_path):
    db = _database(tmp_path)
    db.create_country('C<&', {"name": 'C<&', "flag": "🏳️", "resources": {}, "players": []})
    config, context = _telegram_context(db)
    draft = trade_workflow.ensure_trade_draft(context, 1, "A")
    draft.update(target='C<&', offer_from={"money": 3}, offer_to={"steel": 4})
    query = _query()
    await trade_workflow.handle_trade_actions(query, ["resource", "to", "money"], context, config, db)
    text = query.edit_message_text.await_args.args[0]
    assert 'C<&' not in text and text.count('C&lt;&amp;') == 3
    assert query.edit_message_text.await_args.kwargs["parse_mode"] == "HTML"
    draft["offer_from"] = {"money": 10 ** 4000}
    original = deepcopy(draft)
    query.edit_message_text.reset_mock()
    await trade_workflow.handle_trade_actions(query, ["resource", "to", "money"], context, config, db)
    query.edit_message_text.assert_not_awaited()
    assert "awaiting_amount" not in context.user_data and draft == original


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_sender_prompt_uses_regular_military_pool_and_revoked_owner_cannot_read(tmp_path, language):
    db = _database(tmp_path)
    db.set_player_language(1, language)
    db.update(lambda state: state["countries"]["A"].update(
        resources={**state["countries"]["A"]["resources"], "divisions": 47}, cap_exempt={"divisions": 19, "ships": 0}))
    config, context = _telegram_context(db)
    draft = trade_workflow.ensure_trade_draft(context, 1, "A")
    draft["target"] = "B"
    query = _query()
    await trade_workflow.handle_trade_actions(query, ["resource", "from", "divisions"], context, config, db)
    prompt = query.edit_message_text.await_args.args[0].split("━━━━━━━━━━\n")[1]
    assert "47" in prompt and "19" not in prompt and "66" not in prompt
    db.remove_player_country(1, "A")
    query.edit_message_text.reset_mock()
    with patch.object(trade_workflow, "regular_balance", side_effect=AssertionError("Revoked owner lookup")):
        await trade_workflow.handle_trade_actions(query, ["resource", "from", "divisions"], context, config, db)
    query.edit_message_text.assert_not_awaited()
    assert "awaiting_amount" not in context.user_data
