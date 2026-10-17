from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import Mock
import json

import pytest

from bot.application.decisions import DecisionWarService
from bot.application.countries import CountryService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.application.triggers import TriggerService
from bot.database import Database
from bot.domain.campaign_modifiers import resolve_all_effective_modifiers, resolve_effective_modifiers
from bot.domain.effects import EffectError, apply_effects, normalize_effects
from bot.domain.economy import purchase_cost
from bot.domain.structured_conditions import ConditionError, EvaluationContext, evaluate_tree, normalize_conditions
from bot.domain.spirits import SpiritError, normalize_spirit


def country(*, money=100, factories=0):
    return {"resources": {"money": money, "happiness": 0, "factories": factories,
                          "military_factories": 0, "shipyards": 0, "divisions": 0,
                          "ships": 0, "steel": 10, "oil": 10},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {},
            "players": [], "deals": []}


def spirit(**changes):
    value = {"id": "spirit-x", "country": "A", "name": "Generic spirit",
             "description": "First line\n\nFull manual text: steel and oil stay manual.\n" * 20,
             "active": True, "modifiers": {}}
    value.update(changes)
    return value


def world(tmp_path):
    db = Database(path=tmp_path / "state.json", remote_mirror=None)
    db.create_country("A", country())
    db.create_country("B", country())
    db.commit(lambda state: state["admins"].append(10))
    return db, SpiritService(db)


def operation(active=False):
    return {"type": "activate_spirit" if active else "deactivate_spirit",
            "spirit_id": "spirit-x"}


def advance(db, move):
    return MoveService(db).progress(caps={}, expected_move=move)


def test_create_reload_edit_stale_authorization_and_state_transitions(tmp_path):
    db, service = world(tmp_path)
    assert service.save(actor_user_id=9, candidate=spirit()).status == "unauthorized"
    assert service.evidence(actor_user_id=10) == {}
    with pytest.raises(PermissionError):
        service.evidence(actor_user_id=9)
    created = service.save(actor_user_id=10, candidate=spirit())
    assert created.status == "created"
    assert created.spirit["description"] == spirit()["description"]
    db = Database(path=db.path, remote_mirror=None)
    service = SpiritService(db)
    assert service.evidence(actor_user_id=10)["spirit-x"] == created.spirit
    assert service.save(actor_user_id=10, candidate=spirit(name="Changed"),
                        expected_revision=0).status == "stale_revision"
    changed = service.save(actor_user_id=10, candidate=spirit(name="Changed"),
                           expected_revision=1)
    assert changed.spirit["revision"] == 2
    assert changed.spirit["description"] == created.spirit["description"]
    assert service.set_active(actor_user_id=9, spirit_id="spirit-x", active=False,
                              expected_revision=2).status == "unauthorized"
    assert service.set_active(actor_user_id=10, spirit_id="spirit-x", active=False,
                              expected_revision=2).status == "updated"
    assert service.set_active(actor_user_id=10, spirit_id="spirit-x", active=False,
                              expected_revision=3).status == "unchanged"
    assert service.set_active(actor_user_id=10, spirit_id="spirit-x", active=True,
                              expected_revision=3).spirit["revision"] == 4
    assert service.set_active(actor_user_id=10, spirit_id="spirit-x", active=False,
                              expected_revision=3).status == "stale_revision"


@pytest.mark.parametrize("change", [
    {"id": ""}, {"country": "missing"}, {"name": ""}, {"description": None},
    {"active": 1}, {"modifiers": {"not_supported": 2}},
    {"unexpected": "field"},
    {"modifiers": {"factory_production": 0}},
    {"modifiers": {"factory_production": float("inf")}},
    {"modifiers": {"factory_production": True}},
])
def test_bad_writes_rejected_without_state_change(tmp_path, change):
    db, service = world(tmp_path)
    before = db.snapshot()
    with pytest.raises((SpiritError, ValueError)):
        service.save(actor_user_id=10, candidate=spirit(**change))
    assert db.snapshot() == before


def test_legacy_normalization_preserves_malformed_evidence(tmp_path):
    db, _ = world(tmp_path)
    raw = db.snapshot()
    del raw["spirits"]
    del raw["retired_spirit_ids"]
    legacy_path = tmp_path / "legacy.json"
    legacy_path.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    db = Database(path=legacy_path, remote_mirror=None)
    assert db.snapshot()["spirits"] == {}
    assert db.snapshot()["retired_spirit_ids"] == []
    assert json.loads(legacy_path.read_text(encoding="utf-8"))["spirits"] == {}
    db.commit(lambda state: state["spirits"].update(bad={"id": "bad", "active": "maybe"}))
    assert Database(path=db.path, remote_mirror=None).snapshot()["spirits"]["bad"]["active"] == "maybe"


