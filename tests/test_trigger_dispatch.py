"""Due Trigger execution at the entered move boundary."""
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.application.moves import StaleMoveError
from bot.database import Database


def _country(money=40, factories=0):
    return {"resources": {"money": money, "happiness": 0, "factories": factories,
                          "military_factories": 0, "shipyards": 0, "divisions": 0,
                          "ships": 0}, "extra_resources": {}, "disabled_resources": [],
            "modifiers": {}, "players": [], "deals": []}


def _setup(tmp_path, *, immediate=0):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country())
    db.create_country("B", _country())
    db.commit(lambda state: state["admins"].append(10))
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "War commitment", "max_uses": 1,
        "resource_changes": {"money": immediate},
    })
    return db, decision


def _trigger(db, decision, *, delay=1, conditions=None, effects=None, action=None):
    return TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Delayed commitment", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": delay, "conditions": conditions or [],
        "action": action or {"kind": "effects", "effects": effects or [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 5},
        ]},
    }).definition


def _move(db, number, *, caps=None):
    return MoveService(db).progress(caps=caps or {}, expected_move=number)


def _select(db):
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"


def _only(db):
    return next(iter(db.snapshot()["trigger_occurrences"].values()))


@pytest.mark.parametrize("delay", [1, 3])
def test_due_arithmetic_reload_and_once(tmp_path, delay):
    db, decision = _setup(tmp_path, immediate=20)
    _trigger(db, decision, delay=delay, effects=[
        {"type": "add_resource", "target": "acting", "resource": "money", "value": -30},
    ])
    _select(db)
    first = _move(db, 1)
    assert first.created_trigger_ids == [_only(db)["id"]]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == (30 if delay == 1 else 60)
    if delay == 3:
        assert _only(db)["status"] == "pending"
        db = Database(path=db.path, remote_mirror=None)
        for number in (2,):
            assert not _move(db, number).applied_triggers
            assert _only(db)["status"] == "pending"
        due = _move(db, 3)
    else:
        due = first
    assert len(due.applied_triggers) == 1
    assert due.applied_triggers[0]["result"]["effects"][0]["after"] == 30
    db = Database(path=db.path, remote_mirror=None)
    assert _only(db)["status"] == "applied"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 30
    with pytest.raises(StaleMoveError):
        _move(db, due.move_number)
    assert not _move(db, delay + 1).applied_triggers
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 30


@pytest.mark.parametrize("war_still_active", [True, False])
def test_fixed_opponent_war_is_rechecked_at_due_move(tmp_path, war_still_active):
    db, decision = _setup(tmp_path, immediate=20)
    _trigger(db, decision, delay=3,
             conditions=[{"war": {"country": "acting", "with": {"fixed": "B"}}}],
             effects=[{"type": "add_resource", "target": "acting",
                       "resource": "money", "value": -30}])
    db.start_war("A", "B")
    _select(db)
    _move(db, 1)
    _move(db, 2)
    if not war_still_active:
        db.end_war("A", "B")
    db = Database(path=db.path, remote_mirror=None)
    due = _move(db, 3)
    assert _only(db)["status"] == ("applied" if war_still_active else "skipped")
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == (
        30 if war_still_active else 60
    )
    if not war_still_active:
        assert due.skipped_triggers[0]["result"]["reason"] == "conditions_false"
        db.start_war("A", "B")
        assert not _move(db, 4).applied_triggers
        assert _only(db)["status"] == "skipped"


def test_due_effect_order_caps_and_legacy_timing(tmp_path):
    db, decision = _setup(tmp_path)
    db.commit(lambda state: state["countries"]["B"]["resources"].update(factories=1))
    first = _trigger(db, decision, delay=2, effects=[
        {"type": "set_resource", "target": "acting", "resource": "divisions", "value": 90}])
    second = _trigger(db, decision, delay=2, effects=[
        {"type": "add_resource", "target": "acting", "resource": "divisions", "value": 20}])
    assert first["id"] != second["id"]
    db.commit(lambda state: state["scheduled_campaign_effects"].append({
        "id": "legacy", "name": "legacy", "enabled": True, "scope": "country",
        "target_mode": "one", "target_countries": ["A"], "start_move": 2,
        "end_move": 2, "every_moves": 1, "conditions": [],
        "resource_changes": {"divisions": 5}, "global_changes": {},
    }))
    _select(db)
    assert not _move(db, 1, caps={"divisions": {"max": 100}}).applied_triggers

    def order_occurrences(state):
        records = state["trigger_occurrences"]
        for record in list(records.values()):
            new_id = "a" if record["trigger"]["id"] == first["id"] else "z"
            del records[record["id"]]
            record["id"] = new_id
            record["context"]["source_occurrence_id"] = new_id
            records[new_id] = record
        state["trigger_occurrences"] = {"z": records["z"], "a": records["a"]}

    db.commit(order_occurrences)
    result = _move(db, 2, caps={"divisions": {"max": 100}})
    assert len(result.applied_scheduled_effects) == 1
    assert [item["id"] for item in result.applied_triggers] == ["a", "z"]
    assert result.applied_triggers[0]["result"]["effects"][0]["before"] == 5
    assert result.applied_triggers[1]["result"]["effects"][0]["before"] == 90
    assert db.snapshot()["countries"]["A"]["resources"]["divisions"] == 100
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 140
    assert not _move(db, 3, caps={"divisions": {"max": 100}}).applied_scheduled_effects


