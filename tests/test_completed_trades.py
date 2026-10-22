"""Completed-trade facts are independent of Telegram delivery."""
import json
from copy import deepcopy

import pytest

from bot.application import TradeService
from bot.database import Database
from bot.domain.completed_trades import count_completed, valid_completion
from bot.domain.event_facts import source_refs
from bot.domain.structured_conditions import ConditionError, EvaluationContext, evaluate_tree, normalize_conditions
from bot.models import Trade
from bot.utils import trade_to_record


def _db(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    for name in ("A", "B", "C"):
        db.create_country(name, {"name": name, "flag": "🏳️", "resources": {"money": 100},
                                 "extra_resources": {}, "disabled_resources": [],
                                 "modifiers": {}, "players": []})
    return db


def _execute(db, trade_id, kind="silent", *, target="B", white_peace=False):
    trade = Trade(str(trade_id), "A", target, {} if white_peace else {"money": 2}, {},
                  {"A": {1: True}, target: {2: True}}, 1.0, 100.0,
                  trade_type=kind)
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    return TradeService(db, clock=lambda: 12.5).execute(trade, caps={})


@pytest.mark.parametrize("kind,white_peace", [("silent", False), ("standard", False), ("peace", False), ("peace", True)])
def test_completion_is_committed_once_with_actual_offers_and_move(tmp_path, kind, white_peace):
    db = _db(tmp_path)
    db.commit(lambda state: state["global_variables"].update(move_number=4))
    result = _execute(db, 1, kind, white_peace=white_peace)
    assert result.status == "success"
    state = db.snapshot()
    assert state["completed_trades"]["1"] == {
        "trade_id": "1", "from_country": "A", "to_country": "B", "trade_type": kind,
        "offer_from": {} if white_peace else {"money": 2}, "offer_to": {}, "completed_move": 4,
        "completed_at": 12.5, "provenance": "committed", "sequence": 1,
    }
    assert count_completed(state, "A") == count_completed(state, "B") == 1
    assert count_completed(state, "A", trade_type=kind, counterparty="B") == 1
    assert count_completed(state, "C") == 0
    if white_peace:
        assert count_completed(state, "A", trade_type="silent") == 0
        assert count_completed(state, "A", trade_type="peace", counterparty="C") == 0
        reloaded = Database(path=db.path, remote_mirror=None).snapshot()
        assert valid_completion(reloaded["completed_trades"]["1"])
        assert count_completed(reloaded, "B", trade_type="peace", counterparty="A") == 1
        assert evaluate_tree({"completed_trade_count": {"country": "acting", "type": "peace",
            "counterparty": {"fixed": "B"}, "op": "==", "value": 1}},
            reloaded, EvaluationContext("A", 4))
    assert TradeService(db).execute(result.trade, caps={}).status == "missing"
    assert len(Database(path=db.path, remote_mirror=None).snapshot()["completed_trades"]) == 1
    assert len(state["settings"]["pending_trade_broadcasts"]) == (kind == "standard")
    assert [ref["id"] for ref in source_refs(state, kind="trade_completed")] == ["completed_trade:1"]
    assert not any(fact["kind"] == "trade_completed" for fact in state["event_facts"].values())
    assert {fact["cause_id"] for fact in state["event_facts"].values()} == (set() if white_peace else {"1"})


@pytest.mark.parametrize("white_peace", [False, True])
def test_existing_committed_ledger_gets_stable_ordering_on_reload(tmp_path, white_peace):
    db = _db(tmp_path)
    assert _execute(db, 1, "peace" if white_peace else "silent", white_peace=white_peace).status == "success"
    old = db.snapshot()
    old["completed_trades"]["1"].pop("sequence")
    old["sequence"].pop("trade_completion_id")
    db.replace_data(old)
    first = db.snapshot()
    assert first["completed_trades"]["1"]["sequence"] == 1
    assert first["sequence"]["trade_completion_id"] == 1
    assert Database(path=db.path, remote_mirror=None).snapshot() == first
    assert _execute(db, 2).status == "success"
    assert db.snapshot()["completed_trades"]["2"]["sequence"] == 2


def test_failed_transfer_does_not_emit_resource_or_completion_fact(tmp_path):
    db = _db(tmp_path)
    trade = Trade("too-much", "A", "B", {"money": 1000}, {},
                  {"A": {1: True}, "B": {2: True}}, 1.0, 100.0)
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    assert TradeService(db).execute(trade, caps={}).status != "success"
    state = db.snapshot()
    assert state["event_facts"] == {}
    assert list(source_refs(state, kind="trade_completed")) == []


@pytest.mark.parametrize("white_peace", [False, True])
def test_trade_count_boundary_filters_and_validation(tmp_path, white_peace):
    db = _db(tmp_path)
    tree = {"completed_trade_count": {"country": "acting", "op": ">=", "value": 5}}
    context = EvaluationContext("A", 1)
    assert normalize_conditions(tree) == [tree]
    for number in range(1, 5):
        assert _execute(db, number, "silent").status == "success"
    assert evaluate_tree(tree, db.snapshot(), context) is False
    assert _execute(db, 5, "peace", white_peace=white_peace).status == "success"
    state = db.snapshot()
    assert evaluate_tree(tree, state, context) is True
    filtered = {"completed_trade_count": {"country": "acting", "type": "silent",
                                          "counterparty": {"fixed": "B"}, "op": "==", "value": 4}}
    assert evaluate_tree(filtered, state, context)
    assert evaluate_tree({"completed_trade_count": {"country": {"fixed": "B"},
                         "op": ">=", "value": 5}}, state, context, selection=True) is None
    for invalid in ({**tree["completed_trade_count"], "type": "political"},
                    {**tree["completed_trade_count"], "value": True},
                    {**tree["completed_trade_count"], "extra": 1}):
        with pytest.raises(ConditionError):
            normalize_conditions({"completed_trade_count": invalid})
    with pytest.raises(ConditionError):
        normalize_conditions(tree, global_only=True)


def test_save_failure_rolls_back_transfer_and_ledger(tmp_path, monkeypatch):
    db = _db(tmp_path)
    trade = Trade("x", "A", "B", {"money": 2}, {},
                  {"A": {1: True}, "B": {2: True}}, 1, 100)
    db.upsert_trade("x", trade_to_record(trade))
    before = db.snapshot()
    def fail(_):
        raise OSError("save failed")
    monkeypatch.setattr(db._store, "save", fail)
    with pytest.raises(OSError, match="save failed"):
        TradeService(db, clock=lambda: 12).execute(trade, caps={})
    assert db.snapshot() == before


def test_unsupported_trade_type_cannot_transfer_or_enter_ledger(tmp_path):
    db = _db(tmp_path)
    forged = Trade("political", "A", "B", {"money": 2}, {},
                   {"A": {1: True}, "B": {2: True}}, 1, 100,
                   trade_type="political")
    db.upsert_trade(forged.trade_id, trade_to_record(forged))
    assert TradeService(db).execute(forged, caps={}).status == "invalid_trade"
    state = db.snapshot()
    assert state["completed_trades"] == {}
    assert state["countries"]["A"]["resources"]["money"] == 100
    assert state["countries"]["B"]["resources"]["money"] == 100


def test_legacy_cutover_deduplicates_only_proven_inactive_standard_trades(tmp_path):
    good = trade_to_record(Trade("1", "A", "B", {"money": 2}, {},
                                 {"A": {1: True}, "B": {2: True}}, 1, 2,
                                 trade_type="standard"))
    good["broadcasted_at"] = 3.0
    active = {**good, "trade_id": "2"}
    unsigned = deepcopy(good)
    unsigned["trade_id"] = "3"
    unsigned["signatures"]["B"]["2"] = False
    silent = {**good, "trade_id": "4", "trade_type": "silent"}
    unproven = {**good, "trade_id": "5", "broadcasted_at": None}
    payload = {"trades": {"2": active}, "trade_history": [good, good, unsigned, silent, unproven],
               "settings": {"pending_trade_broadcasts": [good, active]}}
    path = tmp_path / "db.json"
    path.write_text(json.dumps(payload))
    db = Database(path=path, remote_mirror=None)
    state = db.snapshot()
    assert set(state["completed_trades"]) == {"1"}
    assert state["completed_trades"]["1"]["completed_at"] is None
    assert state["completed_trades"]["1"]["completed_move"] is None
    assert state["completed_trade_coverage"]["status"] == "incomplete_before_cutover"
    assert state["completed_trade_coverage"]["cutover_at"] is not None
    assert Database(path=path, remote_mirror=None).snapshot()["completed_trade_coverage"] == state["completed_trade_coverage"]
    for name in ("A", "B"):
        db.create_country(name, {"name": name, "flag": "🏳️", "resources": {"money": 10},
                                 "extra_resources": {}, "disabled_resources": [],
                                 "modifiers": {}, "players": []})
    for user_id, name in ((1, "A"), (2, "B")):
        db.register_player(user_id, name=str(user_id))
        db.assign_player(user_id, name)
    created = TradeService(db, clock=lambda: 10).create(
        from_country="A", to_country="B", offer_from={"money": 1}, offer_to={},
        trade_type="standard", timeout_seconds=30)
    assert created.trade_id != "1"


def test_new_database_coverage_starts_complete(tmp_path):
    db = _db(tmp_path)
    assert db.snapshot()["completed_trade_coverage"] == {
        "status": "complete_from_start", "cutover_at": None,
    }


def test_replace_legacy_snapshot_sets_incomplete_coverage_and_rejects_bad_ledger(tmp_path):
    db = _db(tmp_path)
    old = db.snapshot()
    old.pop("completed_trades")
    old.pop("completed_trade_coverage")
    replaced = db.replace_data(old)
    assert replaced["completed_trade_coverage"]["status"] == "incomplete_before_cutover"
    before = db.snapshot()
    malformed = deepcopy(before)
    malformed["completed_trades"]["fake"] = {"trade_id": "fake"}
    with pytest.raises(ValueError, match="ledger"):
        db.replace_data(malformed)
    assert db.snapshot() == before
    missing_coverage = deepcopy(before)
    missing_coverage.pop("completed_trade_coverage")
    missing_coverage["completed_trades"] = {"fake": {"trade_id": "fake"}}
    with pytest.raises(ValueError, match="coverage metadata"):
        db.replace_data(missing_coverage)
    assert db.snapshot() == before


@pytest.mark.parametrize("patch_record", [
    {"trade_type": "standard"}, {"trade_type": "silent"},
    {"provenance": "legacy_pending_broadcast", "completed_move": None, "completed_at": None},
    {"provenance": "legacy_standard_archive", "completed_move": None, "completed_at": None},
    {"provenance": "unknown"}, {"completed_move": None}, {"completed_move": True},
    {"completed_at": None}, {"completed_at": float("nan")}, {"sequence": 0},
    {"offer_from": None}, {"offer_to": []}, {"offer_from": {"money": True}},
    {"from_country": "B"},
])
def test_invalid_empty_completions_remain_invalid_on_import(tmp_path, patch_record):
    db = _db(tmp_path)
    assert _execute(db, "peace", "peace", white_peace=True).status == "success"
    state = db.snapshot()
    entry = state["completed_trades"]["peace"]
    assert valid_completion(entry)
    malformed = {**entry, **patch_record}
    assert not valid_completion(malformed)
    assert count_completed({"completed_trades": {"peace": malformed}}, "A") == 0
    replacement = deepcopy(state)
    replacement["completed_trades"]["peace"] = malformed
    before_bytes = db.path.read_bytes()
    with pytest.raises(ValueError, match="ledger"):
        db.replace_data(replacement)
    assert db.snapshot() == state and db.path.read_bytes() == before_bytes


def test_empty_legacy_broadcasts_and_archives_never_migrate_as_committed_peace(tmp_path):
    from bot.domain.completed_trades import migrate_legacy

    records = []
    for kind in ("standard", "silent", "peace"):
        record = trade_to_record(Trade(kind, "A", "B", {}, {},
            {"A": {1: True}, "B": {2: True}}, 1, 2, trade_type=kind))
        record["broadcasted_at"] = 3.0
        records.append(record)
    payload = {"trade_history": records, "settings": {"pending_trade_broadcasts": records}}
    assert migrate_legacy(payload) == {}
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(payload))
    db = Database(path=path, remote_mirror=None)
    assert db.snapshot()["completed_trades"] == {}
    assert list(source_refs(db.snapshot(), kind="trade_completed")) == []
    assert Database(path=path, remote_mirror=None).snapshot()["completed_trades"] == {}