def test_spirit_conditions_and_unknown_under_boolean_composition(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    state = db.snapshot()
    context = EvaluationContext("A", 1)
    active = {"spirit": {"id": "spirit-x", "state": "active"}}
    inactive = {"spirit": {"id": "spirit-x", "state": "inactive"}}
    assert normalize_conditions([active, inactive]) == [active, inactive]
    assert evaluate_tree(active, state, context)
    assert not evaluate_tree(inactive, state, context)
    service.set_active(actor_user_id=10, spirit_id="spirit-x", active=False,
                       expected_revision=1)
    assert evaluate_tree(inactive, db.snapshot(), context)
    missing = {"spirit": {"id": "missing", "state": "active"}}
    for predicate in (missing, {"not": missing}, {"any": [active, missing]},
                      {"all": [inactive, missing]}):
        with pytest.raises(ConditionError, match="unknown Spirit"):
            evaluate_tree(predicate, state, context)
    assert service.delete(actor_user_id=10, spirit_id="spirit-x",
                          expected_revision=2).status == "deleted"
    with pytest.raises(ConditionError, match="unknown Spirit"):
        evaluate_tree({"not": inactive}, db.snapshot(), context)


@pytest.mark.parametrize("bad", [
    {"type": "activate_spirit", "spirit_id": ""},
    {"type": "deactivate_spirit", "spirit_id": 1},
    {"type": "activate_spirit", "spirit_id": "spirit-x", "value": 1},
])
def test_spirit_effect_schema_is_strict(bad):
    with pytest.raises(EffectError):
        normalize_effects([bad])
    with pytest.raises(ConditionError):
        normalize_conditions({"spirit": {"id": "spirit-x", "state": "unknown"}})


def test_mixed_effects_are_atomic_idempotent_and_save_failure_rolls_back(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    bundle = {"effects": [operation(),
                          {"type": "add_resource", "target": "acting", "resource": "money", "value": -10},
                          {"type": "add_global", "name": "tension", "value": 2},
                          {"type": "add_resource", "target": {"fixed": "B"},
                           "resource": "happiness", "value": 5}]}
    first = db.snapshot()
    failed = deepcopy(bundle)
    failed["effects"].append({"type": "add_resource", "target": "acting",
                              "resource": "money", "value": -1000})
    with pytest.raises(EffectError, match="negative"):
        db.commit(lambda state: apply_effects(state, failed, EvaluationContext("A", 1)))
    assert db.snapshot() == first
    original_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk unavailable"))
    with pytest.raises(OSError):
        db.commit(lambda state: apply_effects(state, bundle, EvaluationContext("A", 1)))
    assert db.snapshot() == first
    db._store.save = original_save
    db.commit(lambda state: apply_effects(state, bundle, EvaluationContext("A", 1)))
    after = db.snapshot()
    assert after["spirits"]["spirit-x"]["active"] is False
    assert after["spirits"]["spirit-x"]["revision"] == 2
    assert after["countries"]["A"]["resources"]["money"] == 90
    assert after["countries"]["B"]["resources"]["happiness"] == 5
    assert after["global_variables"]["tension"] == 2
    db.commit(lambda state: apply_effects(state, {"effects": [operation(), operation()]},
                                          EvaluationContext("A", 1)))
    assert db.snapshot()["spirits"]["spirit-x"]["revision"] == 2
    db.commit(lambda state: apply_effects(state, {"effects": [operation(True), operation(True)]},
                                          EvaluationContext("A", 1)))
    assert db.snapshot()["spirits"]["spirit-x"]["revision"] == 3
    with pytest.raises(EffectError, match="unknown Spirit"):
        apply_effects(after, {"effects": [operation(), {"type": "activate_spirit",
                         "spirit_id": "missing"}]}, EvaluationContext("A", 1))
    assert after["spirits"]["spirit-x"]["active"] is False


def test_decision_deferred_resolution_and_trigger_effects(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    immediate = db.upsert_control_decision("A", {"number": 1, "name": "Immediate",
                                            "effects": [operation()]})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    advance(db, 1)
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is False
    db.commit(lambda state: apply_effects(state, {"effects": [operation(True)]},
                                          EvaluationContext("A", 2)))
    deferred = db.upsert_control_decision("A", {"number": 2, "name": "Deferred",
        "player_branch": {"options": [
            {"id": "yes", "label": "Yes", "effects": [operation()]},
            {"id": "no", "label": "No", "effects": []}]}})
    assert DecisionWarService(db).select_decision(country="A", number=2).status == "saved"
    advance(db, 2)
    pending = next(iter(db.snapshot()["resolutions"].values()))
    assert pending["source"]["definition"]["id"] == deferred["id"]
    db = Database(path=db.path, remote_mirror=None)
    pending = next(iter(db.snapshot()["resolutions"].values()))
    assert pending["stages"][0]["options"][0]["effects"] == [operation()]
    SpiritService(db).save(actor_user_id=10,
                           candidate=spirit(name="Edited after acceptance",
                                            description="New manual text"),
                           expected_revision=db.snapshot()["spirits"]["spirit-x"]["revision"])
    assert next(iter(db.snapshot()["resolutions"].values())) == pending
    db.register_player(11)
    db.add_player_country(11, "A")
    result = ResolutionService(db).respond(resolution_id=pending["id"], expected_revision=1,
        stage_id="choice", expected_stage_revision=1, option_id="yes", actor_user_id=11)
    assert result.status == "resolved"
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is False
    db.commit(lambda state: apply_effects(state, {"effects": [operation(True)]},
                                          EvaluationContext("A", 3)))
    source = db.upsert_control_decision("A", {"number": 3, "name": "Delayed source"})
    trigger = TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Delayed", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": source["id"]},
        "delay_moves": 2, "conditions": [],
        "action": {"kind": "effects", "effects": [operation()]}}).definition
    assert DecisionWarService(db).select_decision(country="A", number=3).status == "saved"
    advance(db, 3)
    occurrence = next(iter(db.snapshot()["trigger_occurrences"].values()))
    assert occurrence["trigger"]["id"] == trigger["id"]
    SpiritService(db).save(actor_user_id=10,
                           candidate=spirit(name="Edited again", description="Future state"),
                           expected_revision=db.snapshot()["spirits"]["spirit-x"]["revision"])
    assert next(iter(db.snapshot()["trigger_occurrences"].values())) == occurrence
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is True
    advance(db, 4)
    assert db.snapshot()["trigger_occurrences"][occurrence["id"]]["status"] == "applied"
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is False


