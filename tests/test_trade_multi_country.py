import time
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application.trades import TradeService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.completed_trades import count_completed
from bot.i18n import I18nManager
from bot.keyboards import signature_buttons
from bot.models import Trade
from bot.telegram import trades as telegram_trades
from bot.utils import trade_from_record, trade_to_record


def _country(name, money=0):
    return {"name": name, "flag": "🏳️", "players": [], "resources": {"money": money},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {}}


def _database(tmp_path):
    db = Database(path=tmp_path / "trade.json", remote_mirror=None)
    db.create_country("A", _country("A", 20))
    db.create_country("B", _country("B"))
    for user_id, country in ((1, "A"), (2, "A"), (3, "B")):
        db.register_player(user_id, name=str(user_id))
        db.assign_player(user_id, country)
    db.add_player_country(1, "B")
    return db


def _create(db, now=None, trade_type="silent", *, white_peace=False):
    return TradeService(db, clock=now or (lambda: 10.0)).create(
        actor_user_id=1, from_country="A", to_country="B",
        offer_from={} if white_peace else {"money": 5}, offer_to={},
        trade_type="peace" if white_peace else trade_type, timeout_seconds=30,
    )


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_dual_side_sign_revoke_mixed_and_other_controllers(tmp_path, white_peace):
    db = _database(tmp_path)
    service = TradeService(db, clock=lambda: 10.0)
    trade = _create(db, white_peace=white_peace)
    assert trade.signatures == {"A": {1: False, 2: False}, "B": {1: False, 3: False}}
    db.commit(lambda state: state["trades"][trade.trade_id]["signatures"]["A"].update({"1": True}))
    result = service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    assert result.status == "signed"
    assert result.trade.signatures == {"A": {1: True, 2: False}, "B": {1: True, 3: False}}
    result = service.set_signature(trade_id=trade.trade_id, user_id=1, signed=False, caps={})
    assert result.status == "revoked"
    assert result.trade.signatures["A"][1] is result.trade.signatures["B"][1] is False
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 20


def test_signature_controls_aggregate_mixed_state_once():
    buttons = signature_buttons({"A": {1: True, 2: False}, "B": {1: False, 3: True}},
                                {1: "One", 2: "Two", 3: "Three"})
    assert [button.text for button in buttons] == ["❌ One", "❌ Two", "✅ Three"]


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_empty_target_electorate_rejects_creation_without_state_change(tmp_path, white_peace):
    db = Database(path=tmp_path / "trade.json", remote_mirror=None)
    db.create_country("A", _country("A", 20))
    db.create_country("B", _country("B"))
    db.register_player(1, name="One")
    db.assign_player(1, "A")
    before = db.snapshot()
    with pytest.raises(ValueError, match="empty_electorate"):
        _create(db, white_peace=white_peace)
    assert db.snapshot() == before


@pytest.mark.anyio
async def test_empty_target_electorate_has_localized_player_error(tmp_path):
    db = Database(path=tmp_path / "trade.json", remote_mirror=None)
    db.create_country("A", _country("A", 20))
    db.create_country("B", _country("B"))
    db.register_player(1, name="One")
    db.assign_player(1, "A")
    config, context = _telegram_context(db)
    draft = telegram_trades.ensure_trade_draft(context, 1, "A")
    draft["target"] = "B"
    draft["offer_from"]["money"] = 1
    query = _query()
    await telegram_trades.finalize_trade(query, context, config, db, draft)
    assert "no signing controllers" in query.answer.await_args.args[0]
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["trades"] == {}


@pytest.mark.parametrize("signatures", [
    {"A": {1: True}, "B": {}},
    {"A": {1: True}},
    {"A": {1: True}, "B": {2: "false"}},
    {"A": {1: True}, "B": {2: True}, "C": {3: True}},
])
@pytest.mark.parametrize("white_peace", [False, True])
def test_malformed_legacy_electorate_remains_pending_without_transfer(tmp_path, signatures, white_peace):
    db = _database(tmp_path)
    legacy = Trade("legacy", "A", "B", {} if white_peace else {"money": 5}, {}, signatures,
                   1.0, 40.0, trade_type="peace" if white_peace else "silent")
    db.upsert_trade(legacy.trade_id, trade_to_record(legacy))
    reloaded = trade_from_record(Database(path=tmp_path / "trade.json", remote_mirror=None).snapshot()["trades"][legacy.trade_id])
    assert reloaded.is_fully_signed() is False
    before = db.snapshot()
    service = TradeService(db, clock=lambda: 10.0)
    assert service.set_signature(trade_id=legacy.trade_id, user_id=1, signed=True, caps={}).status == "stale_electorate"
    assert service.execute(legacy, caps={}).status == "stale_electorate"
    assert db.snapshot() == before


