from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import DecisionWarService, MoveService
from bot.application.moves import StaleMoveError
from bot.database import Database
from bot.config import BotConfig
from bot.domain.decision_history import count, counts_for_country, used, used_in_move, uses
from bot.telegram import admin_moves


def _country():
    return {
        "resources": {"money": 0, "happiness": 0, "factories": 0,
                      "military_factories": 0, "shipyards": 0,
                      "divisions": 0, "ships": 0},
        "extra_resources": {}, "disabled_resources": [], "modifiers": {},
        "players": [], "deals": [],
    }


def _db(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country())
    return db


def test_legacy_counts_have_no_invented_move_and_reload(tmp_path):
    db = _db(tmp_path)
    db.commit(lambda state: state.update(
        control_decision_history={"A": [2, 2, 3]},
        control_decisions={"A": [{"number": 2, "name": "Legacy", "max_uses": 2}]},
    ))
    loaded = Database(path=db.path, remote_mirror=None)
    state = loaded.snapshot()
    assert state["control_decision_history"] == {
        "legacy_counts": {"A": {2: 2, 3: 1}}, "uses": [],
    }
    assert count(state, "A", 2) == 2
    assert used(state, "A", 3)
    assert not used_in_move(state, "A", 2, 1)
    assert uses(state, country="A") == []

    old = loaded.list_control_decisions("A")[0]
    assert DecisionWarService(loaded).select_decision(country="A", number=2).status == "already_used"
    assert loaded.delete_control_decision("A", 2)
    new = loaded.upsert_control_decision("A", {"number": 2, "name": "New"})
    assert new["id"] != old["id"]
    assert DecisionWarService(loaded).select_decision(country="A", number=2).status == "saved"
    assert count(loaded.snapshot(), "A", 2, definition_id=new["id"]) == 0


def test_pending_failed_and_successful_decisions(tmp_path):
    db = _db(tmp_path)
    db.create_country("B", _country())
    manual = db.upsert_control_decision("A", {"number": 1, "name": "Manual", "max_uses": 0})
    failing = db.upsert_control_decision("A", {
        "number": 2, "name": "Foreign", "conditions": ["B.money > 0"],
    })
    service = DecisionWarService(db)
    assert service.select_decision(country="A", number=1).status == "saved"
    assert service.select_decision(country="A", number=2).status == "saved"
    assert not used(db.snapshot(), "A", 1)
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.failed_decisions["A"]["number"] == 2
    assert counts_for_country(db.snapshot(), "A") == {}
    assert service.select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=2)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert count(state, "A", 1, definition_id=manual["id"]) == 1
    assert count(state, "A", 2, definition_id=failing["id"]) == 0
    assert used_in_move(state, "A", 1, 2)
    assert not used_in_move(state, "A", 1, 1)
    assert len(uses(state, country="A", move=2)) == 1
    assert uses(state, country="A")[0]["name"] == "Manual"


def test_local_condition_can_fail_after_selection_without_consumption(tmp_path):
    db = _db(tmp_path)
    db.upsert_control_decision("A", {
        "number": 1, "name": "Conditional", "conditions": ["money == 0"],
    })
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=1))

    MoveService(db).progress(caps={}, expected_move=1)

    assert count(db.snapshot(), "A", 1) == 0
    assert db.snapshot()["control_decision_choices"] == {}


def test_definition_edits_and_number_reuse_do_not_rebind_history(tmp_path):
    db = _db(tmp_path)
    old = db.upsert_control_decision("A", {"number": 1, "name": "Original"})
    DecisionWarService(db).select_decision(country="A", number=1)
    MoveService(db).progress(caps={}, expected_move=1)
    edited = db.upsert_control_decision("A", {"number": 1, "name": "Edited", "max_uses": 2})
    assert edited["id"] == old["id"] and edited["revision"] == 2
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=2)
    assert db.delete_control_decision("A", 1)
    replacement = db.upsert_control_decision("A", {"number": 1, "name": "Replacement"})
    assert replacement["id"] != old["id"]
    assert db.next_control_decision_number("A") == 2
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=3)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert count(state, "A", 1) == 3
    assert count(state, "A", 1, definition_id=old["id"]) == 2
    assert count(state, "A", 1, definition_id=replacement["id"]) == 1
    assert [(use["name"], use["revision"]) for use in uses(state, country="A")] == [
        ("Original", 1), ("Edited", 2), ("Replacement", 1),
    ]
    assert len({use["id"] for use in uses(state, country="A")}) == 3
    db.delete_country("A")
    assert count(Database(path=db.path, remote_mirror=None).snapshot(), "A", 1) == 3