def test_safe_deletion_and_id_lifecycle(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    assert service.delete(actor_user_id=9, spirit_id="spirit-x", expected_revision=1).status == "unauthorized"
    assert service.delete(actor_user_id=10, spirit_id="spirit-x", expected_revision=2).status == "stale_revision"
    assert service.delete(actor_user_id=10, spirit_id="spirit-x", expected_revision=1).status == "deleted"
    assert service.save(actor_user_id=10, candidate=spirit()).status == "id_reserved"
    assert db.snapshot()["retired_spirit_ids"] == ["spirit-x"]
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot()["retired_spirit_ids"] == ["spirit-x"]
    assert SpiritService(reloaded).save(actor_user_id=10, candidate=spirit()).status == "id_reserved"


@pytest.mark.parametrize("reference_kind", [
    "decision_condition", "decision_effect", "decision_branch", "decision_approval",
    "trigger_definition", "trigger_occurrence", "pending_resolution",
    "resolved_resolution", "scheduled_effect", "campaign_modifier",
])
def test_deletion_denied_for_durable_references(tmp_path, reference_kind):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    if reference_kind == "decision_condition":
        db.upsert_control_decision("A", {"number": 1, "name": "Reference",
            "conditions": [{"not": {"spirit": {"id": "spirit-x", "state": "inactive"}}}]})
    elif reference_kind == "decision_effect":
        db.upsert_control_decision("A", {"number": 1, "name": "Reference",
            "effects": [operation()]})
    elif reference_kind == "decision_branch":
        db.upsert_control_decision("A", {"number": 1, "name": "Reference",
            "player_branch": {"options": [
                {"id": "yes", "label": "Yes", "effects": [operation()]},
                {"id": "no", "label": "No", "effects": []}]}})
    elif reference_kind == "decision_approval":
        db.upsert_control_decision("A", {"number": 1, "name": "Reference",
            "approval_stages": [{"id": "approval", "kind": "admin_approval",
                                 "accept_effects": [operation()], "decline_effects": []}]})
    elif reference_kind in {"trigger_definition", "trigger_occurrence"}:
        source = db.upsert_control_decision("A", {"number": 1, "name": "Reference"})
        TriggerService(db).save(actor_user_id=10, candidate={
            "name": "Reference", "enabled": True,
            "source": {"kind": "decision_used", "country": "A", "decision_id": source["id"]},
            "delay_moves": 2, "conditions": [],
            "action": {"kind": "effects", "effects": [operation()]}})
        if reference_kind == "trigger_occurrence":
            DecisionWarService(db).select_decision(country="A", number=1)
            advance(db, 1)
            db.commit(lambda state: state["trigger_definitions"].clear())
    elif reference_kind == "scheduled_effect":
        db.commit(lambda state: state["scheduled_campaign_effects"].append({
            "id": "scheduled-x", "name": "Scheduled", "enabled": True,
            "scope": "country", "target_mode": "one", "target_countries": ["A"],
            "start_move": 1, "end_move": None, "every_moves": 1,
            "conditions": [], "resource_changes": {}, "global_changes": {},
            "effects": [operation()]}))
    elif reference_kind == "campaign_modifier":
        db.commit(lambda state: state["campaign_modifiers"].append({
            "id": "modifier-x", "name": "Conditional", "enabled": True,
            "target_mode": "one", "target_countries": ["A"],
            "modifier_key": "factory_production", "multiplier": 2,
            "conditions": [{"spirit": {"id": "spirit-x", "state": "active"}}]}))
    else:
        db.upsert_control_decision("A", {"number": 1, "name": "Reference",
            "player_branch": {"options": [
                {"id": "yes", "label": "Yes", "effects": [operation()]},
                {"id": "no", "label": "No", "effects": []}]}})
        DecisionWarService(db).select_decision(country="A", number=1)
        advance(db, 1)
        db.commit(lambda state: state["control_decisions"]["A"].clear())
        if reference_kind == "resolved_resolution":
            db.register_player(11)
            db.add_player_country(11, "A")
            db.commit(lambda state: state["global_variables"].update(move_number=2))
            pending = next(iter(db.snapshot()["resolutions"].values()))
            assert ResolutionService(db).respond(
                resolution_id=pending["id"], expected_revision=1,
                stage_id="choice", expected_stage_revision=1,
                option_id="no", actor_user_id=11).status == "resolved"
    result = service.delete(actor_user_id=10, spirit_id="spirit-x", expected_revision=1)
    assert result.status == "referenced"
    assert result.reference
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is True


def test_spirit_id_cannot_reuse_historical_reference(tmp_path):
    db, service = world(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "History",
        "conditions": [{"spirit": {"id": "spirit-x", "state": "active"}}]})
    assert service.save(actor_user_id=10, candidate=spirit()).status == "id_reserved"


