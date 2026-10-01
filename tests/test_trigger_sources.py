"""Step 8.2 source delivery through the accepted Trigger dispatcher."""
from __future__ import annotations

from copy import deepcopy

import pytest

from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.database import Database
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.domain.triggers import TriggerError, normalize_source
from bot.application.decisions import DecisionWarService


def _country():
    return {"resources": {"money": 0, "happiness": 0, "factories": 0,
                          "military_factories": 0, "shipyards": 0,
                          "divisions": 0, "ships": 0},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {},
            "players": [], "deals": []}


def _world(tmp_path):
    db = Database(path=tmp_path / "state.json", remote_mirror=None)
    db.create_country("A", _country())
    db.create_country("B", _country())
    db.commit(lambda state: state["admins"].append(10))
    db.register_player(11)
    db.add_player_country(11, "A")
    return db


def _effect(value=1):
    return {"kind": "effects", "effects": [
        {"type": "add_resource", "target": "acting", "resource": "money", "value": value}]}


def _choice():
    return {"kind": "resolution", "title": {"en": "Tick", "uk": "Тік"},
            "description": {"en": "Choose", "uk": "Оберіть"},
            "stages": [{"id": "choice", "kind": "choice",
                        "scope": {"kind": "country", "country": "A"},
                        "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                                     "result": "success", "effects": []},
                                    {"id": "no", "label": {"en": "No", "uk": "Ні"},
                                     "result": "failure", "effects": []}]}]}


def _trigger(db, source, action=None, conditions=None):
    return TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Source test", "enabled": True, "source": source,
        "conditions": conditions or [], "action": action or _effect(),
    }).definition


def _advance(db, move):
    MoveService(db).progress(caps={}, expected_move=move)


def test_opening_move_one_is_explicit_and_other_openings_do_not_replay(tmp_path):
    db = _world(tmp_path)
    _trigger(db, {"kind": "opening_move", "country": "A", "move": 1})
    _trigger(db, {"kind": "opening_move", "country": "A", "move": 5})
    assert db.snapshot()["trigger_occurrences"] == {}
    assert TriggerService(db).initialize_campaign(actor_user_id=11) == "unauthorized"
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "already_initialized"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1
    db = Database(path=db.path, remote_mirror=None)
    for move in range(1, 5):
        _advance(db, move)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 2
    before = deepcopy(db.snapshot()["trigger_occurrences"])
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["trigger_occurrences"] == before
    assert len(before) == 2


