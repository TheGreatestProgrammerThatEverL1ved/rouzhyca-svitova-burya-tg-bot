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
    db = database_module.Database(path=tmp_path / "db.json", default_language="uk", remote_mirror=None)
    db.create_country("Alpha", {"name": "Alpha", "resources": {"steel": 10}})
    db.create_country("Bravo", {"name": "Bravo"})
    db.register_player(42, name="Player")
    db.assign_player(42, "Alpha")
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
        assert {tuple(action) for action in context.user_data["trade_ui"]["actions"].values()} == {
            ("remove", side, "money"), ("creation",), ("cancel",)}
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


@pytest.mark.parametrize("trade_type", ["peace", "standard", "silent", "Peace", "political"])
@pytest.mark.parametrize("offers", [({}, {}), ({"money": 3}, {}), ({}, {"money": 2}),
                                    ({"money": 3}, {"money": 2})])
def test_offer_policy_at_ui_service_and_domain_boundaries(tmp_path, trade_type, offers):
    from bot.application.trades import TradeService
    from bot.domain.trades import validate_trade
    from bot.models import Trade

    db = _database(tmp_path)
    db.update(lambda state: state["countries"]["B"]["resources"].update(money=10))
    left, right = offers
    valid = trade_type in {"peace", "standard", "silent"} and (bool(left or right) or trade_type == "peace")
    draft = {"origin": "A", "target": "B", "type": trade_type,
             "offer_from": left, "offer_to": right}
    assert trade_workflow._trade_send_enabled(draft) is valid
    trade = Trade("probe", "A", "B", left, right, {}, 1, 40, trade_type=trade_type)
    assert (validate_trade(db.snapshot(), trade) is None) is valid
    before, before_bytes = db.snapshot(), db.path.read_bytes()
    kwargs = dict(actor_user_id=1, from_country="A", to_country="B", offer_from=left,
                  offer_to=right, trade_type=trade_type, timeout_seconds=30)
    if valid:
        created = TradeService(db, clock=lambda: 10).create(**kwargs)
        assert created.offer_from == left and created.offer_to == right
    else:
        with pytest.raises(ValueError, match="invalid_offers|invalid_trade"):
            TradeService(db).create(**kwargs)
        assert db.snapshot() == before and db.path.read_bytes() == before_bytes


@pytest.mark.parametrize("invalid", [None, [], "", 0, False, [("money", 1)],
                                     {"money": 0}, {"money": -1}, {"money": True},
                                     {"money": 1.5}, {"money": "2"}, {"": 1}, {7: 1},
                                     {"cap_exempt.divisions": 1}])
@pytest.mark.parametrize("side", ["offer_from", "offer_to"])
def test_malformed_peace_offers_are_never_coerced_to_white_peace(tmp_path, invalid, side):
    from bot.application.trades import TradeService
    from bot.domain.trades import validate_trade
    from bot.models import Trade

    db = _database(tmp_path)
    offers = {"offer_from": {}, "offer_to": {}, side: invalid}
    draft = {"origin": "A", "target": "B", "type": "peace", **offers}
    assert trade_workflow._trade_send_enabled(draft) is False
    trade = Trade("bad", "A", "B", offers["offer_from"], offers["offer_to"], {}, 1, 40, trade_type="peace")
    assert validate_trade(db.snapshot(), trade) == "invalid_offers"
    before = db.snapshot()
    with pytest.raises(ValueError, match="invalid_offers"):
        TradeService(db).create(actor_user_id=1, from_country="A", to_country="B",
                                **offers, trade_type="peace", timeout_seconds=30)
    assert db.snapshot() == before