def test_production_cost_and_cap_consumers_use_spirit_snapshot(tmp_path):
    db, service = world(tmp_path)
    static_modifiers = db.snapshot()["countries"]["A"]["modifiers"]
    db.commit(lambda state: state["countries"]["A"]["resources"].update(
        money=0, factories=1, divisions=30))
    service.save(actor_user_id=10, candidate=spirit(modifiers={
        "factory_production": 2, "factory_cost_multiplier": 0.5,
        "division_cap_multiplier": 2}))
    effective = resolve_effective_modifiers(db.snapshot(), "A")
    assert purchase_cost({"factories": 200}, {}, effective, "factories",
                         "factory_cost_multiplier") == 100
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=200))
    assert CountryService(db).purchase_building(
        country="A", resource="factories", base_prices={"factories": 200},
        global_modifiers={}, modifier_key="factory_cost_multiplier").cost == 100
    db.commit(lambda state: state["countries"]["A"]["resources"].update(
        money=0, factories=1))
    db.upsert_control_decision("A", {"number": 1, "name": "Deactivate",
                                      "effects": [operation()]})
    DecisionWarService(db).select_decision(country="A", number=1)
    move = MoveService(db).progress(
        caps={"divisions": {"per_resource": {"steel": 1}}}, expected_move=1)
    # The Decision deactivates the production bonus before this move's snapshot.
    assert move.state["countries"]["A"]["resources"]["money"] == 50
    assert move.state["countries"]["A"]["resources"]["divisions"] == 10
    assert move.state["spirits"]["spirit-x"]["active"] is False
    assert resolve_effective_modifiers(db.snapshot(), "A")["factory_production"] == 1
    assert db.snapshot()["countries"]["A"]["modifiers"] == static_modifiers

    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=200))
    assert CountryService(db).purchase_building(
        country="A", resource="factories", base_prices={"factories": 200},
        global_modifiers={}, modifier_key="factory_cost_multiplier").cost == 200


