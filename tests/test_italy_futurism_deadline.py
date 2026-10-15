"""R5.1 executes the canonical deadline through real local move transactions."""
from copy import deepcopy
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService, StaleMoveError
from bot.application.triggers import TriggerService
from bot.config import BotConfig
from bot.database import Database, initialise_from_config
from bot.domain.decision_history import count, uses

ROOT = Path(__file__).resolve().parents[1]
ITALY = "Італія"
DECISION = "italy-decision-07"
TRIGGER = "italy-futurism-deadline"


def config():
    return BotConfig(bot_token="offline-test", **json.loads((ROOT / "config.json").read_text()))


@pytest.fixture
def db(tmp_path):
    database = Database(path=tmp_path / "campaign.json", remote_mirror=None)
    assert initialise_from_config(config(), database) == "applied"
    database.add_admin(90)
    database.commit(lambda state: state["countries"][ITALY]["resources"].update(
        factories=3, happiness=70))
    return database


def advance(db, target):
    results = []
    while (move := db.snapshot()["global_variables"]["move_number"]) < target:
        results.append(MoveService(db).progress(caps={}, expected_move=move))
    return results


def occurrences(db):
    return [record for record in db.snapshot()["trigger_occurrences"].values()
            if record["trigger"]["id"] == TRIGGER]


def resources(db):
    return db.snapshot()["countries"][ITALY]["resources"]


def penalty_facts(db):
    ids = {record["id"] for record in occurrences(db)}
    return [fact for fact in db.snapshot()["event_facts"].values()
            if fact["source"]["kind"] == "trigger_occurrence" and fact["cause_id"] in ids]


def test_canonical_definition_and_decision_contract():
    bundle = config().campaign_bootstrap
    trigger = bundle.trigger_definitions[TRIGGER]
    assert trigger == {
        "id": TRIGGER, "revision": 1, "name": TRIGGER, "enabled": True,
        "source": {"kind": "opening_move", "country": ITALY, "move": 5},
        "conditions": [{"decision": {"country": "acting", "number": 7,
                                      "definition_id": DECISION, "test": "not_used"}}],
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "factories",
             "value": -1, "clamp_at_zero": True},
            {"type": "add_resource", "target": "acting", "resource": "happiness",
             "value": -15, "clamp_at_zero": True}]},
    }
    decision = bundle.control_decisions[ITALY][6]
    assert decision["id"] == DECISION and decision["revision"] == 1
    assert decision["max_uses"] == 1 and decision["enabled"] is True
    assert "manual_action" not in decision
    assert decision["conditions"] == [
        {"compare": {"left": {"move": "current"}, "op": ">=", "right": {"number": 1}}},
        {"compare": {"left": {"move": "current"}, "op": "<", "right": {"number": 5}}},
    ]
    assert decision["effects"] == [
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 100},
        {"type": "add_resource", "target": "acting", "resource": "military_factories", "value": 1},
        {"type": "add_resource", "target": "acting", "resource": "happiness", "value": -10,
         "clamp_at_zero": True},
        {"type": "add_global", "name": "tension", "value": 6},
    ]


@pytest.mark.parametrize("factories,happiness", [(3, 70), (0, 0), (0, 7), (1, 14), (1, 15)])
def test_unused_penalty_once_at_opening_five_with_actual_receipts(db, factories, happiness):
    db.commit(lambda state: state["countries"][ITALY]["resources"].update(
        factories=factories, happiness=happiness))
    assert not occurrences(db) and not penalty_facts(db)
    for target in (2, 3, 4):
        advance(db, target)
        assert not occurrences(db) and not penalty_facts(db)
        assert resources(db)["factories"] == factories
        assert resources(db)["happiness"] == happiness
    result = advance(db, 5)[0]
    record, = occurrences(db)
    assert record["status"] == "applied" and record["due_move"] == 5
    assert record["source"]["move"] == record["result"]["move"] == 5
    assert record in result.applied_triggers
    assert resources(db)["factories"] == max(0, factories - 1)
    assert resources(db)["happiness"] == max(0, happiness - 15)
    receipts = {receipt["resource"]: receipt for receipt in record["result"]["effects"]}
    facts = {fact["payload"]["resource"]: fact for fact in penalty_facts(db)}
    assert set(receipts) == set(facts) == {"factories", "happiness"}
    for resource, before, requested in (("factories", factories, -1), ("happiness", happiness, -15)):
        applied = -min(before, -requested)
        assert receipts[resource]["before"] == before
        assert receipts[resource]["after"] == before + applied
        assert receipts[resource]["after"] - receipts[resource]["before"] == applied
        requested_effect = next(effect for effect in record["action"]["effects"]
                                if effect["resource"] == resource)
        assert requested_effect["value"] == requested
        assert facts[resource]["country"] == ITALY and facts[resource]["move"] == 5
        assert facts[resource]["payload"]["requested_delta"] == requested
        assert facts[resource]["payload"]["applied_delta"] == applied
    assert count(db.snapshot(), ITALY, 7, definition_id=DECISION) == 0
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=4)
    db = Database(path=db.path, remote_mirror=None)
    saved_facts = penalty_facts(db)
    assert occurrences(db) == [record]
    advance(db, 8)
    db = Database(path=db.path, remote_mirror=None)
    assert occurrences(db) == [record] and penalty_facts(db) == saved_facts
    assert resources(db)["factories"] == max(0, factories - 1)
    assert resources(db)["happiness"] == max(0, happiness - 15)


