"""Country trade access across persistence, effects, workflows, and races."""
import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
import time

import pytest

from bot.application import CountryService, MoveService, TradeService
from bot.config import BotConfig, CountryConfig, CountryModifiers
from bot.database import Database, country_record_from_template
from bot.domain.effects import EffectError, apply_effects, normalize_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.target_slots import selected_effects, validate_slot_effects
from bot.domain.trades import apply_trade, validate_trade
from bot.i18n import I18nManager
from bot.models import Trade
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram import trades as telegram_trades
from bot.telegram.admin_primitives import parse_branch_effects, render_effects_text
from bot.utils import build_country, trade_to_record, trade_from_record


def _country(name, money=20):
    return {"name": name, "flag": "🏳️", "resources": {"money": money},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": []}


def _db(tmp_path, *, dual=False):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", _country("A"))
    db.create_country("B", _country("B", 0))
    for user_id, country in ((1, "A"), (2, "B")):
        db.register_player(user_id, name=str(user_id))
        db.assign_player(user_id, country)
    if dual:
        db.add_player_country(1, "B")
    return db


def _create(db, kind="silent", *, actor=1, now=10, white_peace=False):
    return TradeService(db, clock=lambda: now).create(
        actor_user_id=actor, from_country="A", to_country="B", offer_from={} if white_peace else {"money": 5},
        offer_to={}, trade_type="peace" if white_peace else kind, timeout_seconds=30)


def _access(db, country, value):
    expected = db.snapshot()["countries"][country]["can_trade"]
    assert CountryService(db).set_trade_access(
        country=country, expected=expected, enabled=value) == "updated"


def test_legacy_default_false_round_trip_and_strict_rejection(tmp_path):
    path = tmp_path / "db.json"
    path.write_text(json.dumps({"countries": {"A": _country("A")}}), encoding="utf-8")
    db = Database(path=path, remote_mirror=None)
    assert db.snapshot()["countries"]["A"]["can_trade"] is True
    _access(db, "A", False)
    assert Database(path=path, remote_mirror=None).snapshot()["countries"]["A"]["can_trade"] is False
    assert build_country(db.snapshot()["countries"]["A"]).can_trade is False
    for malformed in ("false", 0, None, [], {}):
        before = db.snapshot()
        with pytest.raises(ValueError, match="can_trade"):
            db.commit(lambda state: state["countries"]["A"].update(can_trade=malformed))
        assert db.snapshot() == before
        payload = db.snapshot()
        payload["countries"]["A"]["can_trade"] = malformed
        with pytest.raises(ValueError, match="can_trade"):
            db.replace_data(payload)
        assert db.snapshot() == before


def test_template_can_seed_false_without_coercion():
    template = CountryConfig(name="A", flag="🏳️", resources={}, can_trade=False)
    assert country_record_from_template(template, CountryModifiers())["can_trade"] is False
    with pytest.raises(ValueError):
        CountryConfig(name="A", flag="🏳️", resources={}, can_trade="false")


def test_typed_flag_effect_is_strict_atomic_and_independent_of_spirit():
    flag = {"type": "set_country_flag", "target": {"fixed": "B"},
            "flag": "can_trade", "value": False}
    source = {"countries": {"A": _country("A"), "B": _country("B")},
              "spirits": {"s": {"active": True}}, "global_variables": {"move_number": 1}}
    assert parse_branch_effects("effects: " + json.dumps([flag])) == [flag]
    assert "trade access" in render_effects_text([flag])
    outcomes = apply_effects(source, {"effects": [flag]}, EvaluationContext("A", 1))
    assert outcomes[0]["before"] is True and outcomes[0]["after"] is False
    assert source["countries"]["B"]["can_trade"] is False
    assert source["spirits"]["s"]["active"] is True
    before = deepcopy(source)
    with pytest.raises(EffectError):
        apply_effects(source, {"effects": [flag, {"type": "add_resource", "target": "acting",
                                                   "resource": "money", "value": -999}]},
                      EvaluationContext("A", 1))
    assert source == before
    for bad in ({**flag, "value": "false"}, {**flag, "value": 0},
                {**flag, "flag": "other"}):
        with pytest.raises(EffectError):
            normalize_effects([bad])


def test_typed_flag_effect_runs_in_decision_commit(tmp_path):
    db = _db(tmp_path)
    db.upsert_control_decision("A", {
        "number": 1, "name": "Close trade", "max_uses": 1,
        "effects": [{"type": "set_country_flag", "target": {"fixed": "B"},
                     "flag": "can_trade", "value": False}],
    })
    from bot.application import DecisionWarService
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    assert "A" in MoveService(db).progress(caps={}, expected_move=1).applied_decisions
    assert db.snapshot()["countries"]["B"]["can_trade"] is False


def test_country_flag_effect_respects_optional_target_binding():
    flag = {"type": "set_country_flag", "target": {"binding": "other"},
            "flag": "can_trade", "value": False}
    slots = [{"bindings": ["first", "other"], "min": 1}]
    validate_slot_effects(slots, [[flag]])
    assert selected_effects([flag], slots, {"first": "A"}) == []
    assert selected_effects([flag], slots, {"first": "A", "other": "B"}) == [flag]
    with pytest.raises(ValueError, match="undeclared"):
        validate_slot_effects(slots, [[{**flag, "target": {"binding": "missing"}}]])


@pytest.mark.parametrize("kind,white_peace", [("silent", False), ("standard", False), ("peace", False), ("peace", True)])
@pytest.mark.parametrize("blocked", ["A", "B"])
def test_blocked_creation_and_queued_trade_all_types(tmp_path, kind, blocked, white_peace):
    db = _db(tmp_path)
    if kind == "peace":
        db.commit(lambda state: state["wars"].update({
            "A|B": {"countries": ["A", "B"], "started_at": 1, "ended_at": None}}))
    service = TradeService(db, clock=lambda: 10)
    _access(db, blocked, False)
    before = db.snapshot()
    with pytest.raises(ValueError, match="trade_blocked"):
        _create(db, kind, white_peace=white_peace)
    assert db.snapshot() == before
    _access(db, blocked, True)
    trade = _create(db, kind, white_peace=white_peace)
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={}).status == "signed"
    _access(db, blocked, False)
    pending = db.snapshot()
    assert service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={}).status == "trade_blocked"
    assert service.execute(trade, caps={}).status in {"trade_blocked", "not_fully_signed"}
    assert db.snapshot() == pending
    if kind == "peace":
        assert db.snapshot()["wars"]["A|B"]["ended_at"] is None
    assert validate_trade(db.snapshot(), trade) == "trade_blocked"
    with pytest.raises(ValueError):
        db.commit(lambda state: apply_trade(state, trade))
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=False, caps={}).status == "revoked"
    _access(db, blocked, True)
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={}).status == "signed"
    assert service.set_signature(trade_id=trade.trade_id, user_id=2, signed=True, caps={}).status == "success"
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == (20 if white_peace else 15)
    assert state["countries"]["B"]["resources"]["money"] == (0 if white_peace else 5)
    assert trade.trade_id not in state["trades"]
    assert len(state["settings"]["pending_trade_broadcasts"]) == (kind == "standard")
    if kind == "peace":
        assert state["wars"]["A|B"]["ended_at"] is not None


