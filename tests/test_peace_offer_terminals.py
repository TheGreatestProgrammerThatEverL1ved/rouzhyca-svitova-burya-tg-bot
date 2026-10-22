"""Terminal Peace offers share the existing transaction and private delivery paths."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from threading import Barrier
from unittest.mock import Mock

import pytest

from bot.application.trades import TradeService
from bot.database import Database
from bot.domain.completed_trades import count_completed
from bot.telegram import trades
from bot.telegram.common import get_translator
from bot.utils import trade_to_record
from test_trade_multi_country import _database, _telegram_context, _query
from test_trigger_counters import counter


def offer(db, *, paid=False, kind="peace"):
    return TradeService(db, clock=lambda: 10.0).create(
        actor_user_id=1, from_country="A", to_country="B", offer_from={"money": 5} if paid else {},
        offer_to={}, trade_type=kind, timeout_seconds=30,
    )


def terminate(service, trade, action, actor=None):
    return service.terminate_peace_offer(trade_id=trade.trade_id,
                                        user_id=actor or (3 if action == "reject" else 2), action=action)


@pytest.mark.parametrize("action,status", [("reject", "rejected"), ("withdraw", "withdrawn")])
@pytest.mark.parametrize("paid", [False, True])
@pytest.mark.parametrize("signed", [False, True])
def test_one_controller_ends_offer_without_completion_effects(tmp_path, action, status, paid, signed):
    db = _database(tmp_path)
    db.start_war("A", "B")
    db.add_admin(10)
    counter(db, {"kind": "completed_trade_count", "country": "A", "types": ["peace"],
                 "counterparty": "B", "threshold": 1, "repeat": "each_threshold"}, value=100)
    trade = offer(db, paid=paid)
    service = TradeService(db, clock=lambda: 11.0)
    if signed:
        service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    before = db.snapshot()
    result = terminate(service, trade, action)
    assert result.status == status and result.trade.trade_id == trade.trade_id
    expected = deepcopy(before)
    expected["trades"].pop(trade.trade_id)
    expected["terminated_peace_offers"] = {trade.trade_id: {
        "trade_id": trade.trade_id, "from_country": "A", "to_country": "B", "status": status,
        "actor_user_id": 3 if action == "reject" else 2, "terminated_at": 11.0,
    }}
    assert db.snapshot() == expected  # includes resources, wars, facts, ledger, Trigger state and broadcasts
    assert count_completed(expected, "A", trade_type="peace") == 0
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot() == expected
    for current in (db, reloaded):
        replay = TradeService(current, clock=lambda: 12.0)
        for again in ("reject", "withdraw"):
            assert terminate(replay, trade, again).status == "missing"
        for signed in (True, False):
            assert replay.set_signature(trade_id=trade.trade_id, user_id=1, signed=signed, caps={}).status == "missing"
        assert replay.execute(trade, caps={}).status == "missing"
        assert TradeService(current, clock=lambda: 100.0).expire(trade.trade_id) is None
        assert current.snapshot() == expected
    # An imported stale pending/completed identity cannot resurrect a terminal offer.
    with pytest.raises(ValueError, match="peace offer terminal"):
        db.upsert_trade(trade.trade_id, trade_to_record(trade))
    assert db.snapshot() == expected
    db.commit(lambda s: s["sequence"].update(trade_id=1))
    assert offer(db).trade_id == "2"


@pytest.mark.parametrize("action", ["reject", "withdraw"])
@pytest.mark.parametrize("mutation", ["lost", "unregistered", "removed", "wrong_side", "country_missing"])
def test_live_authority_not_historical_signatures(tmp_path, action, mutation):
    db = _database(tmp_path)
    trade = offer(db)
    actor, country = (3, "B") if action == "reject" else (2, "A")
    def change(state):
        if mutation == "lost":
            state["players"][str(actor)]["countries"] = []  # reverse roster intentionally stale
        elif mutation == "unregistered":
            state["players"][str(actor)]["registered"] = False
        elif mutation == "removed":
            state["players"].pop(str(actor))
        elif mutation == "country_missing":
            state["countries"].pop("A" if country == "B" else "B")
    db.commit(change)
    if mutation == "wrong_side":
        actor = 2 if action == "reject" else 3
    before = db.snapshot()
    result = terminate(TradeService(db, clock=lambda: 11.0), trade, action, actor)
    assert result.status == ("missing_country" if mutation == "country_missing" else "not_authorized")
    assert db.snapshot() == before


@pytest.mark.parametrize("action", ["reject", "withdraw"])
@pytest.mark.parametrize("actor", [1, 4], ids=["dual-controller", "new-controller"])
def test_current_controllers_need_no_historical_signature_or_trade_access(tmp_path, action, actor):
    db = _database(tmp_path)
    trade = offer(db)
    db.register_player(4)
    db.assign_player(4, "B" if action == "reject" else "A")
    db.commit(lambda s: [country.update(can_trade=False) for country in s["countries"].values()])
    result = terminate(TradeService(db, clock=lambda: 11.0), trade, action, actor)
    assert result.status == ("rejected" if action == "reject" else "withdrawn")


@pytest.mark.parametrize("kind", ["standard", "silent"])
@pytest.mark.parametrize("action", ["reject", "withdraw", "cancel", "", None])
def test_only_explicit_peace_terminal_actions_are_accepted(tmp_path, kind, action):
    db = _database(tmp_path)
    trade = offer(db, paid=True, kind=kind)
    before = db.snapshot()
    result = terminate(TradeService(db, clock=lambda: 11.0), trade, action, 1)
    assert result.status == ("not_peace" if action in ("reject", "withdraw") else "invalid_action")
    assert db.snapshot() == before


@pytest.mark.parametrize("action", ["reject", "withdraw"])
@pytest.mark.parametrize("now", [39.999, 40.0, 41.0])
def test_deadline_checked_inside_commit(tmp_path, action, now):
    db = _database(tmp_path)
    trade = offer(db)
    result = terminate(TradeService(db, clock=lambda: now), trade, action)
    assert result.status == (("rejected" if action == "reject" else "withdrawn") if now < 40 else "expired")
    assert not db.snapshot()["trades"] and not db.snapshot()["completed_trades"]
    assert bool(db.snapshot().get("terminated_peace_offers")) == (now < 40)


@pytest.mark.parametrize("action", ["reject", "withdraw"])
def test_failed_save_is_atomic_and_retryable(tmp_path, monkeypatch, action):
    db = _database(tmp_path)
    trade = offer(db)
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(db._store, "save", Mock(side_effect=OSError("disk failure")))
        with pytest.raises(OSError, match="disk failure"):
            terminate(TradeService(db, clock=lambda: 11.0), trade, action)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    assert terminate(TradeService(db, clock=lambda: 11.0), trade, action).status in ("rejected", "withdrawn")


@pytest.mark.parametrize("paid", [False, True])
@pytest.mark.parametrize("action", ["reject", "withdraw"])
@pytest.mark.parametrize("competitor", ["reject", "withdraw", "sign", "expire"])
def test_atomic_competing_terminal_actions(tmp_path, paid, action, competitor):
    db = _database(tmp_path)
    db.start_war("A", "B")
    trade = offer(db, paid=paid)
    service = TradeService(db, clock=lambda: 11.0)
    for actor in (1, 2):
        service.set_signature(trade_id=trade.trade_id, user_id=actor, signed=True, caps={})
    before = db.snapshot()
    barrier = Barrier(2)
    def terminal():
        barrier.wait()
        return terminate(service, trade, action).status
    def other():
        barrier.wait()
        if competitor == "sign":
            return service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={}).status
        if competitor == "expire":
            return "expired" if TradeService(db, clock=lambda: 40.0).expire(trade.trade_id) else "missing"
        return terminate(service, trade, competitor).status
    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = pool.submit(terminal), pool.submit(other)
        statuses = [one.result(), two.result()]
    assert statuses.count("missing") == 1
    state = db.snapshot()
    assert not state["trades"]
    if "success" in statuses:
        assert len(state["completed_trades"]) == 1
        assert not state.get("terminated_peace_offers")
        assert next(iter(state["wars"].values()))["ended_at"] is not None
    else:
        assert not state["completed_trades"]
        for key in ("countries", "wars", "event_facts", "trigger_occurrences", "trigger_counter_progress"):
            assert state.get(key) == before.get(key)
        assert bool(state.get("terminated_peace_offers")) == ("expired" not in statuses)


@pytest.mark.parametrize("first", ["reject", "withdraw", "sign", "expire"])
def test_each_committed_outcome_wins_even_with_stale_trade_object(tmp_path, first):
    db = _database(tmp_path)
    trade = offer(db)
    service = TradeService(db, clock=lambda: 11.0)
    for actor in (1, 2):
        service.set_signature(trade_id=trade.trade_id, user_id=actor, signed=True, caps={})
    if first == "sign":
        assert service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={}).status == "success"
    elif first == "expire":
        assert TradeService(db, clock=lambda: 40.0).expire(trade.trade_id)
    else:
        terminate(service, trade, first)
    before = db.snapshot()
    assert terminate(service, trade, "reject").status == "missing"
    assert terminate(service, trade, "withdraw").status == "missing"
    assert service.execute(trade, caps={}).status == "missing"
    assert db.snapshot() == before


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("action", ["reject", "withdraw"])
async def test_buttons_notifications_and_duplicates(tmp_path, language, action):
    db = _database(tmp_path)
    for actor in (1, 2, 3):
        db.set_player_language(actor, language if actor != 2 else ("uk" if language == "en" else "en"))
    trade = offer(db)
    config, context = _telegram_context(db)
    await trades.broadcast_trade(context, trade, db.snapshot())
    for call in context.bot.send_message.await_args_list:
        actor = call.kwargs["chat_id"]
        buttons = [b for row in call.kwargs["reply_markup"].inline_keyboard for b in row]
        callbacks = {b.callback_data for b in buttons}
        expected = {"reject", "withdraw"} if actor == 1 else ({"withdraw"} if actor == 2 else {"reject"})
        assert {a for a in ("reject", "withdraw") if f"trade:{a}:{trade.trade_id}" in callbacks} == expected
        translate = get_translator(context, actor)
        for button in buttons:
            assert len(button.callback_data.encode()) <= 64
            for a in expected:
                if button.callback_data == f"trade:{a}:{trade.trade_id}":
                    assert button.text == translate("trade", f"{a}_peace")
    query = _query(1)
    # Use an unexpired offer for the adapter's real service clock.
    db.commit(lambda s: s["trades"][trade.trade_id].update(expires_at=10**12))
    await trades.handle_trade_actions(query, [action, trade.trade_id], context, config, db)
    status = "rejected" if action == "reject" else "withdrawn"
    assert context.bot.edit_message_text.await_count == 3
    for call in context.bot.edit_message_text.await_args_list:
        assert call.kwargs["reply_markup"] is None
        assert len(call.kwargs["text"]) <= 4096
        assert get_translator(context, call.kwargs["chat_id"])("trade_notifications", status) in call.kwargs["text"]
    assert len(query.answer.await_args.args[0]) <= 200
    before = db.snapshot()
    await trades.handle_trade_actions(query, [action, trade.trade_id], context, config, db)
    assert query.answer.await_args.kwargs["show_alert"]
    assert context.bot.edit_message_text.await_count == 3 and db.snapshot() == before


@pytest.mark.anyio
@pytest.mark.parametrize("action", ["reject", "withdraw"])
async def test_replacement_controller_can_list_open_and_terminate_without_signing(tmp_path, action):
    db = _database(tmp_path)
    trade = offer(db)
    db.register_player(4)
    db.assign_player(4, "B" if action == "reject" else "A")
    config, context = _telegram_context(db)
    db.commit(lambda s: s["trades"][trade.trade_id].update(expires_at=10**12))
    query = _query(4)
    await trades.handle_trade_actions(query, ["list"], context, config, db)
    buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    assert buttons[0][0].callback_data == f"trade:open:{trade.trade_id}"
    await trades.handle_trade_actions(query, ["open", trade.trade_id], context, config, db)
    kwargs = context.bot.send_message.await_args.kwargs
    assert kwargs["chat_id"] == query.message.chat_id
    callbacks = {b.callback_data for row in kwargs["reply_markup"].inline_keyboard for b in row}
    assert f"trade:{action}:{trade.trade_id}" in callbacks
    assert not callbacks & {f"trade:sign:{trade.trade_id}", f"trade:revoke:{trade.trade_id}"}
    await trades.handle_trade_actions(query, [action, trade.trade_id], context, config, db)
    assert not db.snapshot()["trades"]


@pytest.mark.anyio
async def test_terminal_delivery_failure_does_not_restore_or_repeat_offer(tmp_path):
    db = _database(tmp_path)
    trade = offer(db)
    config, context = _telegram_context(db)
    await trades.broadcast_trade(context, trade, db.snapshot())
    db.commit(lambda s: s["trades"][trade.trade_id].update(expires_at=10**12))
    context.bot.edit_message_text.side_effect = [RuntimeError("transport failure"), None, None]
    await trades.handle_trade_actions(_query(3), ["reject", trade.trade_id], context, config, db)
    assert context.bot.edit_message_text.await_count == 3
    before = db.snapshot()
    await trades.handle_trade_actions(_query(2), ["withdraw", trade.trade_id], context, config, db)
    assert db.snapshot() == before and context.bot.edit_message_text.await_count == 3


@pytest.mark.parametrize("change,expected", [
    ("owner", "not_authorized"), ("deadline", "expired"), ("country", "missing_country"),
    ("type", "not_peace"), ("pending", "missing"),
])
def test_all_authoritative_validation_uses_committed_state(tmp_path, monkeypatch, change, expected):
    db = _database(tmp_path)
    trade = offer(db)
    service = TradeService(db, clock=lambda: 11.0)
    original = db.commit
    def commit(mutator, **kwargs):
        def changed(state):
            if change == "owner":
                state["players"]["3"]["countries"].clear()
            elif change == "deadline":
                state["trades"][trade.trade_id]["expires_at"] = 11.0
            elif change == "country":
                state["countries"].pop("A")
            elif change == "type":
                state["trades"][trade.trade_id]["trade_type"] = "silent"
            else:
                state["trades"].pop(trade.trade_id)
            mutator(state)
        return original(changed, **kwargs)
    monkeypatch.setattr(db, "commit", commit)
    assert terminate(service, trade, "reject").status == expected
    assert not db.snapshot().get("terminated_peace_offers")
    assert not db.snapshot()["completed_trades"]


@pytest.mark.parametrize("deadline", [None, True, float("nan"), float("inf")])
def test_terminal_requires_real_persisted_deadline(tmp_path, deadline):
    db = _database(tmp_path)
    trade = offer(db)
    def mutate(s):
        if deadline is None:
            s["trades"][trade.trade_id].pop("expires_at")
        else:
            s["trades"][trade.trade_id]["expires_at"] = deadline
    db.commit(mutate)
    disk = db.path.read_bytes()
    assert terminate(TradeService(db, clock=lambda: 11), trade, "reject").status == "invalid_trade"
    assert db.path.read_bytes() == disk


@pytest.mark.parametrize("action", ["reject", "withdraw"])
def test_invalid_historical_electorate_does_not_block_terminal_authority(tmp_path, action):
    db = _database(tmp_path)
    trade = offer(db)
    db.commit(lambda s: s["trades"][trade.trade_id].update(signatures={"A": {}, "B": {}}))
    assert terminate(TradeService(db, clock=lambda: 11), trade, action).status in ("rejected", "withdrawn")


def test_direct_peace_execution_at_deadline_cannot_beat_expiry(tmp_path):
    db = _database(tmp_path)
    trade = offer(db)
    db.commit(lambda s: [signers.update({actor: True for actor in signers})
                         for signers in s["trades"][trade.trade_id]["signatures"].values()])
    assert TradeService(db, clock=lambda: 40).execute(trade, caps={}).status == "expired"
    assert not db.snapshot()["completed_trades"]
    assert not db.snapshot().get("terminated_peace_offers")


@pytest.mark.parametrize("field,value", [
    ("status", "success"), ("actor_user_id", True), ("terminated_at", float("nan")),
    ("to_country", "A"), ("trade_id", "other"),
])
def test_terminal_receipt_validation_during_commit_and_reload(tmp_path, field, value):
    import json

    db = _database(tmp_path)
    trade = offer(db)
    terminate(TradeService(db, clock=lambda: 11), trade, "reject")
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match="peace offer terminal"):
        db.commit(lambda s: s["terminated_peace_offers"][trade.trade_id].update({field: value}))
    assert db.snapshot() == before and db.path.read_bytes() == disk
    broken = deepcopy(before)
    broken["terminated_peace_offers"][trade.trade_id][field] = value
    path = tmp_path / "invalid.json"
    path.write_text(json.dumps(broken))
    with pytest.raises(ValueError, match="peace offer terminal"):
        Database(path=path, remote_mirror=None)


@pytest.mark.anyio
async def test_terminal_locale_overrides_and_refresh_keep_correct_buttons(tmp_path):
    db = _database(tmp_path)
    trade = offer(db)
    config, context = _telegram_context(db)
    context.application.bot_data["locale_overrides"] = {
        "en": {"trade": {"reject_peace": "Decline this offer"},
               "trade_notifications": {"rejected": "Offer declined."}}}
    await trades.broadcast_trade(context, trade, db.snapshot())
    db.commit(lambda s: s["trades"][trade.trade_id].update(expires_at=10**12))
    await trades.update_trade_notifications(context, trade)
    assert context.bot.edit_message_text.await_count == 3
    call = next(c for c in context.bot.edit_message_text.await_args_list if c.kwargs["chat_id"] == 3)
    assert any(b.text == "Decline this offer" for row in call.kwargs["reply_markup"].inline_keyboard for b in row)
    context.bot.edit_message_text.reset_mock()
    await trades.handle_trade_actions(_query(3), ["reject", trade.trade_id], context, config, db)
    assert all(c.kwargs["text"].endswith("Offer declined.") for c in context.bot.edit_message_text.await_args_list)


@pytest.mark.anyio
async def test_terminal_notice_and_callback_are_bounded_with_long_plain_names(tmp_path):
    db = _database(tmp_path)
    trade = offer(db)
    config, context = _telegram_context(db)
    await trades.broadcast_trade(context, trade, db.snapshot())
    db.commit(lambda s: (s["trades"][trade.trade_id].update(expires_at=10**12),
                         s["players"]["1"].update(name="<script>&🙂" * 1000)))
    context.application.bot_data["locale_overrides"] = {
        "en": {"trade_notifications": {"rejected": "Declined 🙂 " * 30}}}
    query = _query(3)
    await trades.handle_trade_actions(query, ["reject", trade.trade_id], context, config, db)
    assert len(query.answer.await_args.args[0].encode("utf-16-le")) // 2 <= 200
    for call in context.bot.edit_message_text.await_args_list:
        text = call.kwargs["text"]
        assert text.startswith("Declined 🙂 ") and text.endswith("…")
        assert len(text.encode("utf-16-le")) // 2 <= 4096
        assert call.kwargs.get("parse_mode") is None  # Names remain literal plain text.
        assert call.kwargs["reply_markup"] is None
