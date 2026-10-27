from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.wars import NON_PLAYER_COUNTRY
from bot.domain.event_facts import source_refs
from bot.domain.state_changes import country_at_war
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.i18n import I18nManager
from bot.telegram.admin_decisions import _admin_wars_end, _admin_wars_start, _apply_war_id_end
from bot.telegram.admin_help import admin_help_text
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.text_router import handle_text_message
from bot.telegram.common import format_war_lines, format_war_status_lines
from bot.telegram import admin_moves


def _country(name: str, happiness: int = 40) -> dict:
    return {"name": name, "flag": "🏳️", "resources": {"happiness": happiness},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": []}


def _db(tmp_path, *names: str) -> Database:
    db = Database(path=tmp_path / "war.json", remote_mirror=None)
    for name in names:
        db.create_country(name, _country(name))
    return db


def _advance(db: Database) -> None:
    MoveService(db).progress(caps={}, expected_move=db.snapshot()["global_variables"]["move_number"])


def _happiness(db: Database, name: str) -> int:
    return db.snapshot()["countries"][name]["resources"]["happiness"]


def test_occurrence_ids_restart_and_metadata_survive_reload(tmp_path):
    db = _db(tmp_path, "A", "B")
    first = db.start_war("B", "A", started_by=3,
                         start_decisions={"A": {"number": 2, "move": 1}})
    assert first["id"] == first["key"] == "war 0"
    assert first["started_move"] == 1
    assert "war 0" in format_war_lines([first], "A")[0]
    assert db.start_war("A", "B")["id"] == "war 0"
    ended = db.end_war("A", "B", ended_by=4, reason="test", metadata={"peace": True})
    assert ended["ended_move"] == 1
    second = DecisionWarService(db, clock=lambda: 17).start_war("A", "B")
    assert second["id"] == "war 1"
    assert second["started_at"] == 17
    assert db.snapshot()["wars"]["war 0"]["end_metadata"] == {"peace": True}
    reloaded = Database(path=tmp_path / "war.json", remote_mirror=None)
    assert reloaded.start_war("B", "A")["id"] == "war 1"
    reloaded.end_war("B", "A")
    assert reloaded.start_war("A", "B")["id"] == "war 2"


def test_removed_participant_does_not_reuse_war_id(tmp_path):
    db = _db(tmp_path, "A", "B", "C")
    assert db.start_war("A", "B")["id"] == "war 0"
    db.delete_country("B")
    assert db.start_war("A", "C")["id"] == "war 1"


def test_long_war_entry_order_flat_per_country_and_zero_clamp(tmp_path):
    db = _db(tmp_path, "A", "B", "C", "D", "E")
    db.commit(lambda state: state["countries"]["A"]["resources"].update(happiness=10))
    db.start_war("A", "B")
    db.start_war("A", "C")
    db.start_war("D", NON_PLAYER_COUNTRY)
    assert country_at_war(db.snapshot(), "D")
    assert country_at_war(db.snapshot(), "D", NON_PLAYER_COUNTRY)
    assert evaluate_tree(
        {"war": {"country": "acting", "with": {"fixed": NON_PLAYER_COUNTRY}}},
        db.snapshot(), EvaluationContext("D", 1),
    ) is True
    for move, expected_a in ((2, 10), (3, 10), (4, 3), (5, 0)):
        _advance(db)
        assert db.snapshot()["global_variables"]["move_number"] == move
        assert _happiness(db, "A") == expected_a
    assert _happiness(db, "B") == 26
    assert _happiness(db, "C") == 26
    assert _happiness(db, "D") == 26
    assert _happiness(db, "E") == 40
    assert NON_PLAYER_COUNTRY not in db.snapshot()["countries"]
    assert NON_PLAYER_COUNTRY not in db.snapshot()["long_war_penalty_receipts"]["5"]
    assert db.snapshot()["long_war_penalty_receipts"]["5"] == list("ABCD")


def test_war_started_in_later_move_and_deleted_participant(tmp_path):
    db = _db(tmp_path, "A", "B", "C")
    for _ in range(4):
        _advance(db)
    war = db.start_war("A", "B")
    assert war["started_move"] == 5
    for _ in range(2):
        _advance(db)
        assert _happiness(db, "A") == 40
    db.commit(lambda state: state["countries"].pop("B"))
    _advance(db)
    assert db.snapshot()["global_variables"]["move_number"] == 8
    assert _happiness(db, "A") == 33
    assert "B" not in db.snapshot()["long_war_penalty_receipts"]["8"]


def test_opening_penalty_precedes_due_trigger_conditions(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.commit(lambda state: state["admins"].append(10))
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "Wait", "max_uses": 1, "resource_changes": {},
    })
    TriggerService(db).save(actor_user_id=10, candidate={
        "name": "After penalty", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 3, "conditions": ["happiness < 40"],
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 5},
        ]},
    })
    db.start_war("A", "B")
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    for _ in range(2):
        _advance(db)
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 40
    result = MoveService(db).progress(caps={}, expected_move=3)
    assert result.applied_triggers
    assert result.applied_triggers[0]["result"]["move"] == 4
    assert _happiness(db, "A") == 33
    state = db.snapshot()
    assert {ref["country"] for ref in source_refs(state, kind="war_duration_reached")} == {"A", "B"}
    penalties = [fact for fact in state["event_facts"].values()
                 if fact["source"]["kind"] == "long_war_penalty"]
    assert {fact["country"] for fact in penalties} == {"A", "B"}
    assert all(fact["payload"]["requested_delta"] == -7 for fact in penalties)


