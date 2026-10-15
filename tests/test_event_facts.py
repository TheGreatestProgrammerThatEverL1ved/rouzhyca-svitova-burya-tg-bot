"""Step 8.1 producer facts and authoritative source projections."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from bot.application.admin_resources import AdminResourceService
from bot.application.admin_globals import AdminGlobalService
from bot.application.countries import CountryService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.application.trades import TradeService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.effects import EffectError, apply_effects
from bot.domain.event_facts import source_refs, valid_fact
from bot.domain.structured_conditions import EvaluationContext
from bot.models import Trade
from bot.utils import trade_to_record


def _country(name, **values):
    resources = {"money": 100, "happiness": 50, "factories": 0,
                 "military_factories": 0, "shipyards": 0, "divisions": 0,
                 "ships": 0, "steel": 10, "oil": 0}
    resources.update(values)
    return {"name": name, "resources": resources, "extra_resources": {},
            "disabled_resources": [], "modifiers": {}, "players": [], "deals": []}


def _db(tmp_path, **values):
    db = Database(path=tmp_path / "facts.json", remote_mirror=None)
    db.create_country("A", _country("A", **values))
    db.create_country("B", _country("B"))
    return db


def _facts(db, kind=None):
    facts = list(db.snapshot()["event_facts"].values())
    return [fact for fact in facts if kind is None or fact["kind"] == kind]


def test_import_cutover_and_reload_do_not_replay_facts(tmp_path):
    db = _db(tmp_path)
    assert _facts(db) == []
    assert db.snapshot()["event_fact_coverage"]["status"] == "complete_from_start"
    legacy = db.snapshot()
    legacy.pop("event_facts")
    legacy.pop("event_fact_coverage")
    legacy["sequence"].pop("event_fact_id")
    db.replace_data(legacy)
    state = db.snapshot()
    assert state["event_facts"] == {}
    assert state["event_fact_coverage"] == {
        "status": "incomplete_before_cutover", "cutover_move": 1, "cutover_sequence": 0,
    }
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
    AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=4)
    after = db.snapshot()
    assert len(after["event_facts"]) == 1
    assert Database(path=db.path, remote_mirror=None).snapshot() == after
    db.replace_data(after, event_mode="recovery")
    imported = db.snapshot()
    assert imported["event_facts"] == after["event_facts"]
    assert imported["event_fact_coverage"]["cutover_sequence"] == 1
    assert Database(path=db.path, remote_mirror=None).snapshot() == imported


def test_malformed_fact_import_is_rejected_without_replacing_state(tmp_path):
    db = _db(tmp_path)
    AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=1)
    before = db.snapshot()
    broken = deepcopy(before)
    broken["event_facts"]["event:1"]["payload"]["applied_delta"] = 100
    with pytest.raises(ValueError, match="invalid event facts"):
        db.replace_data(broken)
    assert db.snapshot() == before


def test_cap_normalization_is_recovery_cutover_not_gameplay_fact(tmp_path):
    db = _db(tmp_path, happiness=150)
    AdminResourceService(db).enforce_new_caps({"happiness": {"max": 100}})
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["happiness"] == 100
    assert state["event_facts"] == {}
    assert state["event_fact_coverage"]["status"] == "incomplete_before_cutover"


def test_extra_resource_repair_does_not_invent_prior_balance(tmp_path):
    db = _db(tmp_path)
    db.commit(lambda state: state["countries"]["A"].update(
        extra_resources={"broken": "invalid", "gems": 2}))
    AdminResourceService(db).set_extra_resources(country="A", updates=[("broken", 3)])
    state = db.snapshot()
    assert state["countries"]["A"]["extra_resources"] == {"broken": 3, "gems": 2}
    assert state["event_facts"] == {}
    assert state["event_fact_coverage"]["status"] == "incomplete_before_cutover"


def test_building_deal_admin_and_recovery_boundaries(tmp_path):
    db = _db(tmp_path, happiness=95)
    db.set_resource_cap("happiness", {"max": 100})
    countries = CountryService(db)
    assert countries.purchase_building(country="A", resource="factories",
                                       base_prices={"factories": 30},
                                       global_modifiers={}, modifier_key=None).status == "success"
    construction = _facts(db, "construction_completed")
    assert len(construction) == 1
    assert construction[0]["payload"] == {"resource": "factories", "quantity": 1}
    assert construction[0]["source"]["kind"] == "building_purchase"
    before = db.snapshot()
    assert countries.purchase_building(country="A", resource="factories",
                                       base_prices={"factories": 1000},
                                       global_modifiers={}, modifier_key=None).status == "insufficient"
    assert db.snapshot() == before

    db.commit(lambda state: state["countries"]["A"]["deals"].append({
        "id": "bundle", "label": "Bundle", "inputs": {"money": 5},
        "outputs": {"oil": 3}, "max_per_move": 3,
    }))
    assert countries.purchase_deal(country="A", deal_id="bundle", quantity=2, move=1).status == "success"
    assert len(_facts(db, "construction_completed")) == 1
    deal_facts = [fact for fact in _facts(db, "resource_changed")
                  if fact["source"]["kind"] == "deal_purchase"]
    assert {(fact["payload"]["resource"], fact["payload"]["requested_delta"])
            for fact in deal_facts} == {("money", -10), ("oil", 6)}
    assert len({fact["cause_id"] for fact in deal_facts}) == 1

    admin = AdminResourceService(db)
    admin.adjust_single(country="A", resource="happiness", delta=20, caps={"happiness": {"max": 100}})
    happiness = [fact for fact in _facts(db, "resource_changed")
                 if fact["payload"]["resource"] == "happiness"]
    assert happiness[-1]["payload"] == {"resource": "happiness", "pool": "regular",
                                        "before": 95, "after": 100,
                                        "requested_delta": 20, "applied_delta": 5}
    admin.adjust_single(country="A", resource="happiness", delta=1, caps={"happiness": {"max": 100}})
    assert _facts(db, "resource_changed")[-1]["payload"]["applied_delta"] == 0
    prior = len(_facts(db))
    admin.adjust_single(country="A", resource="factories", delta=2)
    assert len(_facts(db, "construction_completed")) == 1
    admin.adjust_single(country="A", resource="happiness", delta=-10, gameplay=False)
    assert len(_facts(db)) == prior + 1
    coverage = db.snapshot()["event_fact_coverage"]
    assert coverage["status"] == "incomplete_before_cutover"
    assert coverage["cutover_sequence"] == db.snapshot()["sequence"]["event_fact_id"]


def test_construction_batch_is_one_quantity_fact_and_failure_has_none(tmp_path):
    db = _db(tmp_path)
    service = CountryService(db)
    result = service.purchase_building(country="A", resource="shipyards", quantity=4,
                                       base_prices={"shipyards": 10},
                                       global_modifiers={}, modifier_key=None)
    assert (result.status, result.quantity, result.cost) == ("success", 4, 40)
    construction = _facts(db, "construction_completed")
    assert len(construction) == 1
    assert construction[0]["payload"] == {"resource": "shipyards", "quantity": 4}
    source_facts = [fact for fact in _facts(db, "resource_changed")
                    if fact["cause_id"] == construction[0]["cause_id"]]
    assert {(fact["payload"]["resource"], fact["payload"]["applied_delta"])
            for fact in source_facts} == {("money", -40), ("shipyards", 4)}
    before = db.snapshot()
    assert service.purchase_building(country="A", resource="shipyards", quantity=7,
                                     base_prices={"shipyards": 10},
                                     global_modifiers={}, modifier_key=None).status == "insufficient"
    assert db.snapshot() == before


def test_effect_bundle_requested_applied_causes_and_rollback(tmp_path):
    db = _db(tmp_path)
    definition = {"effects": [
        {"type": "add_resource", "target": "acting", "resource": "happiness", "value": 8},
        {"type": "add_resource", "target": {"fixed": "B"}, "resource": "money", "value": -3},
    ]}
    db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1),
                                          source_kind="test_effect", source_id="bundle-1",
                                          cause_id="decision-use-1"))
    facts = _facts(db, "resource_changed")
    assert len(facts) == 2
    assert {fact["country"] for fact in facts} == {"A", "B"}
    assert {fact["cause_id"] for fact in facts} == {"decision-use-1"}
    assert {fact["source"]["id"] for fact in facts} == {"bundle-1:0", "bundle-1:1"}
    before = db.snapshot()
    broken = {"effects": [*definition["effects"],
                          {"type": "add_resource", "target": "acting", "resource": "money", "value": -999}]}
    with pytest.raises(EffectError):
        db.commit(lambda state: apply_effects(state, broken, EvaluationContext("A", 1),
                                              source_kind="test_effect", source_id="broken",
                                              cause_id="broken"))
    assert db.snapshot() == before


def test_move_production_decision_scheduled_and_cap_are_source_specific(tmp_path):
    db = _db(tmp_path, happiness=95, factories=1)
    db.set_resource_cap("happiness", {"max": 100})
    decision = db.upsert_control_decision("A", {"number": 1, "name": "Raise morale",
                                                    "resource_changes": {"happiness": 20}})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    db.create_scheduled_effect({"id": "ignored", "name": "Scheduled steel", "enabled": True,
                                "scope": "country", "target_mode": "one",
                                "target_countries": ["A"], "start_move": 1, "end_move": None,
                                "every_moves": 1, "conditions": [],
                                "resource_changes": {"steel": 2}, "global_changes": {}})
    MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    assert len(_facts(db, "move_opened")) == 1
    assert _facts(db, "move_opened")[0]["move"] == 2
    resource_facts = _facts(db, "resource_changed")
    assert any(fact["source"]["kind"] == "production" and
               fact["payload"]["resource"] == "money" and fact["payload"]["applied_delta"] == 50
               for fact in resource_facts)
    happiness = [fact for fact in resource_facts if fact["payload"]["resource"] == "happiness"]
    assert len(happiness) == 1
    assert happiness[0]["payload"]["requested_delta"] == 20
    assert happiness[0]["payload"]["applied_delta"] == 5
    assert happiness[0]["source"]["kind"] == "decision_used"
    assert happiness[0]["source"]["id"].startswith(state["control_decision_history"]["uses"][0]["id"])
    assert any(fact["source"]["kind"] == "scheduled_effect" and
               fact["payload"]["resource"] == "steel" for fact in resource_facts)
    assert len(list(source_refs(state, kind="decision_used"))) == 1
    assert state["control_decision_history"]["uses"][0]["definition_id"] == decision["id"]
    assert Database(path=db.path, remote_mirror=None).snapshot()["event_facts"] == state["event_facts"]


def test_deferred_cap_retains_requested_deltas_for_distinct_effects(tmp_path):
    db = _db(tmp_path, happiness=95)
    db.set_resource_cap("happiness", {"max": 100})
    db.upsert_control_decision("A", {"number": 1, "name": "Two gains", "effects": [
        {"type": "add_resource", "target": "acting", "resource": "happiness", "value": 5},
        {"type": "add_resource", "target": "acting", "resource": "happiness", "value": 5},
    ]})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    changes = [fact["payload"] for fact in _facts(db, "resource_changed")
               if fact["payload"]["resource"] == "happiness"]
    assert [item["requested_delta"] for item in changes] == [5, 5]
    assert [item["applied_delta"] for item in changes] == [5, 0]
    assert [(item["before"], item["after"]) for item in changes] == [(95, 100), (100, 100)]
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 100


def test_trade_war_world_war_and_wt_reuse_authoritative_records(tmp_path):
    db = _db(tmp_path)
    db.add_admin(7)
    assert WtRuleService(db).set_world_war(actor_user_id=7, expected=0, value=1) == "updated"
    assert WtRuleService(db).set_world_war(actor_user_id=7, expected=0, value=1) == "stale"
    assert len(_facts(db, "world_war_changed")) == 1
    war = DecisionWarService(db).start_war("A", "B")
    assert len(list(source_refs(db.snapshot(), kind="war_started"))) == 1
    trade = Trade("peace-1", "A", "B", {"money": 2}, {},
                  {"A": {1: True}, "B": {2: True}}, 1.0, 100.0, trade_type="peace")
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    assert TradeService(db, clock=lambda: 12.5).execute(trade, caps={}).status == "success"
    state = db.snapshot()
    assert state["wars"][war["id"]]["ended_at"] == 12.5
    assert len(list(source_refs(state, kind="war_ended"))) == 1
    assert len(list(source_refs(state, kind="trade_completed"))) == 1
    assert len(state["completed_trades"]) == 1
    assert not any(fact["kind"] in {"trade_completed", "war_started", "war_ended"}
                   for fact in state["event_facts"].values())
    transfer = [fact for fact in _facts(db, "resource_changed")
                if fact["source"]["kind"] == "completed_trade"]
    assert {fact["country"] for fact in transfer} == {"A", "B"}
    assert all(fact["cause_id"] == "peace-1" for fact in transfer)
    db.update_global({"tension": 50}, cause_id="admin-wt-1")
    state = db.snapshot()
    assert len(list(source_refs(state, kind="wt_threshold_fired"))) == 2
    wt_facts = [fact for fact in _facts(db, "resource_changed")
                if fact["source"]["kind"] == "wt_threshold"]
    assert wt_facts and all(fact["cause_id"] == "admin-wt-1" for fact in wt_facts)
    restored = Database(path=db.path, remote_mirror=None).snapshot()
    assert list(source_refs(restored)) == list(source_refs(state))


def test_admin_global_edit_carries_cause_into_wt_resource_facts(tmp_path):
    db = _db(tmp_path)
    AdminGlobalService(db).set_value("tension", 50, actor_id=7)
    facts = [fact for fact in _facts(db, "resource_changed")
             if fact["source"]["kind"] == "wt_threshold"]
    assert facts
    assert len({fact["cause_id"] for fact in facts}) == 1
    assert facts[0]["cause_id"].startswith("admin_global:7:")
    assert {fact["related_id"] for fact in facts} == {"25", "50"}


def test_due_trigger_and_approval_effects_record_occurrence_causes(tmp_path):
    db = _db(tmp_path)
    db.add_admin(7)
    db.register_player(11)
    db.add_player_country(11, "A")
    decision = db.upsert_control_decision("A", {"number": 1, "name": "Source"})
    trigger = TriggerService(db).save(actor_user_id=7, candidate={
        "name": "Follow-up", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 1, "conditions": [],
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 4},
        ]},
    })
    assert trigger.status == "created"
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    occurrence = next(iter(state["trigger_occurrences"].values()))
    assert occurrence["status"] == "applied"
    trigger_facts = [fact for fact in _facts(db, "resource_changed")
                     if fact["source"]["kind"] == "trigger_occurrence"]
    assert len(trigger_facts) == 1
    assert trigger_facts[0]["cause_id"] == occurrence["id"]
    assert trigger_facts[0]["move"] == 2

    service = ResolutionService(db, config=BotConfig(bot_token="token"), clock=lambda: 12.0)
    created = service.create(
        source_kind="decision", source_id=decision["id"], source_country="A",
        source_use_id=state["control_decision_history"]["uses"][0]["id"],
        source_move=1, available_move=2,
        source_definition={"id": decision["id"], "description": "Source"},
        title={"en": "Approval", "uk": "Схвалення"},
        description={"en": "Approve", "uk": "Схвалити"},
        stages=[{"id": "approval", "kind": "country_approval",
                 "scope": {"kind": "country", "country": "A"},
                 "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                              "result": "success", "effects": [
                                  {"type": "add_resource", "target": "acting",
                                   "resource": "happiness", "value": 3}]},
                             {"id": "no", "label": {"en": "No", "uk": "Ні"},
                              "result": "failure", "effects": []}]}],
    ).resolution
    result = service.respond(resolution_id=created["id"], expected_revision=created["revision"],
                             stage_id="approval", expected_stage_revision=created["stage_revision"],
                             option_id="yes", actor_user_id=11)
    assert result.status == "resolved"
    approval = [fact for fact in _facts(db, "resource_changed")
                if fact["source"]["kind"] == "resolution"]
    assert len(approval) == 1 and approval[0]["cause_id"] == created["id"]


def test_spirit_transitions_concurrency_and_save_failure(tmp_path, monkeypatch):
    db = _db(tmp_path, happiness=95)
    db.add_admin(7)
    spirit = SpiritService(db)
    candidate = {"id": "s", "country": "A", "name": "Spirit", "description": "Text",
                 "active": False, "modifiers": {}}
    assert spirit.save(actor_user_id=7, candidate=candidate).status == "created"
    assert _facts(db, "spirit_changed") == []
    assert spirit.set_active(actor_user_id=7, spirit_id="s", active=True,
                             expected_revision=1).status == "updated"
    assert spirit.set_active(actor_user_id=7, spirit_id="s", active=True,
                             expected_revision=2).status == "unchanged"
    assert len(_facts(db, "spirit_changed")) == 1
    assert _facts(db, "spirit_changed")[0]["related_id"] == "s"
    db.commit(lambda state: apply_effects(
        state, {"effects": [{"type": "deactivate_spirit", "spirit_id": "s"}]},
        EvaluationContext("A", 1), source_kind="decision_used",
        source_id="use-spirit", cause_id="use-spirit"))
    assert [fact["payload"]["active"] for fact in _facts(db, "spirit_changed")] == [True, False]
    assert _facts(db, "spirit_changed")[-1]["source"]["kind"] == "decision_used"
    admin = AdminResourceService(db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: admin.adjust_single(country="A", resource="happiness", delta=5,
                                                    caps={"happiness": {"max": 100}}), range(2)))
    happiness = [fact for fact in _facts(db, "resource_changed")
                 if fact["payload"]["resource"] == "happiness"]
    assert len(happiness) == 2
    assert sorted(fact["payload"]["applied_delta"] for fact in happiness) == [0, 5]
    assert len({fact["id"] for fact in happiness}) == 2
    before = deepcopy(db.snapshot())
    monkeypatch.setattr(db._store, "save", lambda _: (_ for _ in ()).throw(OSError("transport failed")))
    with pytest.raises(OSError, match="transport failed"):
        admin.adjust_single(country="A", resource="happiness", delta=-3)
    assert db.snapshot() == before
    assert all(valid_fact(fact) for fact in before["event_facts"].values())