def test_non_mapping_legacy_signature_side_loads_as_stale(tmp_path):
    db = _database(tmp_path)
    record = trade_to_record(Trade("bad", "A", "B", {"money": 5}, {}, {"A": {1: True}, "B": {}}, 1, 40))
    record["signatures"]["B"] = []
    db.upsert_trade("bad", record)
    reloaded = trade_from_record(Database(path=tmp_path / "trade.json", remote_mirror=None).snapshot()["trades"]["bad"])
    assert reloaded.is_fully_signed() is False
    assert TradeService(db, clock=lambda: 10.0).set_signature(
        trade_id="bad", user_id=1, signed=True, caps={}
    ).status == "stale_electorate"
    assert db.snapshot()["trades"]["bad"]["signatures"]["B"] == []


@pytest.mark.parametrize("white_peace", [False, True])
def test_valid_legacy_and_dual_only_controller_trades_complete(tmp_path, white_peace):
    db = _database(tmp_path)
    service = TradeService(db, clock=lambda: 10.0)
    legacy = Trade("legacy", "A", "B", {"money": 5}, {}, {"A": {2: False}, "B": {3: False}}, 1.0, 40.0)
    db.upsert_trade(legacy.trade_id, trade_to_record(legacy))
    assert service.set_signature(trade_id="legacy", user_id=2, signed=True, caps={}).status == "signed"
    assert service.set_signature(trade_id="legacy", user_id=3, signed=True, caps={}).status == "success"
    db.commit(lambda state: (state["players"]["2"]["countries"].clear(), state["players"]["3"]["countries"].clear()))
    dual = _create(db, white_peace=white_peace)
    assert dual.signatures == {"A": {1: False}, "B": {1: False}}
    assert service.set_signature(trade_id=dual.trade_id, user_id=1, signed=True, caps={}).status == "success"


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_explicit_sign_and_revoke_are_idempotent(tmp_path, white_peace):
    db = _database(tmp_path)
    service = TradeService(db, clock=lambda: 10.0)
    trade = _create(db, white_peace=white_peace)
    for _ in range(2):
        result = service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
        assert result.status == "signed"
        assert result.trade.signatures["A"][1] is True
        assert result.trade.signatures["B"][1] is True
    db.commit(lambda state: state["trades"][trade.trade_id]["signatures"]["B"].update({"1": False}))
    result = service.set_signature(trade_id=trade.trade_id, user_id=1, signed=False, caps={})
    assert result.trade.signatures["A"][1] is result.trade.signatures["B"][1] is False
    for _ in range(2):
        result = service.set_signature(trade_id=trade.trade_id, user_id=1, signed=False, caps={})
        assert result.status == "revoked"
        assert result.trade.signatures["A"][1] is result.trade.signatures["B"][1] is False


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_concurrent_duplicate_sign_commands_do_not_flip(tmp_path, white_peace):
    db = _database(tmp_path)
    trade = _create(db, white_peace=white_peace)
    service = TradeService(db, clock=lambda: 10.0)
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda _: service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={}).status, range(2)))
    assert statuses == ["signed", "signed"]
    signatures = trade_from_record(db.snapshot()["trades"][trade.trade_id]).signatures
    assert signatures["A"][1] is signatures["B"][1] is True


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_creation_authorization_and_snapshot_membership(tmp_path, white_peace):
    db = _database(tmp_path)
    with pytest.raises(ValueError, match="origin_not_controlled"):
        TradeService(db).create(actor_user_id=3, from_country="A", to_country="B", offer_from={} if white_peace else {"money": 1}, offer_to={}, trade_type="peace" if white_peace else "silent", timeout_seconds=30)
    with pytest.raises(ValueError, match="invalid_countries"):
        TradeService(db).create(actor_user_id=1, from_country="A", to_country="A", offer_from={} if white_peace else {"money": 1}, offer_to={}, trade_type="peace" if white_peace else "silent", timeout_seconds=30)
    trade = _create(db, white_peace=white_peace)
    assert trade_from_record(Database(path=tmp_path / "trade.json", remote_mirror=None).snapshot()["trades"][trade.trade_id]).signatures == trade.signatures
    db.commit(lambda state: (state["players"]["2"]["countries"].clear(), state["players"]["3"]["countries"].clear()))
    db.register_player(4, name="Four")
    db.assign_player(4, "A")
    service = TradeService(db, clock=lambda: 10.0)
    assert service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={}).status == "not_participant"
    assert service.set_signature(trade_id=trade.trade_id, user_id=4, signed=True, caps={}).status == "not_participant"
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={}).status == "signed"
    persisted = trade_from_record(db.snapshot()["trades"][trade.trade_id])
    assert persisted.signatures == {"A": {1: True, 2: False}, "B": {1: True, 3: False}}


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_atomic_last_signature_replay_deadline_and_notification(tmp_path, white_peace):
    db = _database(tmp_path)
    trade = _create(db, trade_type="standard", white_peace=white_peace)
    service = TradeService(db, clock=lambda: 10.0)
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={}).status, range(2)))
    assert sorted(results) == ["missing", "success"]
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == (20 if white_peace else 15)
    assert state["countries"]["B"]["resources"]["money"] == (0 if white_peace else 5)
    assert len(state["settings"]["pending_trade_broadcasts"]) == (0 if white_peace else 1)
    assert list(state["completed_trades"]) == [trade.trade_id]
    assert count_completed(state, "A") == count_completed(state, "B") == 1
    assert service.expire(trade.trade_id) is None
    assert service.add_notification(trade.trade_id, chat_id=1, message_id=1) is False
    service.mark_broadcasted(trade.trade_id, 20.0)
    assert trade.trade_id not in db.snapshot()["trades"]

    expiring = _create(db, white_peace=white_peace)
    late = TradeService(db, clock=lambda: 41.0).set_signature(trade_id=expiring.trade_id, user_id=1, signed=True, caps={})
    assert late.status == "expired"
    assert TradeService(db).add_notification(expiring.trade_id, chat_id=1, message_id=2) is False
    service.mark_broadcasted(expiring.trade_id, 42.0)
    assert expiring.trade_id not in db.snapshot()["trades"]


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_failed_save_rolls_back_last_signature_and_transfer(tmp_path, white_peace):
    db = _database(tmp_path)
    trade = _create(db, white_peace=white_peace)
    service = TradeService(db, clock=lambda: 10.0)
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={})
    before = db.snapshot()
    db._store.save = Mock(side_effect=OSError("save failed"))
    with pytest.raises(OSError, match="save failed"):
        service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={})
    assert db.snapshot() == before