def test_recurring_choices_coexist_and_survive_deactivation(tmp_path):
    db = _world(tmp_path)
    spirit = SpiritService(db).save(actor_user_id=10, candidate={
        "id": "s", "country": "A", "name": "Spirit", "description": "",
        "active": False, "modifiers": {},
    }).spirit
    definition = _trigger(db, {"kind": "spirit_tick", "country": "A", "spirit_id": "s",
                               "anchor": "campaign", "first_move": 4,
                               "interval_moves": 1}, action=_choice())
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                 expected_revision=spirit["revision"])
    for move in range(1, 5):
        _advance(db, move)
    state = db.snapshot()
    pending = sorted(state["resolutions"].values(), key=lambda item: item["source"]["move"])
    assert [item["source"]["move"] for item in pending] == [4, 5]
    assert [item["available_move"] for item in pending] == [4, 5]
    assert len({item["source"]["use_id"] for item in pending}) == 2
    assert state["control_decision_history"]["uses"] == []
    before_second = deepcopy(pending[1])
    response = ResolutionService(db).respond(
        resolution_id=pending[0]["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="yes", actor_user_id=11)
    assert response.status == "resolved"
    assert db.snapshot()["resolutions"][pending[1]["id"]] == before_second
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=False,
                                 expected_revision=2)
    _advance(db, 5)
    assert len(db.snapshot()["resolutions"]) == 2
    deletion = SpiritService(db).delete(actor_user_id=10, spirit_id="s",
                                        expected_revision=3)
    assert deletion.status == "referenced"
    assert deletion.reference == f"trigger_definitions:{definition['id']}"
    assert TriggerService(db).save(actor_user_id=10, candidate={**definition, "enabled": False},
                                   expected_revision=1).status == "updated"
    assert SpiritService(db).delete(actor_user_id=10, spirit_id="s",
                                    expected_revision=3).status == "referenced"
    pending_second = db.snapshot()["resolutions"][pending[1]["id"]]
    assert ResolutionService(db).respond(
        resolution_id=pending_second["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="no", actor_user_id=11).status == "resolved"


@pytest.mark.parametrize("ids", [
    ("a-deactivate", "m-effect", "z-choice"),
    ("z-deactivate", "a-effect", "m-choice"),
])
def test_one_spirit_tick_preserves_all_subscribers_when_effect_deactivates(tmp_path, ids):
    db = _world(tmp_path)
    spirit = SpiritService(db).save(actor_user_id=10, candidate={
        "id": "s", "country": "A", "name": "Spirit", "description": "",
        "active": False, "modifiers": {},
    }).spirit
    source = {"kind": "spirit_tick", "country": "A", "spirit_id": "s",
              "anchor": "campaign", "first_move": 2, "interval_moves": 1}
    actions = [
        {"kind": "effects", "effects": [{"type": "deactivate_spirit", "spirit_id": "s"}]},
        _effect(7), _choice(),
    ]
    for definition_id, action in zip(ids, actions):
        assert TriggerService(db).save(actor_user_id=10, candidate={
            "id": definition_id, "name": definition_id, "enabled": True,
            "source": source, "conditions": [], "action": action,
        }).status == "created"
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                 expected_revision=spirit["revision"])
    _advance(db, 1)
    state = db.snapshot()
    occurrences = {item["trigger"]["id"]: item
                   for item in state["trigger_occurrences"].values()}
    assert set(occurrences) == set(ids)
    assert {key: item["status"] for key, item in occurrences.items()} == {
        ids[0]: "applied", ids[1]: "applied", ids[2]: "dispatched"}
    assert {item["source"]["id"] for item in occurrences.values()} == {"spirit:s:move:2"}
    assert state["spirits"]["s"]["active"] is False
    assert state["countries"]["A"]["resources"]["money"] == 7
    request = next(iter(state["resolutions"].values()))
    assert request["source"]["definition"]["id"] == occurrences[ids[2]]["id"]
    assert request["source"]["definition"]["status"] == "pending"
    assert request["status"] == "pending"
    db = Database(path=db.path, remote_mirror=None)
    _advance(db, 2)
    assert len(db.snapshot()["trigger_occurrences"]) == 3
    assert db.snapshot()["resolutions"][request["id"]]["status"] == "pending"
    assert ResolutionService(db).respond(
        resolution_id=request["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="yes", actor_user_id=11).status == "resolved"


@pytest.mark.parametrize("source_kind", ["spirit_tick", "spirit_changed"])
@pytest.mark.parametrize("surviving_record", ["definition", "occurrence", "resolution"])
def test_spirit_source_references_block_deletion_after_reload(
        tmp_path, source_kind, surviving_record):
    db = _world(tmp_path)
    spirit = SpiritService(db).save(actor_user_id=10, candidate={
        "id": "s", "country": "A", "name": "Spirit", "description": "",
        "active": False, "modifiers": {},
    }).spirit
    source = ({"kind": "spirit_tick", "country": "A", "spirit_id": "s",
               "anchor": "campaign", "first_move": 2, "interval_moves": 1}
              if source_kind == "spirit_tick" else
              {"kind": "spirit_changed", "country": "A", "spirit_id": "s",
               "active": True})
    definition = _trigger(db, source, action=_choice())
    if surviving_record != "definition":
        SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                     expected_revision=spirit["revision"])
        if source_kind == "spirit_tick":
            _advance(db, 1)
        occurrence = next(iter(db.snapshot()["trigger_occurrences"].values()))
        request = next(iter(db.snapshot()["resolutions"].values()))
        db.commit(lambda state: state["trigger_definitions"].clear())
        if surviving_record == "resolution":
            db.commit(lambda state: state["trigger_occurrences"].clear())
    db = Database(path=db.path, remote_mirror=None)
    service = SpiritService(db)
    expected = (f"trigger_definitions:{definition['id']}" if surviving_record == "definition"
                else f"trigger_occurrences:{occurrence['id']}" if surviving_record == "occurrence"
                else f"resolutions:{request['id']}")
    assert service.reference(actor_user_id=10, spirit_id="s") == expected
    deletion = service.delete(actor_user_id=10, spirit_id="s",
                              expected_revision=1 if surviving_record == "definition" else 2)
    assert deletion.status == "referenced"
    assert deletion.reference == expected
    assert "s" in db.snapshot()["spirits"]


def test_world_war_and_war_order_is_independent(tmp_path):
    for first in ("war", "world_war"):
        db = _world(tmp_path / first)
        _trigger(db, {"kind": "world_war_war_active", "country": "A"})
        if first == "war":
            db.start_war("A", "B")
            WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
        else:
            WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
            db.start_war("A", "B")
        assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1
        assert len(db.snapshot()["trigger_occurrences"]) == 1
        db.create_country("C", _country())
        db.start_war("A", "C")
        assert len(db.snapshot()["trigger_occurrences"]) == 1


def test_activation_anchor_restarts_and_late_enable_does_not_catch_up(tmp_path):
    db = _world(tmp_path)
    spirit = SpiritService(db).save(actor_user_id=10, candidate={
        "id": "s", "country": "A", "name": "Spirit", "description": "",
        "active": False, "modifiers": {},
    }).spirit
    definition = _trigger(db, {"kind": "spirit_tick", "country": "A", "spirit_id": "s",
                               "anchor": "activation", "first_move": 1,
                               "interval_moves": 2})
    service = TriggerService(db)
    service.save(actor_user_id=10, candidate={**definition, "enabled": False},
                 expected_revision=1)
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                 expected_revision=spirit["revision"])
    _advance(db, 1)
    assert db.snapshot()["trigger_occurrences"] == {}
    _advance(db, 2)
    assert db.snapshot()["trigger_occurrences"] == {}
    disabled = db.snapshot()["trigger_definitions"][definition["id"]]
    service.save(actor_user_id=10, candidate={**disabled, "enabled": True},
                 expected_revision=2)
    _advance(db, 3)
    assert [item["source"]["move"] for item in db.snapshot()["trigger_occurrences"].values()] == [4]
    accepted = deepcopy(next(iter(db.snapshot()["trigger_occurrences"].values())))
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=False,
                                 expected_revision=2)
    _advance(db, 4)
    assert len(db.snapshot()["trigger_occurrences"]) == 1
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                 expected_revision=3)
    assert db.snapshot()["spirit_timer_anchors"]["s"]["move"] == 5
    _advance(db, 5)
    state = db.snapshot()
    assert sorted(item["source"]["move"] for item in state["trigger_occurrences"].values()) == [4, 6]
    assert state["trigger_occurrences"][accepted["id"]] == accepted
    assert Database(path=db.path, remote_mirror=None).snapshot()["spirit_timer_anchors"] == state["spirit_timer_anchors"]