def test_dual_controller_cannot_half_sign_and_blocked_trade_expires(tmp_path):
    db = _db(tmp_path, dual=True)
    trade = _create(db)
    service = TradeService(db, clock=lambda: 10)
    _access(db, "B", False)
    before = db.snapshot()["trades"][trade.trade_id]
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={}).status == "trade_blocked"
    assert db.snapshot()["trades"][trade.trade_id] == before
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=False, caps={}).status == "revoked"
    assert TradeService(db, clock=lambda: 41).expire(trade.trade_id) is not None
    assert trade.trade_id not in db.snapshot()["trades"]


def test_pre_signed_pending_trade_stays_and_executes_after_reopen(tmp_path):
    db = _db(tmp_path)
    trade = _create(db)
    db.upsert_trade(trade.trade_id, trade_to_record(Trade(
        trade.trade_id, "A", "B", {"money": 5}, {},
        {"A": {1: True}, "B": {2: True}}, 10, 40,
    )))
    _access(db, "B", False)
    before = db.snapshot()
    service = TradeService(db, clock=lambda: 20)
    result = service.execute(trade, caps={})
    assert result.status == "trade_blocked"
    assert db.snapshot() == before
    _access(db, "B", True)
    assert service.execute(trade, caps={}).status == "success"
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 5