def test_notification_metadata_merges_without_overwriting_signature(tmp_path):
    db = _database(tmp_path)
    trade = _create(db)
    stale = trade_to_record(trade)
    service = TradeService(db, clock=lambda: 10.0)
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    assert service.add_notification(trade.trade_id, chat_id=1, message_id=8)
    current = db.snapshot()["trades"][trade.trade_id]
    assert current["signatures"]["A"]["1"] is True
    assert current["notifications"] == [{"chat_id": 1, "message_id": 8}]
    assert stale["signatures"]["A"]["1"] is False


def test_long_name_selector_and_origin_fixed(tmp_path):
    name = "Українська дуже довга назва країни 🇺🇦" * 4
    db = _database(tmp_path)
    db.create_country(name, _country(name))
    db.commit(lambda state: state["players"]["1"]["countries"].append(name))
    _, context = _telegram_context(db)
    query = SimpleNamespace(from_user=SimpleNamespace(id=1), message=SimpleNamespace(chat_id=8, message_id=9))
    translate = lambda _context, _key, default=None, **kwargs: default
    keyboard = telegram_trades._selector(context, query, ["A", name], "origin", translate,
                                        snapshot={"countries": {"A": {}, name: {}}})
    callbacks = [row[0].callback_data for row in keyboard.inline_keyboard[:-1]]
    assert all(len(value.encode()) <= 64 for value in callbacks)
    assert telegram_trades._resolve_selector(context, query, callbacks[1].split(":")[1:], "origin") == name
    assert telegram_trades._resolve_selector(context, query, ["origin", "forged", "0"], "origin") is None
    draft = telegram_trades.ensure_trade_draft(context, 1, name)
    assert telegram_trades.ensure_trade_draft(context, 1, "A") is draft
    assert draft["origin"] == name