def test_ended_before_boundary_stops_and_restart_resets_age(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.start_war("A", "B")
    _advance(db)
    _advance(db)
    db.end_war("A", "B")
    _advance(db)
    assert _happiness(db, "A") == 40
    restarted = db.start_war("A", "B")
    assert restarted["started_move"] == 4
    for _ in range(2):
        _advance(db)
        assert _happiness(db, "A") == 40
    _advance(db)
    assert _happiness(db, "A") == 33
    db.end_war("A", "B")
    _advance(db)
    assert _happiness(db, "A") == 33


def test_move_retry_and_failed_save_rollback_penalty_receipt_and_move(tmp_path, monkeypatch):
    db = _db(tmp_path, "A", "B")
    db.start_war("A", "B")
    _advance(db)
    _advance(db)
    before = db.snapshot()
    original_write = db._write
    monkeypatch.setattr(db, "_write", lambda: (_ for _ in ()).throw(OSError("save failed")))
    with pytest.raises(OSError):
        MoveService(db).progress(caps={}, expected_move=3)
    assert db.snapshot() == before
    monkeypatch.setattr(db, "_write", original_write)
    MoveService(db).progress(caps={}, expected_move=3)
    assert _happiness(db, "A") == 33
    from bot.application.moves import StaleMoveError
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=3)
    assert _happiness(db, "A") == 33
    assert Database(path=tmp_path / "war.json", remote_mirror=None).snapshot()["long_war_penalty_receipts"]["4"] == ["A", "B"]