@pytest.mark.parametrize("move", [1, 2, 3, 4])
def test_consumed_in_each_allowed_move_keeps_rewards_history_and_avoids_penalty(db, move):
    advance(db, move)
    before = resources(db)
    tension = db.snapshot()["global_variables"]["tension"]
    assert DecisionWarService(db).select_decision(country=ITALY, number=7).status == "saved"
    assert uses(db.snapshot(), country=ITALY, definition_id=DECISION) == []
    result = advance(db, move + 1)[0]
    use, = uses(db.snapshot(), country=ITALY, definition_id=DECISION)
    assert use == result.applied_decision_uses[ITALY]
    assert use["source_move"] == move and use["number"] == 7 and use["revision"] == 1
    assert resources(db)["factories"] == before["factories"]
    assert resources(db)["happiness"] == before["happiness"] - 10
    assert resources(db)["military_factories"] == before["military_factories"] + 1
    decision_facts = [fact for fact in db.snapshot()["event_facts"].values()
                      if fact["source"]["kind"] == "decision_used" and fact["cause_id"] == use["id"]]
    resource_facts = {fact["payload"]["resource"]: fact for fact in decision_facts
                      if fact["kind"] == "resource_changed"}
    assert {key: value["payload"]["requested_delta"] for key, value in resource_facts.items()} == {
        "money": 100, "military_factories": 1, "happiness": -10}
    assert all(fact["payload"]["requested_delta"] == fact["payload"]["applied_delta"]
               for fact in resource_facts.values())
    assert db.snapshot()["global_variables"]["tension"] == tension + 6
    if move < 4:
        assert DecisionWarService(db).select_decision(country=ITALY, number=7).status == "already_used"
    db = Database(path=db.path, remote_mirror=None)
    advance(db, 5)
    record, = occurrences(db)
    assert record["status"] == "skipped" and record["result"]["reason"] == "conditions_false"
    assert not penalty_facts(db)
    advance(db, 7)
    assert occurrences(db) == [record]
    assert uses(db.snapshot(), country=ITALY, definition_id=DECISION) == [use]
    assert resources(db)["happiness"] == before["happiness"] - 10


@pytest.mark.parametrize("strict_override", [False, True])
def test_low_happiness_consumption_and_explicit_strict_override_keep_deadline_contract(db, strict_override):
    if strict_override:
        # A locally authored strict exception must still reject the whole use;
        # selection alone cannot satisfy the stable-ID deadline condition.
        decision = db.list_control_decisions(ITALY)[6]
        decision["effects"][2]["clamp_at_zero"] = False
        db.upsert_control_decision(ITALY, decision, expected_revision=decision["revision"])
    advance(db, 4)
    assert DecisionWarService(db).select_decision(country=ITALY, number=7).status == "saved"
    db.commit(lambda state: state["countries"][ITALY]["resources"].update(happiness=0))
    before = resources(db)
    result = advance(db, 5)[0]
    if strict_override:
        assert result.failed_decisions[ITALY]["number"] == 7
        assert ITALY not in result.applied_decision_uses
        assert not uses(db.snapshot(), country=ITALY, definition_id=DECISION)
    else:
        assert ITALY not in result.failed_decisions
        assert result.applied_decision_uses[ITALY]["definition_id"] == DECISION
        assert len(uses(db.snapshot(), country=ITALY, definition_id=DECISION)) == 1
        loss, = [f for f in db.snapshot()["event_facts"].values()
                 if f["source"]["kind"] == "decision_used" and f["country"] == ITALY
                 and f["payload"].get("resource") == "happiness"]
        assert loss["payload"]["requested_delta"] == -10
        assert loss["payload"]["applied_delta"] == 0
    assert not db.snapshot()["control_decision_choices"]
    assert occurrences(db)[0]["status"] == ("applied" if strict_override else "skipped")
    assert resources(db)["factories"] == before["factories"] - int(strict_override)
    assert resources(db)["happiness"] == 0
    assert resources(db)["military_factories"] == before["military_factories"] + int(not strict_override)
    assert db.snapshot()["global_variables"]["tension"] == (0 if strict_override else 6)