def _telegram_context(db):
    config = BotConfig(bot_token="123:test", enable_i18n=True)
    async def send_message(*, chat_id, **_kwargs):
        return SimpleNamespace(chat=SimpleNamespace(id=chat_id), message_id=chat_id + 100)
    context = SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data={"db": db, "config": config, "i18n": I18nManager(config), "resource_emojis": {}, "resource_caps": {}}),
        bot=SimpleNamespace(send_message=AsyncMock(side_effect=send_message), edit_message_text=AsyncMock()),
        job_queue=SimpleNamespace(run_once=Mock()),
    )
    return config, context


def _query(user_id=1):
    return SimpleNamespace(from_user=SimpleNamespace(id=user_id), message=SimpleNamespace(chat_id=9, message_id=10),
                           answer=AsyncMock(), edit_message_text=AsyncMock())


@pytest.mark.anyio
async def test_origin_workflow_and_same_controller_target(tmp_path):
    db = _database(tmp_path)
    config, context = _telegram_context(db)
    query = _query()
    await telegram_trades.handle_trade_actions(query, ["start"], context, config, db)
    assert "trade_draft" not in context.user_data
    origin_buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert len(origin_buttons) == 3
    await telegram_trades.handle_trade_actions(query, origin_buttons[0][0].callback_data.split(":")[1:], context, config, db)
    draft = context.user_data["trade_draft"]
    assert draft["origin"] == "A"
    target_button = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
    assert target_button.text == "✅ B"
    await telegram_trades.handle_trade_actions(query, target_button.callback_data.split(":")[1:], context, config, db)
    assert draft["target"] == "B"
    draft["offer_from"]["money"] = 1
    await telegram_trades.show_trade_creation(query, context, draft)
    ui = context.user_data["trade_ui"]
    index = next(k for k, v in ui["actions"].items() if v == ["send"])
    await telegram_trades.handle_trade_actions(query, ["draft", ui["token"], index], context, config, db)
    record = next(iter(db.snapshot()["trades"].values()))
    assert record["from_country"] == "A" and record["to_country"] == "B"
    assert record["signatures"]["A"]["1"] is False
    assert record["signatures"]["B"]["1"] is False
    assert context.bot.send_message.await_count == 3
    assert 0 <= context.job_queue.run_once.call_args.kwargs["when"] <= config.trade_timeout_seconds


@pytest.mark.anyio
async def test_zero_one_origin_and_stale_target(tmp_path):
    db = _database(tmp_path)
    db.register_player(5, name="Five")
    config, context = _telegram_context(db)
    zero = _query(5)
    await telegram_trades.handle_trade_actions(zero, ["start"], context, config, db)
    assert "must belong" in zero.edit_message_text.await_args.args[0]
    one = _query(2)
    await telegram_trades.handle_trade_actions(one, ["start"], context, config, db)
    assert context.user_data["trade_draft"]["origin"] == "A"
    button = one.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0]
    saved_draft = context.user_data.pop("trade_draft")
    await telegram_trades.handle_trade_actions(one, button.callback_data.split(":")[1:], context, config, db)
    assert "trade_draft" not in context.user_data
    context.user_data["trade_draft"] = saved_draft
    await telegram_trades.handle_trade_actions(one, ["target", "forged", "0"], context, config, db)
    assert one.answer.await_args.kwargs["show_alert"] is True
    db.delete_country("B")
    await telegram_trades.handle_trade_actions(one, button.callback_data.split(":")[1:], context, config, db)
    assert context.user_data["trade_draft"]["target"] is None


@pytest.mark.anyio
async def test_origin_lost_and_target_removed_before_send(tmp_path):
    db = _database(tmp_path)
    config, context = _telegram_context(db)
    query = _query()
    draft = telegram_trades.ensure_trade_draft(context, 1, "A")
    draft["target"] = "B"
    draft["offer_from"]["money"] = 1
    db.commit(lambda state: state["players"]["1"]["countries"].remove("A"))
    await telegram_trades.finalize_trade(query, context, config, db, draft)
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["trades"] == {}
    db.commit(lambda state: state["players"]["1"]["countries"].append("A"))
    db.delete_country("B")
    await telegram_trades.finalize_trade(query, context, config, db, draft)
    assert db.snapshot()["trades"] == {}