def test_move_rewind_does_not_charge_same_country_and_move_twice(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.start_war("A", "B")
    for _ in range(3):
        _advance(db)
    assert _happiness(db, "A") == 33
    db.commit(lambda state: state["global_variables"].update(move_number=3))
    db = Database(path=tmp_path / "war.json", remote_mirror=None)
    _advance(db)
    assert _happiness(db, "A") == 33
    assert db.snapshot()["long_war_penalty_receipts"]["4"] == ["A", "B"]


@pytest.mark.parametrize("started, expected", [
    (None, 5), ("bad", 5), (True, 5), (0, 5), (9, 5), (2, 2),
])
def test_legacy_start_move_normalization_persists(tmp_path, started, expected):
    db = _db(tmp_path, "A", "B")
    db.commit(lambda state: state["global_variables"].update(move_number=5))
    record = {"countries": ["A", "B"], "started_at": 123, "ended_at": None,
              "start_decisions": {"A": {"number": 1, "move": 1}}}
    if started is not None:
        record["started_move"] = started
    db.commit(lambda state: state["wars"].update({"A|B": record}))
    first = Database(path=tmp_path / "war.json", remote_mirror=None)
    war = first.snapshot()["wars"]["A|B"]
    assert war["started_move"] == expected
    assert war["started_at"] == 123
    assert war["start_decisions"] == record["start_decisions"]
    assert war["id"] == "war 0"
    assert DecisionWarService(first).end_war("A", "B", occurrence_id="war 0")["id"] == "war 0"
    assert first.snapshot()["wars"]["A|B"]["ended_move"] == 5
    first.commit(lambda state: state["global_variables"].update(move_number=6))
    second = Database(path=tmp_path / "war.json", remote_mirror=None)
    assert second.snapshot()["wars"]["A|B"]["started_move"] == expected
    assert json.loads((tmp_path / "war.json").read_text())["wars"]["A|B"]["started_move"] == expected


def test_legacy_list_preserves_separate_occurrences_for_same_pair(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.commit(lambda state: state.update(wars=[
        {"countries": ["A", "B"], "started_at": 1, "ended_at": 2},
        {"countries": ["B", "A"], "started_at": 3, "ended_at": None},
    ]))
    reloaded = Database(path=tmp_path / "war.json", remote_mirror=None)
    wars = reloaded.snapshot()["wars"]
    assert set(wars) == {"war 0", "war 1"}
    assert wars["war 0"]["ended_at"] == 2
    assert wars["war 1"]["ended_at"] is None
    assert reloaded.start_war("A", "B")["id"] == "war 1"
    reloaded.end_war("A", "B")
    assert reloaded.start_war("A", "B")["id"] == "war 2"


def test_legacy_timestamp_does_not_age_war(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.commit(lambda state: state["global_variables"].update(move_number=5))
    db.commit(lambda state: state["wars"].update({"A|B": {
        "countries": ["A", "B"], "started_at": 1, "ended_at": None,
    }}))
    db = Database(path=tmp_path / "war.json", remote_mirror=None)
    for _ in range(2):
        _advance(db)
        assert _happiness(db, "A") == 40
    _advance(db)
    assert _happiness(db, "A") == 33


def test_end_and_move_serialize_with_boundary_order(tmp_path):
    db = _db(tmp_path, "A", "B")
    war = db.start_war("A", "B")
    _advance(db)
    _advance(db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        move = pool.submit(_advance, db)
        end = pool.submit(DecisionWarService(db).end_war, "A", "B", occurrence_id=war["key"])
        move.result()
        ended = end.result()
    assert ended["ended_move"] in (3, 4)
    assert _happiness(db, "A") == (40 if ended["ended_move"] == 3 else 33)


def test_concurrent_same_expected_move_applies_once(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.start_war("A", "B")
    _advance(db)
    _advance(db)
    from bot.application.moves import StaleMoveError
    with ThreadPoolExecutor(max_workers=2) as pool:
        attempts = [pool.submit(MoveService(db).progress, caps={}, expected_move=3)
                    for _ in range(2)]
        outcomes = []
        for attempt in attempts:
            try:
                outcomes.append(attempt.result())
            except StaleMoveError:
                outcomes.append("stale")
    assert sum(result == "stale" for result in outcomes) == 1
    assert _happiness(db, "A") == 33


def _admin_context(db):
    config = BotConfig(bot_token="token", admins=[100], enable_i18n=True, default_language="en")
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config)}))
    return config, context


def _query(user_id=100):
    return SimpleNamespace(from_user=SimpleNamespace(id=user_id),
                           edit_message_text=AsyncMock(), answer=AsyncMock())


@pytest.mark.anyio
async def test_admin_list_selection_and_typed_id_reject_stale_targets(tmp_path):
    db = _db(tmp_path, "A", "B")
    first = db.start_war("A", "B")
    config, context = _admin_context(db)
    query = _query()
    await handle_admin_actions(query, "wars:end:list", context, config, db)
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert query.edit_message_text.await_args.args[0].startswith("Select a war to end:")
    select = markup.inline_keyboard[0][0].callback_data
    assert "war 0" in markup.inline_keyboard[0][0].text
    assert context.user_data["awaiting_input"]["handler"] == "war_id_end"
    await handle_admin_actions(query, select.removeprefix("admin:"), context, config, db)
    confirm = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[1][0].callback_data
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)
    assert db.get_war_by_key(first["key"])["ended_move"] == 1
    second = db.start_war("A", "B")
    await handle_admin_actions(query, "wars:end:list", context, config, db)
    message = SimpleNamespace(from_user=SimpleNamespace(id=100), reply_text=AsyncMock())
    await _apply_war_id_end(context, db, "war 0", message)
    assert db.get_war_by_key(second["key"])["ended_at"] is None
    await _apply_war_id_end(context, db, "war 999", message)
    await _apply_war_id_end(context, db, "war nonsense", message)
    typed = SimpleNamespace(text=second["id"], entities=None, caption_entities=None,
                            from_user=message.from_user, reply_text=AsyncMock())
    await handle_text_message(
        SimpleNamespace(effective_user=typed.from_user, message=typed), context)
    assert db.get_war_by_key(second["key"])["ended_move"] == 1
    assert "war 1" in typed.reply_text.await_args.args[0]