def test_direct_execution_keeps_missing_country_failure_lifecycle(tmp_path):
    db = _db(tmp_path)
    trade = _create(db)
    db.upsert_trade(trade.trade_id, trade_to_record(Trade(
        trade.trade_id, "A", "B", {"money": 5}, {},
        {"A": {1: True}, "B": {2: True}}, 10, 40,
    )))
    db.commit(lambda state: state["countries"].pop("B"))
    assert TradeService(db, clock=lambda: 20).execute(trade, caps={}).status == "missing_country"
    assert trade.trade_id not in db.snapshot()["trades"]


def test_send_revalidates_origin_ownership_and_flag(tmp_path):
    db = _db(tmp_path)
    db.remove_player_country(1, "A")
    with pytest.raises(ValueError, match="origin_not_controlled"):
        _create(db)
    db.add_player_country(1, "A")
    _access(db, "A", False)
    with pytest.raises(ValueError, match="trade_blocked"):
        _create(db)


def test_save_failure_rolls_back_flag_and_race_final_sign(tmp_path):
    db = _db(tmp_path)
    trade = _create(db)
    service = TradeService(db, clock=lambda: 10)
    assert service.set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={}).status == "signed"
    before = db.snapshot()
    save = db._store.save
    db._store.save = Mock(side_effect=OSError("save failed"))
    with pytest.raises(OSError, match="save failed"):
        CountryService(db).set_trade_access(country="B", expected=True, enabled=False)
    assert db.snapshot() == before
    db._store.save = save
    with ThreadPoolExecutor(max_workers=2) as pool:
        signing = pool.submit(service.set_signature, trade_id=trade.trade_id, user_id=2,
                              signed=True, caps={})
        blocking = pool.submit(CountryService(db).set_trade_access,
                               country="B", expected=True, enabled=False)
        sign_status, block_status = signing.result().status, blocking.result()
    assert block_status == "updated"
    state = db.snapshot()
    if sign_status == "success":
        assert trade.trade_id not in state["trades"]
        assert state["countries"]["B"]["resources"]["money"] == 5
    else:
        assert sign_status == "trade_blocked"
        assert trade.trade_id in state["trades"]
        assert state["countries"]["B"]["resources"]["money"] == 0
    assert state["countries"]["B"]["can_trade"] is False