@pytest.mark.parametrize("white_peace", [False, True])
def test_zero_transfer_skips_exchange_and_caps_but_paid_peace_keeps_them(tmp_path, monkeypatch, white_peace):
    from unittest.mock import Mock
    import bot.application.trades as application_trades

    db = _db(tmp_path)
    caps = {"money": {"max": 50}, "divisions": {"max": 10, "per_resource": {"steel": 1}}}
    db.set_resource_cap("money", caps["money"])
    # Deliberately over-cap existing balances, including regular/exempt military and extras.
    db.commit(lambda state: [state["countries"][name].update(
        resources={**state["countries"][name]["resources"], "money": 100,
                   "divisions": 80, "steel": 3}, cap_exempt={"divisions": 17, "ships": 9},
        extra_resources={"uranium": 91}, resource_caps={"uranium": {"max": 10}}) for name in ("A", "B")])
    before = db.snapshot()
    transfer = Mock(wraps=application_trades.apply_trade)
    enforcement = Mock(wraps=application_trades.enforce_caps)
    monkeypatch.setattr(application_trades, "apply_trade", transfer)
    monkeypatch.setattr(application_trades, "enforce_caps", enforcement)
    trade = Trade("cap-safe", "A", "B", {} if white_peace else {"money": 2}, {},
                  {"A": {1: True}, "B": {2: True}}, 1, 100, trade_type="peace")
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    result = TradeService(db, clock=lambda: 12).execute(trade, caps=caps)
    assert result.status == "success" and result.war_ended is None
    state = db.snapshot()
    assert len(state["completed_trades"]) == 1
    if white_peace:
        transfer.assert_not_called()
        enforcement.assert_not_called()
        assert result.before == result.after == {"A": {}, "B": {}}
        assert state["countries"] == before["countries"]
        assert state["event_facts"] == before["event_facts"]
    else:
        transfer.assert_called_once()
        assert enforcement.call_count == 2
        for country in ("A", "B"):
            assert state["countries"][country]["resources"]["money"] == 50
            assert state["countries"][country]["resources"]["divisions"] == 3
            assert state["countries"][country]["extra_resources"]["uranium"] == 10
            assert state["countries"][country]["cap_exempt"] == before["countries"][country]["cap_exempt"]
        assert len(state["event_facts"]) == 2
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
