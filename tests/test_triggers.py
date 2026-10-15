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
               for item in records)
    assert {item["due_move"]: item["status"] for item in records} == {2: "skipped", 4: "pending"}
    assert len([fact for fact in state["event_facts"].values()
                if fact["source"]["kind"] == "trigger_occurrence"]) == 0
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


def test_malformed_records_do_not_block_valid_occurrences_or_other_decisions(tmp_path):
    db, decision = _setup(tmp_path)
    db.create_country("B", _country())
    other = db.upsert_control_decision("B", {
        "number": 1, "name": "Other source", "resource_changes": {"money": 7},
    })
    service = TriggerService(db)
    valid = service.save(actor_user_id=10, candidate=_candidate(decision)).definition
    unrelated = service.save(actor_user_id=10, candidate=_candidate(
        other, source={"kind": "decision_used", "country": "B", "decision_id": other["id"]},
    )).definition
    malformed_definition = {**_candidate(decision), "id": "broken", "revision": 1,
                            "action": {"kind": "effects", "effects": [{"type": "unknown"}]}}
    malformed_occurrence = {
        "trigger": {"id": valid["id"], "revision": valid["revision"]},
        "source": {"use_id": "untrusted"},
    }

    def inject(state):
        state["trigger_definitions"]["broken"] = malformed_definition
        state["trigger_definitions"]["not-an-object"] = "broken source"
        state["trigger_occurrences"]["broken"] = malformed_occurrence
        state["trigger_occurrences"]["not-an-object"] = "broken occurrence"

    db.commit(inject)
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    assert DecisionWarService(db).select_decision(country="B", number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert len(result.created_trigger_ids) == 2
    assert {state["trigger_occurrences"][key]["trigger"]["id"]
            for key in result.created_trigger_ids} == {valid["id"], unrelated["id"]}
    assert state["countries"]["A"]["resources"]["money"] == 2
    assert state["countries"]["B"]["resources"]["money"] == 7
    assert {use["country"] for use in state["control_decision_history"]["uses"]} == {"A", "B"}
    assert state["trigger_definitions"]["broken"] == malformed_definition
    assert state["trigger_definitions"]["not-an-object"] == "broken source"
    assert state["trigger_occurrences"]["broken"] == malformed_occurrence
    assert state["trigger_occurrences"]["not-an-object"] == "broken occurrence"
    assert service.list_definitions(actor_user_id=10)[-1] == "broken source"
    assert service.list_occurrences(actor_user_id=10)[1] == "broken occurrence"


def test_malformed_occurrence_cannot_suppress_or_duplicate_valid_pair(tmp_path):
    db, decision = _setup(tmp_path)
    definition = TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision)).definition
    db.commit(lambda state: state["trigger_occurrences"].update({
        "fake": {"id": "fake", "trigger": {"id": definition["id"], "revision": 1},
                 "source": {"use_id": "same-use"}},
    }))
    state = db.snapshot()
    use = {"id": "same-use", "country": "A", "number": 1,
           "definition_id": decision["id"], "revision": 1,
           "name": "Source", "source_move": 1}
    created = schedule_decision_use(state, use)
    assert len(created) == 1
    assert schedule_decision_use(state, use) == []
    assert state["trigger_occurrences"]["fake"]["source"] == {"use_id": "same-use"}


def test_unrelated_malformed_definition_is_not_authoritative(tmp_path):
    db, decision = _setup(tmp_path)
    valid = TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision)).definition
    unrelated = _candidate(decision, id="unrelated", revision=1, delay_moves=0,
                           source={"kind": "decision_used", "country": "B",
                                   "decision_id": "some-other-decision"})
    mismatched_key = {**valid, "id": "different-from-key"}
    db.commit(lambda state: state["trigger_definitions"].update({
        "unrelated": unrelated, "wrong-key": mismatched_key,
    }))
    result = _consume(db, 1)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert len(result.created_trigger_ids) == 1
    assert state["trigger_occurrences"][result.created_trigger_ids[0]]["trigger"]["id"] == valid["id"]
    assert state["trigger_definitions"]["unrelated"] == unrelated
    assert state["trigger_definitions"]["wrong-key"] == mismatched_key