@pytest.mark.parametrize("side", ["offer_from", "offer_to"])
@pytest.mark.parametrize("invalid", [None, [], "", 0, False, [("money", 1)]])
def test_persisted_peace_requires_explicit_offer_mappings(side, invalid):
    from bot.models import Trade
    from bot.utils import trade_from_record, trade_to_record

    record = trade_to_record(Trade("bad", "A", "B", {}, {}, {}, 1, 40, trade_type="peace"))
    for malformed in ({**record, side: invalid}, {k: v for k, v in record.items() if k != side}):
        with pytest.raises(ValueError, match="invalid_offers"):
            trade_from_record(malformed)
        assert not trade_workflow._trade_send_enabled({"target": "B", "type": "peace",
            **{key: value for key, value in malformed.items() if key.startswith("offer_")}})


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("trade_type", ["peace", "standard", "silent"])
async def test_empty_draft_send_and_localized_lifecycle(tmp_path, language, trade_type):
    from bot.domain.event_facts import source_refs

    db = _database(tmp_path)
    db.set_player_language(1, language)
    db.set_player_language(2, "uk" if language == "en" else "en")
    config, context = _telegram_context(db)
    query = _query()
    draft = trade_workflow.ensure_trade_draft(context, 1, "A")
    draft.update(target="B", type=trade_type)
    await trade_workflow.show_trade_creation(query, context, draft)
    translator = context.application.bot_data["i18n"].get_translator(language)
    text = query.edit_message_text.await_args.args[0]
    assert "<b>A</b>" in text and "<b>B</b>" in text
    assert translator("trade_draft", "type_" + trade_type) in text
    assert text.count(translator("trade_templates", "nothing")) == 2
    buttons = [button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
    ui = context.user_data["trade_ui"]
    send = next(button for button in buttons if ui["actions"][button.callback_data.split(":")[-1]] == ["send"])
    assert send.text == translator("trade", "send_trade" if trade_type == "peace" else "send_trade_disabled")
    assert {"trade:" + ":".join(ui["actions"][b.callback_data.split(":")[-1]]) for b in buttons} == {
        "trade:add:from", "trade:add:to", "trade:type", "trade:send", "trade:cancel"}
    assert len(text) <= 4096 and all(len(b.callback_data.encode()) <= 64 for b in buttons)
    before = db.snapshot()
    await trade_workflow.handle_trade_actions(query, send.callback_data.split(":")[1:], context, config, db)
    if trade_type != "peace":
        assert db.snapshot() == before
        assert context.bot.send_message.await_count == 0
        assert context.user_data["trade_draft"] is draft
        return
    record = next(iter(db.snapshot()["trades"].values()))
    trade_id = record["trade_id"]
    assert record["offer_from"] == record["offer_to"] == {}
    assert record["signatures"] == {"A": {"1": False, "2": False}, "B": {"1": False, "3": False}}
    assert "trade_draft" not in context.user_data
    assert {call.kwargs["chat_id"] for call in context.bot.send_message.await_args_list} == {1, 2, 3}
    assert context.bot.send_message.await_count == 3  # Dual-country controller notified once.
    for call in context.bot.send_message.await_args_list:
        translate = trade_workflow._get_translator(context, call.kwargs["chat_id"])
        assert call.kwargs["text"].count(translate("trade_templates", "nothing")) == 2
        callbacks = [b.callback_data for row in call.kwargs["reply_markup"].inline_keyboard for b in row]
        actor = call.kwargs["chat_id"]
        terminal = ["reject", "withdraw"] if actor == 1 else (["withdraw"] if actor == 2 else ["reject"])
        assert callbacks == ["trade:noop", "trade:noop", "trade:noop", f"trade:sign:{trade_id}"] + [
            f"trade:{action}:{trade_id}" for action in terminal
        ]
    # Retract and replay through the same Telegram callbacks before reload.
    for action in ("sign", "sign", "revoke", "revoke", "sign"):
        await trade_workflow.handle_trade_actions(query, [action, trade_id], context, config, db)
    reloaded = database_module.Database(path=db.path, remote_mirror=None)
    context.application.bot_data["db"] = reloaded
    for actor in (2, 3):
        await trade_workflow.handle_trade_actions(_query(actor), ["sign", trade_id], context, config, reloaded)
    state = reloaded.snapshot()
    assert state["trades"] == {} and list(state["completed_trades"]) == [trade_id]
    assert state["countries"] == before["countries"]
    assert state["event_facts"] == before["event_facts"]
    assert len(list(source_refs(state, kind="trade_completed"))) == 1
    assert list(source_refs(state, kind="war_ended")) == []
    assert context.bot.send_message.await_count == 3  # No public offer or fabricated war ending.
    for call in context.bot.edit_message_text.await_args_list[-3:]:
        translate = trade_workflow._get_translator(context, call.kwargs["chat_id"])
        assert translate("trade_notifications", "executed_peace") in call.kwargs["text"]
    await trade_workflow.handle_trade_actions(_query(3), ["sign", trade_id], context, config, reloaded)
    assert reloaded.snapshot() == state
    assert database_module.Database(path=db.path, remote_mirror=None).snapshot() == state


@pytest.mark.anyio
async def test_malformed_and_cancelled_empty_peace_drafts_never_send(tmp_path):
    db = _database(tmp_path)
    config, context = _telegram_context(db)
    query = _query()
    draft = trade_workflow.ensure_trade_draft(context, 1, "A")
    draft.update(target="B", type="peace")
    before = db.snapshot()
    for offers in ({"offer_from": {"money": -1}, "offer_to": {}},
                   {"offer_from": {}, "offer_to": {"money": False}},
                   {"offer_from": [], "offer_to": {}}):
        draft.update(offers)
        await trade_workflow.finalize_trade(query, context, config, db, draft)
        assert db.snapshot() == before
    draft.update(offer_from={}, offer_to={})
    await trade_workflow.handle_trade_actions(query, ["cancel"], context, config, db)
    assert "trade_draft" not in context.user_data and db.snapshot() == before
    context.bot.send_message.assert_not_awaited()


@pytest.mark.parametrize("change,error", [
    ({"to_country": "A"}, "invalid_countries"),
    ({"to_country": "missing"}, "invalid_countries"),
    ({"from_country": "missing"}, "origin_not_controlled"),
    ({"actor_user_id": 3}, "origin_not_controlled"),
    ({"timeout_seconds": 0}, "invalid_trade"),
    ({"timeout_seconds": -1}, "invalid_trade"),
])
def test_empty_peace_keeps_creation_identity_permission_and_timeout_gates(tmp_path, change, error):
    from bot.application.trades import TradeService

    db = _database(tmp_path)
    request = dict(actor_user_id=1, from_country="A", to_country="B", offer_from={},
                   offer_to={}, trade_type="peace", timeout_seconds=30)
    before, before_bytes = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match=error):
        TradeService(db).create(**{**request, **change})
    assert db.snapshot() == before and db.path.read_bytes() == before_bytes


@pytest.mark.parametrize("trade_type", ["standard", "silent"])
@pytest.mark.parametrize("side", ["offer_from", "offer_to"])
def test_legacy_partial_reads_never_complete_as_missing_offer_trades(tmp_path, trade_type, side):
    from bot.domain.trades import validate_trade
    from bot.utils import trade_from_record

    identity = {"trade_id": "partial", "from_country": "A", "to_country": "B", "trade_type": trade_type}
    parsed = trade_from_record(identity)
    assert parsed.offer_from == parsed.offer_to == {}
    assert validate_trade(_database(tmp_path).snapshot(), parsed) == "no_resources_exchanged"
    for offer in ({}, {"money": 1}):
        with pytest.raises(ValueError, match="invalid_offers"):
            trade_from_record({**identity, side: offer})