@pytest.mark.anyio
async def test_player_send_and_sign_show_blocked_policy(tmp_path):
    db = _db(tmp_path)
    config = BotConfig(bot_token="123:test", trade_timeout_seconds=300,
                       enable_i18n=True, default_language="en")
    context = SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data={"db": db, "config": config,
                                              "i18n": I18nManager(config),
                                              "resource_caps": {}, "resource_emojis": {}}),
        bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()),
        job_queue=SimpleNamespace(run_once=Mock()),
    )
    query = SimpleNamespace(from_user=SimpleNamespace(id=1),
                            message=SimpleNamespace(chat_id=1, message_id=10),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    draft = telegram_trades.ensure_trade_draft(context, 1, "A")
    draft["target"] = "B"
    draft["offer_from"]["money"] = 5
    _access(db, "B", False)
    await telegram_trades.finalize_trade(query, context, config, db, draft)
    assert "blocked" in query.answer.await_args.args[0]
    assert db.snapshot()["trades"] == {}
    _access(db, "B", True)
    trade = TradeService(db, clock=time.time).create(
        actor_user_id=1, from_country="A", to_country="B", offer_from={"money": 5},
        offer_to={}, trade_type="silent", timeout_seconds=300)
    _access(db, "B", False)
    await telegram_trades.set_trade_signature(query, context, config, db, trade.trade_id, signed=True)
    assert "pending" in query.answer.await_args.args[0]
    assert db.snapshot()["trades"][trade.trade_id]["signatures"]["A"]["1"] is False
    translator = I18nManager(config).get_translator("uk")
    notice = telegram_trades._blocked_trade_notice(db.snapshot(), trade, translator)
    assert "адміністратор" in notice and "B" in notice


@pytest.mark.anyio
async def test_admin_control_uses_live_expected_value_and_role_gate(tmp_path):
    db = _db(tmp_path)
    config = BotConfig(bot_token="123:test", admins=[99], sysadmins=[])
    db.add_admin(99)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config)}), user_data={})
    query = SimpleNamespace(from_user=SimpleNamespace(id=99),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    await handle_admin_actions(query, "trade_access", context, config, db)
    keyboard = query.edit_message_text.await_args.kwargs["reply_markup"]
    select = keyboard.inline_keyboard[0][0].callback_data.removeprefix("admin:")
    await handle_admin_actions(query, select, context, config, db)
    detail = query.edit_message_text.await_args
    assert "Allowed" in detail.args[0]
    callback = detail.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.removeprefix("admin:")
    _access(db, "A", False)
    await handle_admin_actions(query, callback, context, config, db)
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot()["countries"]["A"]["can_trade"] is False
    await handle_admin_actions(query, "trade_access", context, config, db)
    select = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.removeprefix("admin:")
    await handle_admin_actions(query, select, context, config, db)
    detail = query.edit_message_text.await_args
    assert "Blocked" in detail.args[0] and "Restore access" in detail.args[0]
    callback = detail.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.removeprefix("admin:")
    await handle_admin_actions(query, callback, context, config, db)
    assert db.snapshot()["countries"]["A"]["can_trade"] is True
    await handle_admin_actions(query, callback, context, config, db)
    assert query.answer.await_args.kwargs["show_alert"] is True
    await handle_admin_actions(query, "trade_access:help", context, config, db)
    assert "complete from campaign start" in query.edit_message_text.await_args.args[0]
    state = context.user_data["admin_state"]
    assert "trade_history" in state["help_session"]["topics"]
    while "completed_trade_count" not in query.edit_message_text.await_args.args[0]:
        token = next(k for k, v in state["keyboard_tokens"]["help_topics"]["values"].items() if type(v) is int and v > 0)
        await handle_admin_actions(query, f"help_topic:{token}", context, config, db)
    db.commit(lambda state: state["completed_trade_coverage"].update(
        status="incomplete_before_cutover", cutover_at=1.0))
    await handle_admin_actions(query, "trade_access:help", context, config, db)
    assert "before the ledger cutover is incomplete" in query.edit_message_text.await_args.args[0]
    outsider = SimpleNamespace(from_user=SimpleNamespace(id=55),
                               edit_message_text=AsyncMock(), answer=AsyncMock())
    await handle_admin_actions(outsider, "trade_access", context, config, db)
    assert db.snapshot()["countries"]["A"]["can_trade"] is True


def _alpha_context(db, language):
    config = BotConfig(bot_token="123:test", enable_i18n=True, default_language=language)
    for user_id in (1, 2):
        db.set_player_language(user_id, language)
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={
        "db": db, "config": config, "i18n": I18nManager(config)}),
        bot=SimpleNamespace(send_message=AsyncMock(return_value=SimpleNamespace(
            chat=SimpleNamespace(id=2), message_id=10)), edit_message_text=AsyncMock()),
        job_queue=SimpleNamespace(run_once=Mock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=1),
                            message=SimpleNamespace(chat_id=1, message_id=10),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    return config, context, query


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("kind", ["origin", "target"])
async def test_alpha_blocked_country_labels_and_persistent_selection_feedback(tmp_path, language, kind):
    import importlib
    main = importlib.import_module("bot.main")
    db = _db(tmp_path, dual=kind == "origin")
    config, context, query = _alpha_context(db, language)
    _access(db, "B", False)
    async def route(data):
        query.data = data
        await main.handle_callback(SimpleNamespace(callback_query=query), context)
    await route("trade:start")
    buttons = [button for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row]
    blocked = next(button for button in buttons if button.text == "❌ B")
    if kind == "origin":
        assert any(button.text == "✅ A" for button in buttons)
    await route(blocked.callback_data)
    rendered = query.edit_message_text.await_args
    assert "B" in rendered.args[0]
    assert ("Admin must restore" if language == "en" else "Адміністратор має відновити") in rendered.args[0]
    assert any(button.text == "❌ B" for row in rendered.kwargs["reply_markup"].inline_keyboard for button in row)
    assert db.snapshot()["trades"] == {}
    assert not context.user_data.get("trade_draft", {}).get("target")
    if kind == "origin":
        allowed = next(button for row in rendered.kwargs["reply_markup"].inline_keyboard for button in row if button.text == "✅ A")
        await route(allowed.callback_data)
        assert context.user_data["trade_draft"]["origin"] == "A"


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_alpha_revoked_access_explains_draft_sign_reopen_and_execution(tmp_path, language):
    db = _db(tmp_path)
    config, context, query = _alpha_context(db, language)
    draft = telegram_trades.ensure_trade_draft(context, 1, "A")
    draft["target"] = "B"
    draft["offer_from"]["money"] = 5
    _access(db, "B", False)
    await telegram_trades.finalize_trade(query, context, config, db, draft)
    assert ("blocked" if language == "en" else "заблоковано") in query.edit_message_text.await_args.args[0]
    assert context.user_data["trade_draft"] is draft
    assert db.snapshot()["trades"] == {}
    _access(db, "B", True)
    trade = TradeService(db, clock=time.time).create(actor_user_id=1, from_country="A", to_country="B",
        offer_from={"money": 5}, offer_to={}, trade_type="silent", timeout_seconds=300)
    TradeService(db).set_signature(trade_id=trade.trade_id, user_id=1, signed=True, caps={})
    _access(db, "B", False)
    query.from_user.id = 2
    await telegram_trades.set_trade_signature(query, context, config, db, trade.trade_id, signed=True)
    text = query.edit_message_text.await_args.args[0]
    assert "B" in text and ("Signatures remain" if language == "en" else "Підписи зберігаються") in text
    assert db.snapshot()["trades"][trade.trade_id]["signatures"]["A"]["1"] is True
    await telegram_trades.handle_trade_actions(query, ["open", trade.trade_id], context, config, db)
    assert ("Pending" if language == "en" else "Очікування") in context.bot.send_message.await_args.kwargs["text"]
    TradeService(db).add_notification(trade.trade_id, chat_id=2, message_id=10)
    db.commit(lambda state: state["trades"][trade.trade_id]["signatures"]["B"].update({"2": True}))
    current = trade_from_record(db.snapshot()["trades"][trade.trade_id])
    before = db.snapshot()["countries"]
    await telegram_trades.execute_trade(context, config, db, current)
    assert db.snapshot()["countries"] == before
    text = context.bot.edit_message_text.await_args.kwargs["text"]
    assert ("cannot trade" if language == "en" else "не може торгувати") in text