def test_war_duration_uses_individual_active_occurrences(tmp_path):
    db = _world(tmp_path)
    db.create_country("C", _country())
    _trigger(db, {"kind": "war_duration", "country": "A", "minimum_moves": 4,
                  "repeat": "once_per_war"})
    old = db.start_war("A", "B")
    _advance(db, 1)
    db.start_war("A", "C")
    for move in (2, 3):
        _advance(db, move)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1
    predicate = {"war_duration": {"country": "acting", "op": ">=", "moves": 4}}
    assert evaluate_tree(predicate, db.snapshot(), EvaluationContext("A", 4)) is True
    db.end_war("A", "B", occurrence_id=old["id"])
    assert evaluate_tree(predicate, db.snapshot(), EvaluationContext("A", 4)) is False
    fresh = db.start_war("A", "B")
    assert fresh["id"] != old["id"]
    assert evaluate_tree(predicate, db.snapshot(), EvaluationContext("A", 4)) is False
    _advance(db, 4)
    assert evaluate_tree(predicate, db.snapshot(), EvaluationContext("A", 5)) is True
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 2
    for move in (5, 6):
        _advance(db, move)
    state = db.snapshot()
    assert evaluate_tree(predicate, state, EvaluationContext("A", 7)) is True
    assert len(state["trigger_occurrences"]) == 3
    assert {item["source"]["related_id"] for item in state["trigger_occurrences"].values()} == {
        old["id"], fresh["id"], "war 1"}