def test_finite_and_unlimited_limits_use_committed_history(tmp_path):
    db = _db(tmp_path)
    one_time = db.upsert_control_decision("A", {"number": 1, "name": "Once"})
    unlimited = db.upsert_control_decision("A", {"number": 2, "name": "Repeat", "max_uses": 0})
    service = DecisionWarService(db)
    assert service.select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    assert service.select_decision(country="A", number=1).status == "already_used"
    for move in (2, 3):
        assert service.select_decision(country="A", number=2).status == "saved"
        MoveService(db).progress(caps={}, expected_move=move)
    state = db.snapshot()
    assert count(state, "A", 1, definition_id=one_time["id"]) == 1
    assert count(state, "A", 2, definition_id=unlimited["id"]) == 2
    assert used_in_move(state, "A", 2, 2) and used_in_move(state, "A", 2, 3)


def test_duplicate_move_and_save_failure_do_not_consume_twice(tmp_path):
    db = _db(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "Manual"})
    DecisionWarService(db).select_decision(country="A", number=1)
    real_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["global_variables"]["move_number"] == 1
    assert count(db.snapshot(), "A", 1) == 0
    assert count(Database(path=db.path, remote_mirror=None).snapshot(), "A", 1) == 0
    db._store.save = real_save
    MoveService(db).progress(caps={}, expected_move=1)
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert count(db.snapshot(), "A", 1) == 1


def test_move_uses_writes_that_arrive_before_its_commit(tmp_path):
    db = _db(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "Manual"})
    original_commit = db.commit

    def commit_after_other_writers(mutator, **kwargs):
        db.commit = original_commit

        def write(state):
            state["countries"]["A"]["resources"]["money"] += 7
            state["control_decision_choices"]["A"] = {"number": 1, "move": 1}

        original_commit(write)
        return original_commit(mutator, **kwargs)

    db.commit = commit_after_other_writers
    MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == 7
    assert count(state, "A", 1) == 1


def test_move_uses_cap_edit_committed_before_its_transaction(tmp_path):
    db = _db(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(factories=1))
    db.set_resource_cap("money", {"max": 100})
    caps_read_before_commit = db.get_resource_caps()
    original_commit = db.commit

    def commit_after_cap_edit(mutator, **kwargs):
        db.commit = original_commit
        db.set_resource_cap("money", {"max": 20})
        return original_commit(mutator, **kwargs)

    db.commit = commit_after_cap_edit
    MoveService(db).progress(caps=caps_read_before_commit, expected_move=1)
    state = db.snapshot()
    assert state["resource_caps"]["money"]["max"] == 20
    assert state["countries"]["A"]["resources"]["money"] == 20


def test_static_cap_fallback_after_last_persisted_cap_is_removed(tmp_path):
    db = _db(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(factories=1))
    db.set_resource_cap("money", {"max": 10})
    original_commit = db.commit

    def commit_after_cap_removal(mutator, **kwargs):
        db.commit = original_commit
        db.delete_resource_cap("money")
        return original_commit(mutator, **kwargs)

    db.commit = commit_after_cap_removal
    MoveService(db).progress(caps={"money": {"max": 35}}, expected_move=1)
    state = db.snapshot()
    assert state["resource_caps"] == {}
    assert state["countries"]["A"]["resources"]["money"] == 35


def test_concurrent_expected_move_requests_have_one_winner(tmp_path):
    db = _db(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "Manual"})
    DecisionWarService(db).select_decision(country="A", number=1)

    def progress():
        try:
            return MoveService(db).progress(caps={}, expected_move=1).move_number
        except StaleMoveError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: progress(), range(2)))
    assert sorted(results, key=str) == [1, "stale"]
    assert db.snapshot()["global_variables"]["move_number"] == 2
    assert count(db.snapshot(), "A", 1) == 1


@pytest.mark.anyio("asyncio")
async def test_old_admin_move_button_reports_stale_without_broadcast(tmp_path, monkeypatch):
    db = _db(tmp_path)
    MoveService(db).progress(caps={}, expected_move=1)
    monkeypatch.setattr(admin_moves, "_get_translator", lambda *_: lambda *_, **kw: kw["default"])
    query = SimpleNamespace(from_user=SimpleNamespace(id=1), answer=AsyncMock())
    context = SimpleNamespace(application=SimpleNamespace(bot_data={}), bot=AsyncMock())
    config = BotConfig(bot_token="token")

    await admin_moves._admin_next_move(query, ["1"], context, config, db)

    assert db.snapshot()["global_variables"]["move_number"] == 2
    query.answer.assert_awaited_once_with(
        "This move has already advanced. Open Admin Panel again.", show_alert=True,
    )
    context.bot.send_message.assert_not_awaited()


@pytest.mark.anyio("asyncio")
async def test_admin_move_static_fallback_ignores_stale_cap_cache(tmp_path, monkeypatch):
    db = _db(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(factories=1))
    config = BotConfig(bot_token="token", resource_caps={"money": {"max": 30}})
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"resource_caps": {"money": {"max": 5}}}),
        bot=AsyncMock(),
    )
    monkeypatch.setattr(admin_moves, "_broadcast_to_all_players", AsyncMock())
    monkeypatch.setattr(admin_moves.trade_workflow, "broadcast_standard_trades", AsyncMock())

    await admin_moves.perform_next_move(context, config, db, expected_move=1)

    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 30