@pytest.mark.parametrize("key, malformed", [
    ("trigger_definitions", ["not definitions"]),
    ("trigger_definitions", "invalid definitions collection"),
])
def test_malformed_top_level_collection_preserved_without_blocking_move(tmp_path, key, malformed):
    db, decision = _setup(tmp_path)
    TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision))
    db.commit(lambda state: state.__setitem__(key, malformed))
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.snapshot()[key] == malformed
    assert (TriggerService(loaded).list_definitions(actor_user_id=10) if key == "trigger_definitions"
            else TriggerService(loaded).list_occurrences(actor_user_id=10)) == [malformed]
    _consume(loaded, 1)
    reloaded = Database(path=db.path, remote_mirror=None).snapshot()
    assert reloaded[key] == malformed
    assert reloaded["countries"]["A"]["resources"]["money"] == 2
    assert len(reloaded["control_decision_history"]["uses"]) == 1


@pytest.mark.parametrize("malformed", [["not occurrences"], "invalid occurrences collection"])
def test_malformed_occurrence_collection_blocks_only_matching_decision(tmp_path, malformed):
    db, decision = _setup(tmp_path)
    db.create_country("B", _country())
    db.upsert_control_decision("B", {
        "number": 1, "name": "Unrelated", "resource_changes": {"money": 7},
    })
    service = TriggerService(db)
    first = service.save(actor_user_id=10, candidate=_candidate(decision)).definition
    second = service.save(actor_user_id=10, candidate=_candidate(
        decision, name="Second", delay_moves=1)).definition
    db.commit(lambda state: state.__setitem__("trigger_occurrences", malformed))
    loaded = Database(path=db.path, remote_mirror=None)
    assert service.list_occurrences(actor_user_id=10) == [malformed]
    assert DecisionWarService(loaded).select_decision(country="A", number=1).status == "saved"
    assert DecisionWarService(loaded).select_decision(country="B", number=1).status == "saved"
    result = MoveService(loaded).progress(caps={}, expected_move=1)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert result.move_number == 1
    assert result.created_trigger_ids == []
    assert result.failed_decisions["A"] == {
        "number": 1, "name": "Source", "reason": "trigger_scheduling_unavailable",
        "detail": "trigger_occurrences collection is malformed",
    }
    assert "A" not in result.applied_decisions
    assert state["global_variables"]["move_number"] == 2
    assert state["countries"]["A"]["resources"]["money"] == 0
    assert state["countries"]["B"]["resources"]["money"] == 7
    assert [use["country"] for use in state["control_decision_history"]["uses"]] == ["B"]
    assert state["trigger_occurrences"] == malformed

    loaded.commit(lambda current: current.__setitem__("trigger_occurrences", {}))
    MoveService(loaded).progress(caps={}, expected_move=2)
    assert loaded.snapshot()["trigger_occurrences"] == {}
    assert DecisionWarService(loaded).select_decision(country="A", number=1).status == "saved"
    retry = MoveService(loaded).progress(caps={}, expected_move=3)
    repaired = Database(path=db.path, remote_mirror=None).snapshot()
    assert len(retry.created_trigger_ids) == 2
    assert {repaired["trigger_occurrences"][key]["trigger"]["id"]
            for key in retry.created_trigger_ids} == {first["id"], second["id"]}
    assert {repaired["trigger_occurrences"][key]["source"]["use_move"]
            for key in retry.created_trigger_ids} == {3}
    assert repaired["countries"]["A"]["resources"]["money"] == 2
    assert [use["country"] for use in repaired["control_decision_history"]["uses"]] == ["B", "A"]


def test_malformed_occurrence_collection_allows_decision_without_matching_trigger(tmp_path):
    db, _ = _setup(tmp_path)
    db.commit(lambda state: state.__setitem__("trigger_occurrences", ["broken"]))
    result = _consume(db, 1)
    state = Database(path=db.path, remote_mirror=None).snapshot()
    assert result.failed_decisions == {}
    assert state["countries"]["A"]["resources"]["money"] == 2
    assert len(state["control_decision_history"]["uses"]) == 1
    assert state["trigger_occurrences"] == ["broken"]


def test_save_failure_with_malformed_evidence_still_rolls_back(tmp_path):
    db, decision = _setup(tmp_path)
    TriggerService(db).save(actor_user_id=10, candidate=_candidate(decision))
    db.commit(lambda state: state["trigger_definitions"].update({"bad": "invalid"}))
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