def test_resource_change_and_legacy_round_trip(tmp_path):
    db = _database(tmp_path)
    service = TradeService(db, clock=lambda: 10.0)
    trade = _create(db)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=0))
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={})
    result = service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={})
    assert result.status == "insufficient_resources"
    assert trade.trade_id not in db.snapshot()["trades"]
    legacy = Trade("legacy", "A", "B", {"money": 1}, {}, {"A": {2: False}, "B": {3: True}}, 1, 40)
    db.upsert_trade("legacy", trade_to_record(legacy))
    reloaded = Database(path=tmp_path / "trade.json", remote_mirror=None)
    assert trade_from_record(reloaded.snapshot()["trades"]["legacy"]).signatures == legacy.signatures


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_country_disappears_before_final_signature(tmp_path, white_peace):
    db = _database(tmp_path)
    trade = _create(db, white_peace=white_peace)
    service = TradeService(db, clock=lambda: 10.0)
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={})
    db.commit(lambda state: state["countries"].pop("B"))
    result = service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={})
    assert result.status == "missing_country"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 20


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_last_signature_races_revoke_and_expiry(tmp_path, white_peace):
    db = _database(tmp_path)
    trade = _create(db, white_peace=white_peace)
    service = TradeService(db, clock=lambda: 10.0)
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={})
    with ThreadPoolExecutor(max_workers=2) as pool:
        one = pool.submit(service.set_signature, trade_id=trade.trade_id, user_id=3, signed=True, caps={})
        two = pool.submit(service.set_signature, trade_id=trade.trade_id, user_id=1, signed=False, caps={})
        statuses = {one.result().status, two.result().status}
    state = db.snapshot()
    if "success" in statuses:
        assert trade.trade_id not in state["trades"]
        assert state["countries"]["B"]["resources"]["money"] == (0 if white_peace else 5)
    else:
        assert state["countries"]["B"]["resources"]["money"] == 0
        assert trade.trade_id in state["trades"]

    second = _create(db, white_peace=white_peace)
    live = TradeService(db, clock=lambda: 10.0)
    expired = TradeService(db, clock=lambda: 41.0)
    live.set_signature(trade_id=second.trade_id, user_id=1, signed=True, caps={})
    live.set_signature(trade_id=second.trade_id, user_id=2, signed=True, caps={})
    with ThreadPoolExecutor(max_workers=2) as pool:
        sign = pool.submit(live.set_signature, trade_id=second.trade_id, user_id=3, signed=True, caps={})
        timeout = pool.submit(expired.expire, second.trade_id)
        signed, timed_out = sign.result(), timeout.result()
    assert (signed.status == "success") != (timed_out is not None)
    assert second.trade_id not in db.snapshot()["trades"]


@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
def test_peace_trade_ends_war_and_silent_has_no_public_pending(tmp_path, white_peace):
    db = _database(tmp_path)
    first_war = db.start_war("A", "B")
    service = TradeService(db, clock=lambda: 10.0)
    peace = _create(db, trade_type="peace", white_peace=white_peace)
    for user_id in (1, 2, 3):
        result = service.set_signature(trade_id=peace.trade_id, user_id=user_id, signed=True, caps={})
    assert result.status == "success"
    assert result.execution.war_ended["end_reason"] == "peace_deal"
    assert result.execution.war_ended["id"] == first_war["id"]
    assert result.execution.war_ended["ended_move"] == 1
    assert result.execution.war_ended["end_metadata"] == {"trade_id": peace.trade_id}
    assert db.start_war("A", "B")["id"] == "war 1"
    assert db.snapshot()["settings"].get("pending_trade_broadcasts", []) == []
    silent = _create(db)
    for user_id in (1, 2, 3):
        result = service.set_signature(trade_id=silent.trade_id, user_id=user_id, signed=True, caps={})
    assert result.status == "success"
    assert db.snapshot()["settings"].get("pending_trade_broadcasts", []) == []
    second_peace = _create(db, trade_type="peace", white_peace=white_peace)
    for user_id in (1, 2, 3):
        result = service.set_signature(trade_id=second_peace.trade_id, user_id=user_id, signed=True, caps={})
    assert result.status == "success"
    assert result.execution.war_ended["id"] == "war 1"
    assert db.get_war_by_key(first_war["key"])["end_metadata"] == {"trade_id": peace.trade_id}
    assert db.get_war_by_key("war 1")["end_metadata"] == {"trade_id": second_peace.trade_id}