def test_decision_window_closes_at_move_five(db):
    advance(db, 5)
    assert DecisionWarService(db).select_decision(country=ITALY, number=7).status == "conditions_not_met"
    assert not uses(db.snapshot(), country=ITALY, definition_id=DECISION)


@pytest.mark.parametrize("history", [
    {"Італія": [7]},
    {"legacy_counts": {"Італія": {7: 1}}, "uses": []},
    {"legacy_counts": {}, "uses": [{"id": "legacy-use", "country": ITALY, "number": 7,
        "definition_id": "legacy:Італія:7", "revision": 1, "name": "Legacy", "source_move": 2}]},
    {"legacy_counts": {}, "uses": [{"id": "replacement-use", "country": ITALY, "number": 7,
        "definition_id": "replacement-decision", "revision": 1, "name": "Replacement", "source_move": 2}]},
    {"legacy_counts": {}, "uses": [{"id": "other-use", "country": "Франція", "number": 7,
        "definition_id": "france-decision-07", "revision": 1, "name": "Other", "source_move": 2}]},
])
def test_existing_legacy_or_other_identity_history_is_retained_without_rebinding(db, history):
    db.commit(lambda state: state.update(control_decision_history=deepcopy(history)))
    db = Database(path=db.path, remote_mirror=None)
    before = db.snapshot()["control_decision_history"]
    advance(db, 5)
    assert occurrences(db)[0]["status"] == "applied"
    assert db.snapshot()["control_decision_history"] == before


@pytest.mark.parametrize("delete", [False, True])
def test_retained_exact_id_history_survives_revision_name_changes_and_deletion(db, delete):
    decision = db.list_control_decisions(ITALY)[6]
    edited = db.upsert_control_decision(ITALY, {**decision, "name": "Edited Futurism"})
    assert edited["id"] == DECISION and edited["revision"] == 2
    DecisionWarService(db).select_decision(country=ITALY, number=7)
    advance(db, 2)
    historical = uses(db.snapshot(), country=ITALY, definition_id=DECISION)
    assert historical[0]["name"] == "Edited Futurism" and historical[0]["revision"] == 2
    if delete:
        assert db.delete_control_decision(ITALY, 7)
    else:
        db.upsert_control_decision(ITALY, {**edited, "name": "Renamed after use"})
    db = Database(path=db.path, remote_mirror=None)
    advance(db, 5)
    assert occurrences(db)[0]["status"] == "skipped"
    assert uses(db.snapshot(), country=ITALY, definition_id=DECISION) == historical
    assert not penalty_facts(db)


def test_unrelated_decision_and_countries_match_campaign_without_deadline(db, tmp_path):
    # A parallel campaign differs only in whether this one new Trigger is enabled.
    control = Database(path=tmp_path / "control.json", remote_mirror=None)
    state = db.snapshot()
    state["trigger_definitions"][TRIGGER]["enabled"] = False
    control.replace_data(state)
    for database in (db, control):
        assert DecisionWarService(database).select_decision(country=ITALY, number=1).status == "saved"
        advance(database, 5)
    actual, expected = db.snapshot(), control.snapshot()
    for name in actual["countries"]:
        if name != ITALY:
            assert actual["countries"][name] == expected["countries"][name]
    italy = deepcopy(actual["countries"][ITALY])
    italy["resources"]["factories"] += 1
    italy["resources"]["happiness"] += 15
    assert italy == expected["countries"][ITALY]
    actual_uses = uses(actual, country=ITALY)
    expected_uses = uses(expected, country=ITALY)
    assert len(actual_uses) == len(expected_uses) == 1
    assert actual_uses[0]["definition_id"] == expected_uses[0]["definition_id"] == "italy-decision-01"
    assert actual["control_decisions"] == expected["control_decisions"]