@pytest.mark.anyio
async def test_admin_stale_list_confirmation_cannot_end_restarted_war(tmp_path):
    db = _db(tmp_path, "A", "B")
    first = db.start_war("A", "B")
    config, context = _admin_context(db)
    query = _query()
    await handle_admin_actions(query, "wars:end:list", context, config, db)
    select = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
    await handle_admin_actions(query, select.removeprefix("admin:"), context, config, db)
    confirm = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[1][0].callback_data
    db.end_war("A", "B")
    second = db.start_war("A", "B")
    await handle_admin_actions(query, confirm.removeprefix("admin:"), context, config, db)
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.get_war_by_key(first["key"])["ended_at"] is not None
    assert db.get_war_by_key(second["key"])["ended_at"] is None


@pytest.mark.anyio
async def test_war_age_and_next_penalty_are_localized_across_views(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.start_war("A", "B")
    _advance(db)
    _advance(db)
    db = Database(path=db.path, remote_mirror=None)
    config, context = _admin_context(db)
    db.register_player(100)
    query = _query()
    for language, age, eligibility, next_move in (
        ("en", "active move 3", "eligible", "move 4"),
        ("uk", "активний хід 3", "застосовується", "ході 4"),
    ):
        translator = I18nManager(config).get_translator(language)
        line = format_war_lines(db.list_wars(), "A", translator, current_move=3)[0]
        assert age in line and eligibility in line and next_move in line
        summary = format_war_status_lines(db.list_wars(), db.snapshot()["countries"],
                                          translator, current_move=3)
        assert any(age in row for row in summary)
        db.set_player_language(100, language)
        await handle_admin_actions(query, "wars", context, config, db)
        assert age in query.edit_message_text.await_args.args[0]
        await handle_admin_actions(query, "wars:help", context, config, db)
        callbacks = [button.callback_data for row in query.edit_message_text.await_args.kwargs[
            "reply_markup"].inline_keyboard for button in row]
        state = context.user_data["admin_state"]
        assert state["help_session"]["back"] == "admin:wars"
        token = next(k for k, v in state["keyboard_tokens"]["help_topics"]["values"].items() if v == "back")
        assert f"admin:help_topic:{token}" in callbacks
        await handle_admin_actions(query, f"help_topic:{token}", context, config, db)
        assert age in query.edit_message_text.await_args.args[0]
    _advance(db)
    assert "move 5 penalty: eligible" in format_war_lines(
        db.list_wars(), "A", I18nManager(config).get_translator("en"),
        current_move=4)[0]


@pytest.mark.anyio
async def test_malicious_war_mode_and_failed_notification_do_not_repeat_penalty(tmp_path):
    db = _db(tmp_path, "A", "B")
    db.start_war("A", "B")
    config, context = _admin_context(db)
    query = _query()
    await handle_admin_actions(query, "wars:end:confirm:war 0:invalid", context, config, db)
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.get_war_by_key("war 0")["ended_at"] is None
    _advance(db)
    _advance(db)
    context.bot = SimpleNamespace(send_message=AsyncMock(side_effect=RuntimeError("delivery failed")))
    query.message = SimpleNamespace(chat_id=100, delete=AsyncMock())
    before = db.snapshot()
    await admin_moves._admin_next_move(query, ["3"], context, config, db)
    assert db.snapshot() == before
    confirm = next(button.callback_data.split(":")[2:]
                   for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
                   for button in row if button.callback_data.startswith("admin:next_move:confirm:"))
    with pytest.raises(RuntimeError, match="delivery failed"):
        await admin_moves._admin_next_move(query, confirm, context, config, db)
    committed = db.snapshot()
    assert committed["long_war_penalty_receipts"] == {"4": ["A", "B"]}
    await admin_moves._admin_next_move(query, ["3"], context, config, db)
    assert db.snapshot() == committed
    assert query.answer.await_args.kwargs["show_alert"] is True


@pytest.mark.anyio
async def test_admin_non_player_option_authorization_and_help(tmp_path):
    db = _db(tmp_path, "A", "B")
    config, context = _admin_context(db)
    denied = _query(999)
    await handle_admin_actions(denied, "wars:start", context, config, db)
    assert db.snapshot()["wars"] == {}
    query = _query()
    await _admin_wars_start(query, [], context, db, I18nManager(config).get_translator("en"))
    first = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data
    await handle_admin_actions(query, first.removeprefix("admin:"), context, config, db)
    second_buttons = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    sentinel = next(button.callback_data for row in second_buttons for button in row
                    if NON_PLAYER_COUNTRY in button.text)
    await handle_admin_actions(query, sentinel.removeprefix("admin:"), context, config, db)
    await handle_admin_actions(query, "wars:start:confirm:plain", context, config, db)
    assert db.get_war("A", NON_PLAYER_COUNTRY)["id"] == "war 0"
    for language in ("en", "uk"):
        help_text = admin_help_text(I18nManager(config).get_translator(language), "wars")
        assert "war 0" in help_text and "Non-player country" in help_text
    ukrainian = I18nManager(config).get_translator("uk")
    await _admin_wars_end(query, ["list"], context, db, ukrainian)
    assert query.edit_message_text.await_args.args[0].startswith("Оберіть війну для завершення:")
    assert "war 0" in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard[0][0].text


@pytest.mark.anyio
async def test_typed_war_id_rechecks_admin_authorization(tmp_path):
    db = _db(tmp_path, "A", "B")
    war = db.start_war("A", "B")
    config, context = _admin_context(db)
    query = _query()
    await handle_admin_actions(query, "wars:end:list", context, config, db)
    config.admins.clear()
    message = SimpleNamespace(text=war["id"], entities=None, caption_entities=None,
                              from_user=SimpleNamespace(id=100), reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=message.from_user, message=message)
    await handle_text_message(update, context)
    assert db.get_war_by_key(war["key"])["ended_at"] is None
    assert "awaiting_input" not in context.user_data