def test_missing_target_fails_bundle_without_partial_effect(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision, delay=2, effects=[
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 10},
        {"type": "add_resource", "target": {"fixed": "B"}, "resource": "money", "value": 5},
    ])
    _select(db)
    _move(db, 1)
    db.commit(lambda state: state["countries"].pop("B"))
    result = _move(db, 2)
    assert result.failed_triggers[0]["result"]["reason"] == "invalid_effects"
    assert _only(db)["status"] == "failed"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 40


def test_missing_condition_target_is_terminal_failure(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision, delay=2,
             conditions=[{"war": {"country": "acting", "with": {"fixed": "B"}}}])
    _select(db)
    _move(db, 1)
    db.commit(lambda state: state["countries"].pop("B"))
    result = _move(db, 2)
    assert result.failed_triggers[0]["result"]["reason"] == "invalid_conditions"
    assert _only(db)["status"] == "failed"
    assert not _move(db, 3).failed_triggers


@pytest.mark.parametrize("case, condition, status, reason", [
    ("local_true", "money > 0", "applied", None),
    ("foreign_casefold", "b.MONEY > 0", "applied", None),
    ("global_alias", "global.move-number >= 3", "applied", None),
    ("local_false", "money < 0", "skipped", "conditions_false"),
    ("foreign_false", "B.money < 0", "skipped", "conditions_false"),
    ("deleted_foreign", "B.money > 0", "failed", "invalid_conditions"),
    ("missing_local_resource", "missing_resource > 0", "failed", "invalid_conditions"),
    ("missing_foreign_resource", "B.missing_resource > 0", "failed", "invalid_conditions"),
    ("missing_global", "global.missing_value > 0", "failed", "invalid_conditions"),
    ("ended_war", "at war with B", "skipped", "conditions_false"),
    ("deleted_war_opponent", "at war with B", "failed", "invalid_conditions"),
])
def test_due_legacy_condition_distinguishes_false_from_invalid(
    tmp_path, case, condition, status, reason,
):
    db, decision = _setup(tmp_path)
    if case in {"ended_war", "deleted_war_opponent"}:
        db.start_war("A", "B")
    _trigger(db, decision, delay=2, conditions=[condition])
    _select(db)
    _move(db, 1)
    if case in {"deleted_foreign", "deleted_war_opponent"}:
        db.commit(lambda state: state["countries"].pop("B"))
    elif case == "ended_war":
        db.end_war("A", "B")
    due = _move(db, 2)
    occurrence = _only(db)
    assert occurrence["status"] == status
    if status == "applied":
        assert len(due.applied_triggers) == 1
        assert db.snapshot()["countries"]["A"]["resources"]["money"] == 45
    else:
        assert occurrence["result"]["reason"] == reason
        assert db.snapshot()["countries"]["A"]["resources"]["money"] == 40
        assert len(due.skipped_triggers if status == "skipped" else due.failed_triggers) == 1
    reloaded = Database(path=db.path, remote_mirror=None)
    assert _only(reloaded)["status"] == status
    assert _only(reloaded)["result"] == occurrence["result"]


def test_skipped_legacy_condition_never_retries_when_it_becomes_true(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision, delay=2, conditions=["B.money > 100"])
    _select(db)
    _move(db, 1)
    assert _move(db, 2).skipped_triggers[0]["result"]["reason"] == "conditions_false"
    db.commit(lambda state: state["countries"]["B"]["resources"].update(money=101))
    db = Database(path=db.path, remote_mirror=None)
    assert not _move(db, 3).applied_triggers
    assert _only(db)["status"] == "skipped"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 40


def test_failed_legacy_condition_never_retries_after_target_is_recreated(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision, delay=2, conditions=["B.money > 0"])
    _select(db)
    _move(db, 1)
    db.commit(lambda state: state["countries"].pop("B"))
    assert _move(db, 2).failed_triggers[0]["result"]["reason"] == "invalid_conditions"
    db.create_country("B", _country())
    db = Database(path=db.path, remote_mirror=None)
    assert not _move(db, 3).applied_triggers
    assert _only(db)["status"] == "failed"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 40