@pytest.mark.anyio
async def test_current_trades_and_open_show_dual_side_once(tmp_path):
    db = _database(tmp_path)
    trade = _create(db)
    config, context = _telegram_context(db)
    query = _query()
    await telegram_trades.handle_trade_actions(query, ["list"], context, config, db)
    buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert sum(button.callback_data == f"trade:open:{trade.trade_id}" for row in buttons for button in row) == 1
    await telegram_trades.handle_trade_actions(query, ["open", trade.trade_id], context, config, db)
    sent_keyboard = context.bot.send_message.await_args.kwargs["reply_markup"].inline_keyboard
    names = [button.text for button in sent_keyboard[0]]
    assert len(names) == 3
    assert sum(name.endswith("1") for name in names) == 1
    assert sent_keyboard[1][0].text.startswith("✍️")


@pytest.mark.anyio
async def test_new_and_removed_controllers_cannot_list_or_open_captured_trade(tmp_path):
    db = _database(tmp_path)
    trade = _create(db)
    db.commit(lambda state: state["players"]["2"]["countries"].clear())
    db.register_player(4, name="Four")
    db.assign_player(4, "A")
    config, context = _telegram_context(db)
    for user_id in (2, 4):
        query = _query(user_id)
        await telegram_trades.handle_trade_actions(query, ["list"], context, config, db)
        buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
        assert all(button.callback_data != f"trade:open:{trade.trade_id}" for row in buttons for button in row)
        await telegram_trades.handle_trade_actions(query, ["open", trade.trade_id], context, config, db)
        assert query.answer.await_args.kwargs["show_alert"] is True
        assert TradeService(db, clock=lambda: 10.0).set_signature(
            trade_id=trade.trade_id, user_id=user_id, signed=True, caps={}
        ).status == "not_participant"
    query = _query(1)
    await telegram_trades.handle_trade_actions(query, ["list"], context, config, db)
    buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert sum(button.callback_data == f"trade:open:{trade.trade_id}" for row in buttons for button in row) == 1


@pytest.mark.anyio
@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
async def test_old_sign_callback_replay_does_not_revoke(tmp_path, white_peace):
    db = _database(tmp_path)
    trade = _create(db, now=time.time, white_peace=white_peace)
    config, context = _telegram_context(db)
    query = _query(1)
    await telegram_trades.handle_trade_actions(query, ["sign", trade.trade_id], context, config, db)
    await telegram_trades.handle_trade_actions(query, ["sign", trade.trade_id], context, config, db)
    signatures = trade_from_record(db.snapshot()["trades"][trade.trade_id]).signatures
    assert signatures["A"][1] is signatures["B"][1] is True
    await telegram_trades.handle_trade_actions(query, ["revoke", trade.trade_id], context, config, db)
    await telegram_trades.handle_trade_actions(query, ["revoke", trade.trade_id], context, config, db)
    signatures = trade_from_record(db.snapshot()["trades"][trade.trade_id]).signatures
    assert signatures["A"][1] is signatures["B"][1] is False


@pytest.mark.anyio
@pytest.mark.parametrize("white_peace", [False, True], ids=["paid", "white-peace"])
async def test_notification_failure_after_terminal_commit_keeps_transfer(tmp_path, monkeypatch, white_peace):
    db = _database(tmp_path)
    trade = _create(db, now=time.time, white_peace=white_peace)
    service = TradeService(db)
    service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={})
    config, context = _telegram_context(db)
    monkeypatch.setattr(telegram_trades, "notify_trade_state", AsyncMock(side_effect=RuntimeError("transport failed")))
    with pytest.raises(RuntimeError, match="transport failed"):
        await telegram_trades.set_trade_signature(_query(3), context, config, db, trade.trade_id, signed=True)
    assert trade.trade_id not in db.snapshot()["trades"]
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == (0 if white_peace else 5)
