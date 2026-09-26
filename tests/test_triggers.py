from copy import deepcopy
import json
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.application.moves import StaleMoveError
from bot.database import Database
from bot.domain.triggers import (
    TriggerError, normalize_definition, normalize_occurrence, schedule_decision_use,
)


def _country():
    return {"resources": {"money": 0, "happiness": 0, "factories": 0,
                          "military_factories": 0, "shipyards": 0,
                          "divisions": 0, "ships": 0},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {},
            "players": [], "deals": []}


def _setup(tmp_path, *, repeat=True):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", _country())
    db.commit(lambda state: state["admins"].append(10))
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "Source", "max_uses": 0 if repeat else 1,
        "resource_changes": {"money": 2},
    })
    return db, decision


def _candidate(decision, **changes):
    return {"name": "Follow up", "enabled": True,
            "source": {"kind": "decision_used", "country": "A",
                       "decision_id": decision["id"]},
            "delay_moves": 3,
            "conditions": [{"compare": {"left": {"move": "since_source"},
                                        "op": ">=", "right": {"number": 3}}}],
            "action": {"kind": "effects", "effects": [
                {"type": "add_resource", "target": "acting", "resource": "money", "value": 5}]},
            **changes}


def _consume(db, move):
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    return MoveService(db).progress(caps={}, expected_move=move)


def test_definition_round_trip_and_invalid_inputs(tmp_path):
    db, decision = _setup(tmp_path)
    service = TriggerService(db)
    assert service.save(actor_user_id=99, candidate=_candidate(decision)).status == "unauthorized"
    created = service.save(actor_user_id=10, candidate=_candidate(decision))
    assert created.status == "created" and created.definition["revision"] == 1
    assert created.definition["conditions"] == _candidate(decision)["conditions"]
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot()["trigger_definitions"][created.definition["id"]] == created.definition
    assert TriggerService(reloaded).save(actor_user_id=10, candidate={**created.definition, "name": "New"},
                                         expected_revision=0).status == "stale_revision"
    for change in (
        {"source": {"kind": "war_started", "country": "A", "decision_id": decision["id"]}},
        {"source": {"kind": "decision_used", "country": "A", "decision_id": "missing"}},
        {"delay_moves": 0}, {"delay_moves": True},
        {"conditions": [{"unknown": {}}]},
        {"action": {"kind": "effects", "effects": [{"type": "explode"}]}},
        {"action": {"kind": "timer", "effects": []}},
        {"action": {"kind": "resolution", "title": "Later", "description": "Choose",
                    "stages": []}},
    ):
        with pytest.raises((TriggerError, ValueError)):
            service.save(actor_user_id=10, candidate=_candidate(decision, **change))
    with pytest.raises(PermissionError):
        service.list_definitions(actor_user_id=99)
    assert len(service.list_definitions(actor_user_id=10)) == 1


def test_consumption_snapshots_multiple_triggers_and_reloads(tmp_path):
    db, decision = _setup(tmp_path)
    service = TriggerService(db)
    first = service.save(actor_user_id=10, candidate=_candidate(decision)).definition
    second = service.save(actor_user_id=10, candidate=_candidate(decision, name="Other", delay_moves=1)).definition
    result = _consume(db, 1)
    assert len(result.created_trigger_ids) == 2
    state = Database(path=db.path, remote_mirror=None).snapshot()
    records = list(state["trigger_occurrences"].values())
    assert {item["due_move"] for item in records} == {2, 4}
    assert {item["trigger"]["id"] for item in records} == {first["id"], second["id"]}
    use_id = state["control_decision_history"]["uses"][0]["id"]
    assert all(item["source"]["use_id"] == use_id and item["source"]["use_move"] == 1
               and item["status"] == "pending" and item["result"] is None for item in records)
    assert state["countries"]["A"]["resources"]["money"] == 2
    replay = deepcopy(state)
    assert schedule_decision_use(replay, state["control_decision_history"]["uses"][0]) == []
    assert replay == state
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert len(db.snapshot()["trigger_occurrences"]) == 2

    changed = service.save(actor_user_id=10, candidate={**first, "enabled": False, "delay_moves": 8,
                                                        "action": {"kind": "effects", "effects": [
                                                            {"type": "add_global", "name": "tension", "value": 1}]}},
                           expected_revision=1)
    assert changed.definition["revision"] == 2
    assert service.delete(actor_user_id=10, trigger_id=first["id"], expected_revision=2).status == "referenced"
    assert service.delete(actor_user_id=99, trigger_id=first["id"], expected_revision=2).status == "unauthorized"
    assert service.save(actor_user_id=10, candidate=_candidate(decision, id=first["id"]),
                        expected_revision=0).status == "stale_revision"
    assert Database(path=db.path, remote_mirror=None).snapshot()["trigger_occurrences"] == state["trigger_occurrences"]
    _consume(db, 2)
    latest = db.snapshot()["trigger_occurrences"]
    assert len(latest) == 3
    assert len({item["source"]["use_id"] for item in latest.values()}) == 2
    assert sum(item["trigger"]["id"] == second["id"] for item in latest.values()) == 2