def test_failed_save_rolls_back_resources_facts_occurrence_and_retry(db, monkeypatch):
    advance(db, 4)
    before, content = db.snapshot(), db.path.read_bytes()
    real_save = db._store.save
    monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("disk failure")))
    with pytest.raises(OSError, match="disk failure"):
        advance(db, 5)
    assert db.snapshot() == before and db.path.read_bytes() == content
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    assert not occurrences(db) and not penalty_facts(db)
    monkeypatch.setattr(db._store, "save", real_save)
    advance(db, 5)
    record, = occurrences(db)
    assert record["status"] == "applied" and len(penalty_facts(db)) == 2
    assert resources(db)["factories"] == before["countries"][ITALY]["resources"]["factories"] - 1
    advance(db, 6)
    assert occurrences(db) == [record]


@pytest.mark.parametrize("status", ["applied", "skipped"])
def test_terminal_occurrence_snapshot_survives_definition_edits_and_reload(db, status):
    if status == "skipped":
        DecisionWarService(db).select_decision(country=ITALY, number=7)
    advance(db, 5)
    record, = occurrences(db)
    assert record["status"] == status
    service = TriggerService(db)
    original = db.snapshot()["trigger_definitions"][TRIGGER]
    edited = {**original, "enabled": False, "conditions": [],
              "action": {"kind": "effects", "effects": [
                  {"type": "add_resource", "target": "acting", "resource": "money", "value": 999}]}}
    assert service.save(actor_user_id=90, candidate=edited, expected_revision=1).status == "updated"
    db = Database(path=db.path, remote_mirror=None)
    assert occurrences(db) == [record]
    assert record["conditions"] == original["conditions"] and record["action"] == original["action"]
    advance(db, 7)
    assert occurrences(db) == [record]


def test_added_after_deadline_has_no_retroactive_replay_or_bootstrap_migration(db):
    original = db.snapshot()["trigger_definitions"][TRIGGER]
    db.commit(lambda state: state["trigger_definitions"].pop(TRIGGER))
    advance(db, 5)
    before, content = db.snapshot(), db.path.read_bytes()
    assert initialise_from_config(config(), db) == "already_applied"
    assert db.snapshot() == before and db.path.read_bytes() == content
    assert TRIGGER not in db.snapshot()["trigger_definitions"]
    assert TriggerService(db).save(actor_user_id=90, candidate=original).status == "created"
    db = Database(path=db.path, remote_mirror=None)
    assert not occurrences(db)
    advance(db, 7)
    assert not occurrences(db) and not penalty_facts(db)
    assert resources(db)["factories"] == 3 and resources(db)["happiness"] == 70


def test_failed_save_of_move_four_use_rolls_back_rewards_history_and_skipped_occurrence(db, monkeypatch):
    advance(db, 4)
    assert DecisionWarService(db).select_decision(country=ITALY, number=7).status == "saved"
    before, content = db.snapshot(), db.path.read_bytes()
    real_save = db._store.save
    monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("disk failure")))
    with pytest.raises(OSError, match="disk failure"):
        advance(db, 5)
    assert db.snapshot() == before and db.path.read_bytes() == content
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    monkeypatch.setattr(db._store, "save", real_save)
    advance(db, 5)
    assert occurrences(db)[0]["status"] == "skipped" and not penalty_facts(db)
    historical, = uses(db.snapshot(), country=ITALY, definition_id=DECISION)
    assert historical["source_move"] == 4
    assert resources(db)["happiness"] == 60 and resources(db)["factories"] == 3


def test_competing_move_four_progressions_apply_penalty_once(db):
    from concurrent.futures import ThreadPoolExecutor

    advance(db, 4)

    def progress():
        try:
            MoveService(db).progress(caps={}, expected_move=4)
            return "committed"
        except StaleMoveError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: progress(), range(2)))
    assert sorted(outcomes) == ["committed", "stale"]
    assert len(occurrences(db)) == 1 and len(penalty_facts(db)) == 2
    assert resources(db)["factories"] == 2 and resources(db)["happiness"] == 55