def test_source_effects_feed_queue_and_cycles_roll_back(tmp_path):
    db = _world(tmp_path)
    spirit = SpiritService(db).save(actor_user_id=10, candidate={
        "id": "s", "country": "A", "name": "Spirit", "description": "",
        "active": False, "modifiers": {},
    }).spirit
    _trigger(db, {"kind": "spirit_changed", "country": "A", "spirit_id": "s",
                  "active": True}, action={"kind": "effects", "effects": [
                      {"type": "deactivate_spirit", "spirit_id": "s"}]})
    _trigger(db, {"kind": "spirit_changed", "country": "A", "spirit_id": "s",
                  "active": False}, action=_effect(3))
    SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                 expected_revision=spirit["revision"])
    assert db.snapshot()["spirits"]["s"]["active"] is False
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 3
    assert len(db.snapshot()["trigger_occurrences"]) == 2

    false_definition = next(item for item in db.snapshot()["trigger_definitions"].values()
                            if item["source"].get("active") is False)
    TriggerService(db).save(actor_user_id=10, candidate={**false_definition, "action": {
        "kind": "effects", "effects": [{"type": "activate_spirit", "spirit_id": "s"}]}},
        expected_revision=1)
    before = db.snapshot()
    with pytest.raises(TriggerError, match="cycle"):
        SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                     expected_revision=3)
    assert db.snapshot() == before


@pytest.mark.parametrize("policy", [{}, {"repeat": "once"}])
def test_source_save_failure_rolls_back_fact_occurrence_and_effect(tmp_path, monkeypatch, policy):
    db = _world(tmp_path)
    _trigger(db, {"kind": "world_war_changed", "country": "A", "to": 1, **policy})
    before = db.snapshot()
    monkeypatch.setattr(db, "_write", lambda: (_ for _ in ()).throw(OSError("disk failure")))
    with pytest.raises(OSError, match="disk failure"):
        WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    assert db.snapshot() == before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    monkeypatch.undo()
    WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    assert len(db.snapshot()["trigger_occurrences"]) == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1


def test_request_save_failure_rolls_back_move_one_receipt_and_request(tmp_path, monkeypatch):
    db = _world(tmp_path)
    _trigger(db, {"kind": "opening_move", "country": "A", "move": 1}, action=_choice())
    before = db.snapshot()
    monkeypatch.setattr(db, "_write", lambda: (_ for _ in ()).throw(OSError("disk failure")))
    with pytest.raises(OSError, match="disk failure"):
        TriggerService(db).initialize_campaign(actor_user_id=10)
    assert db.snapshot() == before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before