def test_failed_save_rolls_back_use_immediate_effects_and_occurrence(tmp_path):
    db, decision = _setup(tmp_path)
    TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision))
    DecisionWarService(db).select_decision(country="A", number=1)
    before = db.snapshot()
    real_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    db._store.save = real_save
    _consume(db, 1)
    assert len(db.snapshot()["trigger_occurrences"]) == 1


def test_old_history_never_schedules_and_empty_collections_are_idempotent(tmp_path):
    db, decision = _setup(tmp_path)
    _consume(db, 1)
    assert db.snapshot()["trigger_occurrences"] == {}
    old = db.snapshot()
    del old["trigger_definitions"]
    del old["trigger_occurrences"]
    db.path.write_text(json.dumps(old), encoding="utf-8")
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["trigger_definitions"] == {}
    assert db.snapshot()["trigger_occurrences"] == {}
    TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision))
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.snapshot()["trigger_occurrences"] == {}
    MoveService(loaded).progress(caps={}, expected_move=2)
    assert loaded.snapshot()["trigger_occurrences"] == {}
    assert Database(path=db.path, remote_mirror=None).snapshot() == loaded.snapshot()


def test_source_deletion_and_terminal_occurrence_round_trip(tmp_path):
    db, decision = _setup(tmp_path)
    definition = TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision)).definition
    _consume(db, 1)
    original = next(iter(db.snapshot()["trigger_occurrences"].values()))
    db.upsert_control_decision("A", {"number": 1, "name": "Edited source"})
    assert next(iter(db.snapshot()["trigger_occurrences"].values())) == original
    assert db.delete_control_decision("A", 1)
    terminal = deepcopy(original)
    terminal.update(status="skipped", result={"reason": "conditions"})
    assert normalize_occurrence(terminal) == terminal
    db.commit(lambda state: state["trigger_occurrences"].update({terminal["id"]: terminal}))
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.snapshot()["trigger_occurrences"][terminal["id"]] == terminal
    assert TriggerService(restored).delete(actor_user_id=10, trigger_id=definition["id"],
                                           expected_revision=1).status == "referenced"
    restored.commit(lambda state: state["trigger_definitions"].pop(definition["id"]))
    assert TriggerService(restored).save(
        actor_user_id=10, candidate=_candidate(decision, id=definition["id"]),
    ).status == "id_reserved"


def test_resolution_action_uses_phase_three_schema(tmp_path):
    db, decision = _setup(tmp_path)
    stage = {"id": "choice", "kind": "choice", "scope": {"kind": "country", "country": "A"},
             "options": [{"id": "yes", "label": "Yes", "result": "success", "effects": []}]}
    action = {"kind": "resolution", "title": "Later", "description": "Choose",
              "stages": [stage]}
    accepted = TriggerService(db).save(actor_user_id=10,
                                       candidate=_candidate(decision, action=action)).definition
    assert accepted["action"]["stages"][0]["id"] == "choice"
    assert accepted["action"]["title"] == {"en": "Later", "uk": "Later"}
    _consume(db, 1)
    assert db.snapshot()["resolutions"] == {}
    assert next(iter(db.snapshot()["trigger_occurrences"].values()))["action"] == accepted["action"]


def test_normalizer_rejects_unknown_source_and_invalid_occurrence():
    raw = {"id": "x", "revision": 1, "name": "X", "enabled": True,
           "source": {"kind": "timer", "country": "A", "decision_id": "d"},
           "delay_moves": 1, "conditions": [],
           "action": {"kind": "effects", "effects": [
               {"type": "add_global", "name": "tension", "value": 1}]}}
    with pytest.raises(TriggerError):
        normalize_definition(raw)
    with pytest.raises(TriggerError):
        normalize_occurrence({"id": "x"})
