"""Manual removal uses the same session-bound, registration-preserving workflow."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.database import Database
from bot.models import Trade
from bot.telegram import admin_countries
from bot.telegram.common import get_translator
from bot.telegram.trades import handle_trade_actions, update_trade_notifications
from bot.telegram.text_router import handle_text_message
from bot.utils import trade_to_record
from test_admin_multi_country_assignment import _setup
from test_test_mode import _environment, _query, _route


def _buttons(call):
    buttons = [button for row in call.kwargs["reply_markup"].inline_keyboard for button in row]
    assert all(len(button.callback_data.encode()) <= 64 for button in buttons)
    return buttons


def _callback(call, fragment):
    return next(button.callback_data for button in _buttons(call) if fragment in button.callback_data)


def _translate(context, language):
    return context.application.bot_data["i18n"].get_translator(language)


def _local_setup(tmp_path, language):
    config, db, context, query, path = _setup(tmp_path)
    db.set_default_language(language)
    # Exercise the actor's preference independently of the database default.
    db.register_player(100, "Admin")
    db.set_player_language(100, language)
    return config, db, context, query, path


async def _manual(context, query):
    await _route(context, query, "admin:remove_player")
    manual = _callback(query.edit_message_text.await_args, ":manual")
    await _route(context, query, manual)
    return manual


async def _text(context, query, value, *, date=None):
    message = SimpleNamespace(
        from_user=query.from_user, text=value, entities=[], caption_entities=[],
        date=date or datetime.now(timezone.utc) + timedelta(seconds=5), edit_date=None,
        reply_text=AsyncMock(),
    )
    await handle_text_message(SimpleNamespace(effective_user=query.from_user, message=message), context)
    return message


def _unchanged(db, before, disk):
    assert db.snapshot() == before
    assert db.path.read_bytes() == disk


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["one", "all"])
async def test_manual_removal_identity_assignments_audit_and_reload(tmp_path, monkeypatch, language, mode):
    _, db, context, query, path = _local_setup(tmp_path, language)
    db.register_player(1, "<Player & One>")
    db.set_player_language(1, "uk")
    db.add_player_country(1, "B")
    db.register_player(2, "Other controller")
    db.add_player_country(2, "A")
    player_before = deepcopy(db.snapshot()["players"]["1"])
    audit = Mock()
    monkeypatch.setattr(admin_countries, "log_game_event", audit)
    before, disk = db.snapshot(), path.read_bytes()
    await _manual(context, query)
    translate = _translate(context, language)
    assert translate("admin_remove_player", "manual_entry_header") in query.edit_message_text.await_args.args[0]
    assert {button.text for button in _buttons(query.edit_message_text.await_args)} == {
        translate("general", "back"), translate("general", "cancel"),
    }
    await _text(context, query, " 1 ")
    _unchanged(db, before, disk)
    screen = context.bot.edit_message_text.await_args
    assert "&lt;Player &amp; One&gt;" in screen.args[0]
    assert translate("admin_remove_player", "player_details", user_id=1, countries="A, B") in screen.args[0]
    assert "awaiting_input" not in context.user_data
    assert {translate("admin_remove_player", "remove_one_button", country=c) for c in ("A", "B")} <= {
        button.text for button in _buttons(screen)
    }
    action = _callback(screen, ":one:0:" if mode == "one" else ":all:")
    await _route(context, query, action)
    expected = ["B"] if mode == "one" else []
    state = db.snapshot()
    assert state["players"]["1"] == {**player_before, "countries": expected}
    assert state["countries"]["A"]["players"] == [2]
    assert state["countries"]["B"]["players"] == ([1] if expected else [])
    assert state["players"]["2"] == before["players"]["2"]
    assert Database(path=path, remote_mirror=None).snapshot() == state
    assert translate("admin_panel", "player_unassigned", player="&lt;Player &amp; One&gt;", country="A" if mode == "one" else "A, B") in query.edit_message_text.await_args.args[0]
    assert translate("admin_assign_player", "current_countries", countries="B" if expected else translate("general", "none")) in query.edit_message_text.await_args.args[0]
    audit.assert_called_once()
    assert audit.call_args.args == ("admin_player_unassignment",)
    assert audit.call_args.kwargs["metadata"]["previous_countries"] == ["A", "B"]
    assert audit.call_args.kwargs["metadata"]["new_countries"] == expected
    assert audit.call_args.kwargs["metadata"]["mode"] == mode
    after, disk = state, path.read_bytes()
    await _route(context, query, action)
    _unchanged(db, after, disk)
    audit.assert_called_once()


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("value,error", [
    ("hello", "integer"), ("1.5", "integer"), ("", "integer"),
    ("0", "player"), ("-1", "player"), ("999", "player"),
    ("3", "player"), ("4", "countries"),
])
async def test_invalid_manual_ids_do_not_write_or_create_players(tmp_path, language, value, error):
    _, db, context, query, _ = _local_setup(tmp_path, language)
    db.register_player(3, "Reserved")
    db.add_player_country(3, "A")
    db.update(lambda state: state["players"]["3"].update(registered=False))
    db.register_player(4, "Unassigned")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _manual(context, query)
    message = await _text(context, query, value)
    translate = _translate(context, language)
    expected = (translate("validation", "invalid_integer") if error == "integer" else
                translate("admin_remove_player", "no_countries" if error == "countries" else "errors.invalid_player"))
    assert message.reply_text.await_args.args[0] == expected
    _unchanged(db, before, disk)
    assert context.user_data["admin_state"]["stage"] == "manual"
    assert context.user_data["awaiting_input"]["handler"] == "remove_player_manual"
    # A rejection must leave a usable retry, without a new selection flow.
    await _text(context, query, "1")
    assert context.user_data["admin_state"]["selected_player"] == 1
    assert "awaiting_input" not in context.user_data
    _unchanged(db, before, disk)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("navigation", ["back", "cancel"])
async def test_back_returns_to_same_page_and_cancel_to_panel_clearing_input(tmp_path, language, navigation):
    _, db, context, query, _ = _local_setup(tmp_path, language)
    for user_id in range(10, 24):
        db.register_player(user_id, f"Player {user_id}")
        db.add_player_country(user_id, "A")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, "admin:remove_player")
    first_page = _callback(query.edit_message_text.await_args, ":select:")
    await _route(context, query, _callback(query.edit_message_text.await_args, ":page:1"))
    second_page_ids = [b.callback_data.rsplit(":", 1)[-1] for b in _buttons(query.edit_message_text.await_args) if ":select:" in b.callback_data]
    await _route(context, query, _callback(query.edit_message_text.await_args, ":manual"))
    manual_state = deepcopy(context.user_data["admin_state"])
    callback = manual_state[f"input_{navigation}_callback"]
    await _route(context, query, callback)
    assert "awaiting_input" not in context.user_data
    if navigation == "back":
        assert context.user_data["admin_state"]["stage"] == "player"
        assert context.user_data["admin_state"]["player_page"] == 1
        assert [b.callback_data.rsplit(":", 1)[-1] for b in _buttons(query.edit_message_text.await_args) if ":select:" in b.callback_data] == second_page_ids
        new_generation = context.user_data["admin_state"]["player_generation"]
        await _route(context, query, first_page)
        await _route(context, query, callback)  # Expired Back cannot discard a newer flow.
        assert context.user_data["admin_state"]["player_generation"] == new_generation
    else:
        assert not context.user_data.get("admin_state", {}).get("flow")
        assert _translate(context, language)("admin_panel", "heading") == query.edit_message_text.await_args.args[0]
    await _text(context, query, "1")
    assert not context.user_data.get("admin_state", {}).get("selected_player")
    _unchanged(db, before, disk)


@pytest.mark.anyio
async def test_old_picker_manual_and_confirmation_cannot_retarget_new_flow(tmp_path):
    _, db, context, query, _ = _local_setup(tmp_path, "en")
    await _route(context, query, "admin:remove_player")
    old_select = _callback(query.edit_message_text.await_args, ":select:")
    old_manual = _callback(query.edit_message_text.await_args, ":manual")
    await _route(context, query, old_manual)
    old_cancel = context.user_data["admin_state"]["input_cancel_callback"]
    await _text(context, query, "1")
    stale = _callback(context.bot.edit_message_text.await_args, ":all:")
    back = _callback(context.bot.edit_message_text.await_args, ":back:")
    await _route(context, query, back)
    current_select = _callback(query.edit_message_text.await_args, ":select:")
    before, disk = db.snapshot(), db.path.read_bytes()
    for callback in (old_select, old_manual, old_cancel, stale, back, "admin:remove_player:select:1"):
        await _route(context, query, callback)
        assert query.answer.await_args.args[0] == _translate(context, "en")("admin_assign_player", "selection_expired")
        assert context.user_data["admin_state"]["stage"] == "player"
        _unchanged(db, before, disk)
    await _route(context, query, current_select)
    action = _callback(query.edit_message_text.await_args, ":all:")
    db.add_player_country(1, "B")
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(context, query, action)
    _unchanged(db, before, disk)
    assert query.answer.await_args.args[0] == _translate(context, "en")("admin_assign_player", "selection_expired")


@pytest.mark.anyio
@pytest.mark.parametrize("stage", ["entry", "text", "confirm"])
async def test_current_admin_authority_is_required_at_every_step(tmp_path, stage):
    config, db, context, query, _ = _local_setup(tmp_path, "en")
    config.admins = []
    db.add_admin(100)
    if stage != "entry":
        await _manual(context, query)
    if stage == "confirm":
        await _text(context, query, "1")
        action = _callback(context.bot.edit_message_text.await_args, ":all:")
    db.remove_admin(100)
    before, disk = db.snapshot(), db.path.read_bytes()
    if stage == "text":
        message = await _text(context, query, "1")
        assert message.reply_text.await_args.args[0] == _translate(context, "en")("errors", "not_admin")
        assert "awaiting_input" not in context.user_data
    else:
        await _route(context, query, action if stage == "confirm" else "admin:remove_player")
        assert query.edit_message_text.await_args.args[0] == _translate(context, "en")("admin_panel", "not_admin")
    _unchanged(db, before, disk)


@pytest.mark.anyio
@pytest.mark.parametrize("expiry", ["state", "registration", "ownership"])
async def test_expired_text_or_changed_player_cannot_remove(tmp_path, expiry):
    _, db, context, query, _ = _local_setup(tmp_path, "en")
    await _manual(context, query)
    if expiry == "state":
        context.user_data.pop("admin_state")
        before, disk = db.snapshot(), db.path.read_bytes()
        message = await _text(context, query, "1")
        assert message.reply_text.await_args.args[0] == _translate(context, "en")("admin_assign_player", "selection_expired")
        assert "awaiting_input" not in context.user_data
    else:
        await _text(context, query, "1")
        action = _callback(context.bot.edit_message_text.await_args, ":all:")
        if expiry == "registration":
            db.update(lambda state: state["players"]["1"].update(registered=False))
        else:
            db.unassign_player(1)
        before, disk = db.snapshot(), db.path.read_bytes()
        await _route(context, query, action)
    _unchanged(db, before, disk)


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["one", "all"])
async def test_atomic_save_failure_keeps_assignments_and_confirmation_retry(tmp_path, monkeypatch, mode):
    _, db, context, query, _ = _local_setup(tmp_path, "en")
    db.add_player_country(1, "B")
    await _manual(context, query)
    await _text(context, query, "1")
    action = _callback(context.bot.edit_message_text.await_args, ":one:0:" if mode == "one" else ":all:")
    audit = Mock()
    monkeypatch.setattr(admin_countries, "log_game_event", audit)
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as failure:
        failure.setattr(db._store, "save", Mock(side_effect=OSError("isolated save failure")))
        with pytest.raises(OSError, match="isolated save failure"):
            await _route(context, query, action)
    _unchanged(db, before, disk)
    audit.assert_not_called()
    await _route(context, query, action)
    assert db.get_player_countries(1) == (["B"] if mode == "one" else [])
    audit.assert_called_once()


@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["one", "all"])
async def test_manual_unassignment_refreshes_trade_authorization(tmp_path, mode):
    _, db, context, query, _ = _local_setup(tmp_path, "en")
    db.add_player_country(1, "C")
    db.register_player(2, "Other")
    db.add_player_country(2, "B")
    trade = Trade(
        trade_id="7", from_country="A", to_country="B", offer_from={"money": 1}, offer_to={},
        signatures={"A": {1: False}, "B": {2: False}},
        created_at=datetime.now(timezone.utc).timestamp(),
        expires_at=(datetime.now(timezone.utc) + timedelta(hours=1)).timestamp(),
        notifications=[{"chat_id": 1, "message_id": 7, "language": "uk"}],
    )
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    await update_trade_notifications(context, trade)
    assert any(button.callback_data.startswith("trade:sign:") for button in _buttons(context.bot.edit_message_text.await_args))
    await _manual(context, query)
    await _text(context, query, "1")
    action = _callback(context.bot.edit_message_text.await_args, ":one:0:" if mode == "one" else ":all:")
    context.bot.edit_message_text.reset_mock()
    await _route(context, query, action)
    refreshed = context.bot.edit_message_text.await_args
    assert refreshed.kwargs["chat_id"] == 1 and refreshed.kwargs["message_id"] == 7
    assert not any(button.callback_data.startswith("trade:sign:") for button in _buttons(refreshed))
    assert db.is_player_registered(1)
    assert db.get_player_countries(1) == (["C"] if mode == "one" else [])
    before, disk = db.snapshot(), db.path.read_bytes()
    player_query = _query(actor=1)
    await handle_trade_actions(player_query, ["sign", "7"], context, context.application.bot_data["config"], db)
    _unchanged(db, before, disk)
    assert player_query.answer.await_args.args[0] == get_translator(context, 1)("trade_errors", "not_part_of_trade")


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_manual_removal_isolated_and_switch_invalidates_text_and_callbacks(tmp_path, mode):
    manager, app, contexts = _environment(tmp_path, "en")
    context, query = contexts[91], _query()
    # Materialize only temporary runtime databases, with the same ID in all modes.
    countries = {}
    for target in ("testing", "showcase", "normal"):
        if manager.mode != target:
            manager.switch(app, mode=target, actor_user_id=91)
        db = manager.active
        country = next(iter(db.snapshot()["countries"]))
        db.register_player(11, "Shared ID")
        db.add_player_country(11, country)
        countries[target] = country
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=91)
    databases = {"normal": manager.normal, "testing": manager.testing, "showcase": manager.showcase}
    before = {key: (db.snapshot(), db.path.read_bytes()) for key, db in databases.items()}
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=5)
    await _manual(context, query)
    await _text(context, query, "11")
    action = _callback(context.bot.edit_message_text.await_args, ":all:")
    await _route(context, query, action)
    assert manager.active.get_player_countries(11) == []
    assert manager.active.is_player_registered(11)
    assert Database(path=manager.active.path, remote_mirror=None).snapshot() == manager.active.snapshot()
    for key, db in databases.items():
        if key != mode:
            _unchanged(db, *before[key])
    # Both an unanswered prompt and a pending confirmation expire across switches.
    db = manager.active
    db.add_player_country(11, countries[mode])
    for stage in ("manual", "action"):
        query.message.date = datetime.now(timezone.utc) + timedelta(seconds=5)
        old_manual = await _manual(context, query)
        if stage == "action":
            await _text(context, query, "11")
            pending_action = _callback(context.bot.edit_message_text.await_args, ":all:")
        old_date = datetime.now(timezone.utc) - timedelta(seconds=5)
        other = "testing" if mode != "testing" else "normal"
        manager.switch(app, mode=other, actor_user_id=91)
        manager.switch(app, mode=mode, actor_user_id=91)
        before = {key: (db.snapshot(), db.path.read_bytes()) for key, db in databases.items()}
        message = await _text(context, query, "11", date=old_date)
        assert message.reply_text.await_args.args[0] == get_translator(context, 91)("test_mode", "stale_message")
        query.message.date = datetime.now(timezone.utc) + timedelta(seconds=5)
        # Fresh message timestamps still cannot revive an obsolete callback token.
        await _route(context, query, old_manual)
        if stage == "action":
            await _route(context, query, pending_action)
        await _text(context, query, "11")
        for key, db in databases.items():
            _unchanged(db, *before[key])
        assert "awaiting_input" not in context.user_data