def test_move_one_request_is_available_after_explicit_initialization(tmp_path):
    db = _world(tmp_path)
    _trigger(db, {"kind": "opening_move", "country": "A", "move": 1}, action=_choice())
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    request = next(iter(db.snapshot()["resolutions"].values()))
    assert request["available_move"] == request["source"]["move"] == 1
    assert ResolutionService(db).respond(
        resolution_id=request["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="yes", actor_user_id=11).status == "resolved"


def test_repeated_war_transition_delivery_is_idempotent(tmp_path):
    db = _world(tmp_path)
    _trigger(db, {"kind": "war_started", "country": "A"})
    started = db.start_war("A", "B")
    first = deepcopy(db.snapshot()["trigger_occurrences"])
    ref = {"id": f"war_started:{started['id']}", "kind": "war_started",
           "move": started["started_move"], "related_id": started["id"],
           "cause_id": started["id"]}
    db.commit(lambda state: state.setdefault("_trigger_source_refs", []).extend([ref, ref]))
    assert db.snapshot()["trigger_occurrences"] == first
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1


def test_war_end_and_wt_receipt_use_authoritative_sources(tmp_path):
    db = _world(tmp_path)
    _trigger(db, {"kind": "war_ended", "country": "A", "with": "B"})
    _trigger(db, {"kind": "wt_threshold_fired", "country": "A", "threshold": "25"})
    war = db.start_war("A", "B")
    assert db.snapshot()["trigger_occurrences"] == {}
    db.end_war("A", "B", occurrence_id=war["id"])
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1
    assert WtRuleService(db).fire(actor_user_id=10, threshold="25", expected_revision=1) == "fired"
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == 1
    assert {item["source"]["kind"] for item in state["trigger_occurrences"].values()} == {
        "war_ended", "wt_threshold_fired"}


def test_source_edit_disable_and_duplicate_delivery_preserve_accepted_occurrence(tmp_path):
    db = _world(tmp_path)
    definition = _trigger(db, {"kind": "world_war_changed", "country": "A", "to": 1})
    assert WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    accepted = deepcopy(next(iter(db.snapshot()["trigger_occurrences"].values())))
    service = TriggerService(db)
    updated = service.save(actor_user_id=10, candidate={**definition, "enabled": False,
                       "action": _effect(9)}, expected_revision=1).definition
    assert service.delete(actor_user_id=10, trigger_id=updated["id"],
                          expected_revision=2).status == "referenced"
    db.commit(lambda state: state["event_facts"].update({}))
    assert db.snapshot()["trigger_occurrences"][accepted["id"]] == accepted
    WtRuleService(db).set_world_war(actor_user_id=10, expected=1, value=0)
    WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    assert len(db.snapshot()["trigger_occurrences"]) == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1


@pytest.mark.parametrize("kind,fields", [
    ("world_war_changed", {"to": 1}),
    ("spirit_changed", {"spirit_id": "s", "active": True}),
    ("war_started", {"with": "B"}),
    ("war_ended", {}),
])
@pytest.mark.parametrize("once", [False, True])
def test_transition_repeat_policy_is_durable_and_legacy_sources_recur(tmp_path, kind, fields, once):
    db = _world(tmp_path)
    if kind == "spirit_changed":
        SpiritService(db).save(actor_user_id=10, candidate={
            "id": "s", "country": "A", "name": "Spirit", "description": "",
            "active": False, "modifiers": {}})
    raw = {"kind": kind, "country": "A", **fields, **({"repeat": "once"} if once else {})}
    assert normalize_source(raw) == raw
    definition = _trigger(db, raw)
    for cycle in range(2):
        if kind == "world_war_changed":
            WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
        elif kind == "spirit_changed":
            revision = db.snapshot()["spirits"]["s"]["revision"]
            SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=True,
                                         expected_revision=revision)
        else:
            war = db.start_war("A", "B")
            if kind == "war_ended":
                db.end_war("A", "B", occurrence_id=war["id"])
        state = db.snapshot()
        assert state["trigger_definitions"][definition["id"]]["source"] == raw
        assert len(state["trigger_occurrences"]) == (1 if once else cycle + 1)
        assert state["countries"]["A"]["resources"]["money"] == (1 if once else cycle + 1)
        if cycle == 0:
            accepted = deepcopy(state["trigger_occurrences"])
        elif once:
            assert state["trigger_occurrences"] == accepted
        db = Database(path=db.path, remote_mirror=None)
        assert db.snapshot() == state
        if kind == "world_war_changed":
            WtRuleService(db).set_world_war(actor_user_id=10, expected=1, value=0)
        elif kind == "spirit_changed":
            revision = db.snapshot()["spirits"]["s"]["revision"]
            SpiritService(db).set_active(actor_user_id=10, spirit_id="s", active=False,
                                         expected_revision=revision)
        elif kind == "war_started":
            db.end_war("A", "B", occurrence_id=war["id"])


@pytest.mark.parametrize("repeat", [None, False, 1, [], {}, "each_transition", "once_per_war"])
def test_invalid_transition_repeat_policy_is_rejected(repeat):
    with pytest.raises(TriggerError, match="repeat policy"):
        normalize_source({"kind": "world_war_changed", "country": "A", "to": 1,
                          "repeat": repeat})


def test_once_transition_edit_does_not_reset_identity_or_pending_snapshot(tmp_path):
    db = _world(tmp_path)
    definition = _trigger(db, {"kind": "world_war_changed", "country": "A", "to": 1,
                               "repeat": "once"}, action=_choice())
    WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    accepted = db.snapshot()
    assert next(iter(accepted["trigger_occurrences"].values()))["status"] == "dispatched"
    updated = TriggerService(db).save(actor_user_id=10, candidate={
        **definition, "enabled": False, "action": _effect(99)}, expected_revision=1).definition
    # Even selection changes retain the receipt for this definition/source kind.
    updated = TriggerService(db).save(actor_user_id=10, candidate={
        **updated, "enabled": True,
        "source": {**updated["source"], "country": "B", "to": 0}},
        expected_revision=2).definition
    db = Database(path=db.path, remote_mirror=None)
    WtRuleService(db).set_world_war(actor_user_id=10, expected=1, value=0)
    WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    state = db.snapshot()
    assert state["trigger_occurrences"] == accepted["trigger_occurrences"]
    assert state["resolutions"] == accepted["resolutions"]
    assert state["countries"] == accepted["countries"]
    request = next(iter(state["resolutions"].values()))
    assert ResolutionService(db).respond(
        resolution_id=request["id"], expected_revision=1, stage_id="choice",
        expected_stage_revision=1, option_id="yes", actor_user_id=11).status == "resolved"


@pytest.mark.parametrize("terminal", ["skipped", "failed"])
def test_once_transition_terminal_failure_is_consumed_not_retried(tmp_path, terminal):
    db = _world(tmp_path)
    definition = _trigger(db, {"kind": "world_war_changed", "country": "A", "to": 1,
                               "repeat": "once"},
                          conditions=["money > 0"] if terminal == "skipped" else [],
                          action={"kind": "effects", "effects": [
                              {"type": "activate_spirit", "spirit_id": "missing"}]
                          } if terminal == "failed" else _effect())
    WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    accepted = db.snapshot()["trigger_occurrences"]
    assert next(iter(accepted.values()))["status"] == terminal
    TriggerService(db).save(actor_user_id=10, candidate={
        **definition, "conditions": [], "action": _effect()}, expected_revision=1)
    db = Database(path=db.path, remote_mirror=None)
    WtRuleService(db).set_world_war(actor_user_id=10, expected=1, value=0)
    WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1)
    assert db.snapshot()["trigger_occurrences"] == accepted
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0


def test_opening_sources_run_before_due_decision_triggers_and_receive_move_caps(tmp_path):
    db = _world(tmp_path)
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "Choice", "max_uses": 1, "resource_changes": {}})
    TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Due Decision", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 1,
        "conditions": [{"compare": {"left": {"resource": {"country": "acting", "name": "money"}},
                                 "op": ">=", "right": {"number": 10}}}],
        "action": _effect(5),
    })
    _trigger(db, {"kind": "opening_move", "country": "A", "move": 2}, action=_effect(10))
    _trigger(db, {"kind": "opening_move", "country": "A", "move": 2}, action={
        "kind": "effects", "effects": [{"type": "set_resource", "target": "acting",
                                        "resource": "divisions", "value": 90}]})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    result = MoveService(db).progress(caps={"divisions": {"max": 50}}, expected_move=1)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 15
    assert db.snapshot()["countries"]["A"]["resources"]["divisions"] == 50
    assert len(result.applied_triggers) == 3
    assert len(result.created_trigger_ids) == 3