@pytest.mark.parametrize("action_kind", ["effects", "resolution"])
def test_invalid_legacy_condition_cannot_apply_effect_or_create_request(tmp_path, action_kind):
    db, decision = _setup(tmp_path)
    if action_kind == "resolution":
        action = {"kind": "resolution", "title": "Later", "description": "Respond",
                  "stages": [{"id": "choice", "kind": "choice",
                              "scope": {"kind": "country", "country": "A"},
                              "options": [{"id": "yes", "label": "Yes", "result": "success",
                                           "effects": []}]}]}
    else:
        action = {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 10},
        ]}
    _trigger(db, decision, delay=2, conditions=["money < 0", "B.money > 0"], action=action)
    _select(db)
    _move(db, 1)
    db.commit(lambda state: state["countries"].pop("B"))
    due = _move(db, 2)
    assert due.failed_triggers[0]["result"]["reason"] == "invalid_conditions"
    assert due.applied_triggers == due.dispatched_triggers == due.created_resolution_ids == []
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 40
    assert db.snapshot()["resolutions"] == {}


@pytest.mark.parametrize("kind", ["choice", "country_approval", "admin_approval"])
def test_resolution_is_actionable_once_at_due_move(tmp_path, kind):
    db, decision = _setup(tmp_path)
    scope = ({"kind": "sysadmin"} if kind == "admin_approval" else
             {"kind": "country", "country": "A"})
    action = {"kind": "resolution", "title": "Later", "description": "Respond",
              "stages": [{"id": "response", "kind": kind, "scope": scope,
                          "options": [{"id": "yes", "label": "Yes", "result": "success",
                                       "effects": []}]}]}
    _trigger(db, decision, action=action)
    _select(db)
    due = _move(db, 1)
    assert len(due.created_resolution_ids) == 1
    resolution_id = due.created_resolution_ids[0]
    saved = db.snapshot()
    assert saved["resolutions"][resolution_id]["available_move"] == 2
    assert ResolutionService(db).view(resolution_id)["available"] is True
    assert saved["resolutions"][resolution_id]["source"]["definition"]["id"] == _only(db)["id"]
    assert _only(db)["resolution_id"] == resolution_id
    assert _only(db)["status"] == "dispatched"
    db = Database(path=db.path, remote_mirror=None)
    assert not _move(db, 2).created_resolution_ids
    assert len(db.snapshot()["resolutions"]) == 1


def test_save_failure_rolls_back_move_effect_and_marker(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision)
    _select(db)
    before = db.snapshot()
    real_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError):
        _move(db, 1)
    assert db.snapshot() == before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    db._store.save = real_save
    result = _move(db, 1)
    assert len(result.applied_triggers) == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 45


def test_resolution_save_failure_rolls_back_dispatch_and_retry(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision, action={
        "kind": "resolution", "title": "Decision", "description": "Respond",
        "stages": [{"id": "choice", "kind": "choice",
                    "scope": {"kind": "country", "country": "A"},
                    "options": [{"id": "yes", "label": "Yes", "result": "success",
                                 "effects": []}]}],
    })
    _select(db)
    before = db.snapshot()
    real_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError):
        _move(db, 1)
    assert db.snapshot() == before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    db._store.save = real_save
    assert len(_move(db, 1).created_resolution_ids) == 1
    assert len(db.snapshot()["resolutions"]) == 1


def test_missing_resolution_responder_fails_without_request(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision, delay=2, action={
        "kind": "resolution", "title": "Decision", "description": "Respond",
        "stages": [{"id": "choice", "kind": "choice",
                    "scope": {"kind": "country", "country": "B"},
                    "options": [{"id": "yes", "label": "Yes", "result": "success",
                                 "effects": []}]}],
    })
    _select(db)
    _move(db, 1)
    db.commit(lambda state: state["countries"].pop("B"))
    result = _move(db, 2)
    assert result.failed_triggers[0]["result"]["reason"] == "invalid_resolution"
    assert _only(db)["status"] == "failed"
    assert db.snapshot()["resolutions"] == {}


def test_malformed_occurrence_evidence_does_not_block_valid_due(tmp_path):
    db, decision = _setup(tmp_path)
    _trigger(db, decision)
    _select(db)
    db.commit(lambda state: state["trigger_occurrences"].update({
        "bad": {"id": "bad", "status": "pending"},
        "other": "corrupt evidence",
    }))
    result = _move(db, 1)
    assert len(result.applied_triggers) == 1
    assert db.snapshot()["trigger_occurrences"]["bad"] == {"id": "bad", "status": "pending"}
    assert db.snapshot()["trigger_occurrences"]["other"] == "corrupt evidence"