def test_admin_transition_races_deferred_resolution_on_current_revision(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    db.upsert_control_decision("A", {"number": 1, "name": "Deferred",
        "player_branch": {"options": [
            {"id": "yes", "label": "Yes", "effects": [operation()]},
            {"id": "no", "label": "No", "effects": []}]}})
    DecisionWarService(db).select_decision(country="A", number=1)
    advance(db, 1)
    db.register_player(11)
    db.add_player_country(11, "A")
    pending = next(iter(db.snapshot()["resolutions"].values()))
    gate = Barrier(2)

    def admin():
        gate.wait()
        return service.set_active(actor_user_id=10, spirit_id="spirit-x",
                                  active=False, expected_revision=1)

    def responder():
        gate.wait()
        return ResolutionService(db).respond(
            resolution_id=pending["id"], expected_revision=1,
            stage_id="choice", expected_stage_revision=1,
            option_id="yes", actor_user_id=11)

    with ThreadPoolExecutor(max_workers=2) as executor:
        admin_future = executor.submit(admin)
        response_future = executor.submit(responder)
        admin_result, response_result = admin_future.result(), response_future.result()
    assert admin_result.status in {"updated", "stale_revision"}
    assert response_result.status == "resolved"
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is False
    assert db.snapshot()["spirits"]["spirit-x"]["revision"] == 2


def test_deferred_resolution_rejects_mixed_spirit_bundle_atomically(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    db.upsert_control_decision("A", {"number": 1, "name": "Deferred",
        "player_branch": {"options": [
            {"id": "yes", "label": "Yes", "effects": [operation(),
                {"type": "add_resource", "target": "acting", "resource": "money", "value": -150}]},
            {"id": "no", "label": "No", "effects": []}]}})
    DecisionWarService(db).select_decision(country="A", number=1)
    advance(db, 1)
    db.register_player(11)
    db.add_player_country(11, "A")
    pending = next(iter(db.snapshot()["resolutions"].values()))
    before = db.snapshot()
    with pytest.raises(EffectError, match="negative"):
        ResolutionService(db).respond(
            resolution_id=pending["id"], expected_revision=1,
            stage_id="choice", expected_stage_revision=1,
            option_id="yes", actor_user_id=11)
    assert db.snapshot() == before


def test_delayed_trigger_rejects_mixed_spirit_bundle_atomically(tmp_path):
    db, service = world(tmp_path)
    service.save(actor_user_id=10, candidate=spirit())
    source = db.upsert_control_decision("A", {"number": 1, "name": "Source"})
    TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Delayed", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": source["id"]},
        "delay_moves": 2, "conditions": [],
        "action": {"kind": "effects", "effects": [operation(),
            {"type": "add_resource", "target": "acting", "resource": "money", "value": -150}]}})
    DecisionWarService(db).select_decision(country="A", number=1)
    advance(db, 1)
    after_source = db.snapshot()["countries"]["A"]["resources"]["money"]
    advance(db, 2)
    occurrence = next(iter(db.snapshot()["trigger_occurrences"].values()))
    assert occurrence["status"] == "failed"
    assert occurrence["result"]["reason"] == "invalid_effects"
    assert db.snapshot()["spirits"]["spirit-x"]["active"] is True
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == after_source


def test_modifier_composition_and_snapshot_consumers(tmp_path):
    db, service = world(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["modifiers"].update(
        factory_production=1.5, factory_cost_multiplier=2, division_cap_multiplier=2))
    static_modifiers = db.snapshot()["countries"]["A"]["modifiers"]
    db.commit(lambda state: state["campaign_modifiers"].append({
        "id": "campaign-x", "name": "Campaign", "enabled": True,
        "target_mode": "one", "target_countries": ["A"],
        "modifier_key": "factory_production", "multiplier": 2, "conditions": []}))
    service.save(actor_user_id=10, candidate=spirit(modifiers={
        "factory_production": 2, "factory_cost_multiplier": 0.5,
        "division_cap_multiplier": 1.5}))
    service.save(actor_user_id=10, candidate=spirit(id="spirit-y", modifiers={
        "factory_production": 3}))
    snapshot = db.snapshot()
    effective = resolve_effective_modifiers(snapshot, "A")
    assert effective["factory_production"] == 18
    assert effective["factory_cost_multiplier"] == 1
    assert effective["division_cap_multiplier"] == 3
    assert resolve_all_effective_modifiers(snapshot)["A"] == effective
    assert purchase_cost({"factories": 200}, {}, effective, "factories",
                         "factory_cost_multiplier") == 200
    assert snapshot["countries"]["A"]["modifiers"] == static_modifiers
    service.set_active(actor_user_id=10, spirit_id="spirit-x", active=False,
                       expected_revision=1)
    assert resolve_effective_modifiers(db.snapshot(), "A")["factory_production"] == 9
    assert resolve_effective_modifiers(db.snapshot(), "A")["factory_cost_multiplier"] == 2
