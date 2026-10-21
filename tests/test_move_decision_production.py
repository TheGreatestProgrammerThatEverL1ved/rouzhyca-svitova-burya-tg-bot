"""Immediate Decisions precede the country-wide production pass."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.application.moves import StaleMoveError
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import count
from bot.domain.event_facts import valid_fact
from bot.domain.moves import resolve_move


pytestmark = pytest.mark.core

BUILDINGS = [
    ("factories", "money", 50, "factory_production"),
    ("military_factories", "divisions", 10, "military_factory_production"),
    ("shipyards", "ships", 10, "shipyard_production"),
]


def _country(name, **resources):
    values = dict.fromkeys(("money", "happiness", "factories", "military_factories",
                           "shipyards", "divisions", "ships", "steel", "oil"), 0)
    values.update(resources)
    return {"name": name, "resources": values, "extra_resources": {},
            "disabled_resources": [], "modifiers": {}, "players": [], "deals": []}


def _state(order=("A", "B")):
    return {"countries": {name: _country(name) for name in order},
            "global_variables": {"move_number": 1, "tension": 0},
            "control_decisions": {}, "control_decision_choices": {}, "wars": {}}


def _select(state, country="A", **definition):
    state["control_decisions"][country] = [
        {"id": f"build-{country}", "number": 1, "name": "Build", **definition}]
    state["control_decision_choices"][country] = {"number": 1, "move": 1}


def _change(format, country, resource, value):
    if format == "resource_changes":
        assert country == "A"
        return {format: {resource: value}}
    if format == "country_resource_changes":
        return {format: {country: {resource: value}}}
    return {"effects": [{"type": format, "target": "acting" if country == "A"
                         else {"fixed": country}, "resource": resource, "value": value}]}


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
@pytest.mark.parametrize("format,target", [
    ("resource_changes", "A"), ("country_resource_changes", "B"),
    ("add_resource", "A"), ("add_resource", "B"),
    ("set_resource", "A"), ("set_resource", "B"),
])
@pytest.mark.parametrize("building,resource,yield_,modifier", BUILDINGS)
def test_immediate_building_produces_in_same_move(
    order, format, target, building, resource, yield_, modifier,
):
    state = _state(order)
    _select(state, **_change(format, target, building, 1))
    original = deepcopy(state)

    result = resolve_move(state, caps={})

    assert state == original
    assert result.state["countries"][target]["resources"][building] == 1
    assert result.state["countries"][target]["resources"][resource] == yield_
    assert result.before_resources[target][resource] == 0
    assert result.state["countries"]["B" if target == "A" else "A"]["resources"][resource] == 0
    assert result.applied_decisions["A"]["number"] == 1
    assert count(result.state, "A", 1) == 1
    assert result.state["control_decision_choices"] == {}


@pytest.mark.parametrize("format", ["country_resource_changes", "add_resource", "set_resource"])
@pytest.mark.parametrize("remaining", [0, 1])
@pytest.mark.parametrize("building,resource,yield_,modifier", BUILDINGS)
def test_foreign_building_removal_reduces_same_move_production(
    format, remaining, building, resource, yield_, modifier,
):
    state = _state(("B", "A"))
    state["countries"]["B"]["resources"][building] = 2
    _select(state, **_change(format, "B", building,
                            remaining if format == "set_resource" else remaining - 2))

    result = resolve_move(state, caps={})

    assert result.state["countries"]["B"]["resources"][building] == remaining
    assert result.state["countries"]["B"]["resources"][resource] == yield_ * remaining


@pytest.mark.parametrize("building,resource,yield_,modifier", BUILDINGS)
def test_legacy_grant_does_not_enable_disabled_building(building, resource, yield_, modifier):
    state = _state()
    state["countries"]["A"]["disabled_resources"] = [building]
    _select(state, resource_changes={building: 1})

    result = resolve_move(state, caps={})

    assert result.state["countries"]["A"]["resources"][building] == 1
    assert result.state["countries"]["A"]["resources"][resource] == 0


@pytest.mark.parametrize("capped", [False, True])
@pytest.mark.parametrize("building,resource,yield_,modifier", BUILDINGS)
def test_grant_uses_post_decision_modifiers_and_existing_caps(
    capped, building, resource, yield_, modifier,
):
    state = _state()
    state["countries"]["A"]["modifiers"][modifier] = 1.5
    state["countries"]["A"]["resources"].update(steel=yield_ * 2, oil=yield_ * 2)
    _select(state, resource_changes={building: 1, "happiness": 1})
    state["campaign_modifiers"] = [{
        "id": "bonus", "name": "Bonus", "enabled": True,
        "target_mode": "all", "target_countries": [], "modifier_key": modifier,
        "multiplier": 2, "conditions": ["happiness == 1"],
    }]
    caps = {resource: {"max": yield_ * 2}}
    if resource != "money":
        caps[resource] = {"per_resource": {"steel" if resource == "divisions" else "oil": 1}}

    result = resolve_move(state, caps=caps if capped else {})

    assert result.state["countries"]["A"]["resources"][resource] == yield_ * (2 if capped else 3)
    production = [fact for fact in result.state["event_facts"].values()
                  if fact["source"]["kind"] == "production"]
    assert len(production) == 1
    assert production[0]["payload"]["requested_delta"] == yield_ * 3
    assert production[0]["payload"]["applied_delta"] == yield_ * (2 if capped else 3)


@pytest.mark.parametrize("active_before,active_after", [(False, True), (True, False)])
@pytest.mark.parametrize("building,resource,yield_,modifier", BUILDINGS)
def test_decision_spirit_change_affects_same_move_production(
    active_before, active_after, building, resource, yield_, modifier,
):
    state = _state(("B", "A"))
    state["spirits"] = {"bonus": {
        "id": "bonus", "revision": 1, "country": "B", "name": "Production bonus",
        "description": "", "active": active_before, "modifiers": {modifier: 2},
    }}
    _select(state, country_resource_changes={"B": {building: 1}}, effects=[
        {"type": "activate_spirit" if active_after else "deactivate_spirit", "spirit_id": "bonus"},
    ])

    result = resolve_move(state, caps={})

    assert result.state["spirits"]["bonus"]["active"] is active_after
    assert result.state["countries"]["B"]["resources"][resource] == yield_ * (2 if active_after else 1)


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
def test_all_production_uses_one_snapshot_after_all_decisions(order):
    state = _state(order)
    state["countries"]["A"]["resources"]["factories"] = 1
    _select(state, "B", resource_changes={"factories": 1}, country_resource_changes={"A": {"money": 1}})
    state["campaign_modifiers"] = [{
        "id": "bonus", "name": "Bonus", "enabled": True,
        "target_mode": "all", "target_countries": [], "modifier_key": "factory_production",
        "multiplier": 2, "conditions": ["A.money == 1"],
    }]

    result = resolve_move(state, caps={})

    assert result.state["countries"]["A"]["resources"]["money"] == 101
    assert result.state["countries"]["B"]["resources"]["money"] == 100


@pytest.mark.parametrize("reason", ["local_condition", "foreign_condition", "disabled", "used", "stale"])
def test_ineligible_or_skipped_decision_grants_no_extra_production(reason):
    state = _state()
    state["countries"]["A"]["resources"]["factories"] = 1
    _select(state, resource_changes={"factories": 1})
    entry = state["control_decisions"]["A"][0]
    if reason == "local_condition":
        entry["conditions"] = ["money >= 50"]
    elif reason == "foreign_condition":
        entry["conditions"] = ["B.money >= 50"]
    elif reason == "disabled":
        entry["enabled"] = False
    elif reason == "used":
        entry.pop("id")
        state["control_decision_history"] = {"A": [1]}
    else:
        state["control_decision_choices"]["A"]["move"] = 2

    result = resolve_move(state, caps={})

    assert result.state["countries"]["A"]["resources"]["factories"] == 1
    assert result.state["countries"]["A"]["resources"]["money"] == 50
    assert result.applied_decisions == {}
    assert count(result.state, "A", 1) == (1 if reason == "used" else 0)
    assert bool(result.failed_decisions) == (reason == "foreign_condition")


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
def test_foreign_condition_cannot_use_later_production(order):
    state = _state(order)
    state["countries"]["A"]["resources"]["factories"] = 1
    _select(state, "B", conditions=["A.money >= 50"], resource_changes={"factories": 1})

    result = resolve_move(state, caps={})

    assert result.applied_decisions == {}
    assert result.failed_decisions["B"]["number"] == 1
    assert result.state["countries"]["B"]["resources"]["factories"] == 0
    assert result.state["countries"]["B"]["resources"]["money"] == 0
    assert result.state["countries"]["A"]["resources"]["money"] == 50
    assert count(result.state, "B", 1) == 0


@pytest.mark.parametrize("order", [("A", "B"), ("B", "A")])
@pytest.mark.parametrize("payer", ["A", "B"])
@pytest.mark.parametrize("typed", [False, True])
def test_immediate_payment_creates_debt_before_later_production(order, payer, typed):
    state = _state(order)
    state["countries"][payer]["resources"]["factories"] = 1
    payment = (_change("add_resource", payer, "money", -50) if typed
               else {"country_resource_changes": {payer: {"money": -50}}})
    if typed:
        payment["effects"][0]["clamp_at_zero"] = False
    _select(state, resource_changes={"factories": 1}, **payment)

    result = resolve_move(state, caps={})

    assert set(result.applied_decisions) == {"A"}
    assert not result.failed_decisions
    assert result.state["countries"][payer]["resources"]["money"] == (50 if payer == "A" else 0)
    assert result.state["countries"]["A"]["resources"]["factories"] == (2 if payer == "A" else 1)
    assert count(result.state, "A", 1) == 1
    payment_fact = next(f for f in result.state["event_facts"].values()
                        if f["source"]["kind"] == "decision_used" and f["payload"].get("resource") == "money")
    assert payment_fact["payload"]["before"] == 0
    assert payment_fact["payload"]["after"] == -50
    assert payment_fact["payload"]["applied_delta"] == -50


def _database(tmp_path):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    for name in ("B", "A"):
        db.create_country(name, _country(name))
    return db


def _select_all_buildings(db):
    db.upsert_control_decision("A", {
        "number": 1, "name": "Foreign construction",
        "country_resource_changes": {"B": {building: 1 for building, *_ in BUILDINGS}},
    })
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"


def _assert_yields(state, moves=1):
    for building, resource, yield_, _ in BUILDINGS:
        assert state["countries"]["B"]["resources"][building] == 1
        assert state["countries"]["B"]["resources"][resource] == yield_ * moves


def test_failed_save_retry_reload_and_repeated_request_do_not_duplicate_production(tmp_path):
    db = _database(tmp_path)
    _select_all_buildings(db)
    before, disk_before = db.snapshot(), db.path.read_bytes()
    real_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))

    with pytest.raises(OSError, match="disk failure"):
        MoveService(db).progress(caps={}, expected_move=1)

    assert db.snapshot() == before
    assert db.path.read_bytes() == disk_before
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    db._store.save = Mock(wraps=real_save)
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert db._store.save.call_count == 1
    committed = db.snapshot()
    disk_committed = db.path.read_bytes()
    _assert_yields(committed)
    assert result.state == committed
    assert count(committed, "A", 1) == 1
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot() == committed
    for database in (db, reloaded):
        with pytest.raises(StaleMoveError):
            MoveService(database).progress(caps={}, expected_move=1)
        assert database.snapshot() == committed
    assert db.path.read_bytes() == disk_committed


def test_concurrent_move_requests_produce_once_and_next_move_only_produces_again(tmp_path):
    db = _database(tmp_path)
    _select_all_buildings(db)

    def progress():
        try:
            MoveService(db).progress(caps={}, expected_move=1)
            return "applied"
        except StaleMoveError:
            return "stale"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: progress(), range(2))) == ["applied", "stale"]
    _assert_yields(db.snapshot())
    reloaded = Database(path=db.path, remote_mirror=None)
    MoveService(reloaded).progress(caps={}, expected_move=2)
    _assert_yields(reloaded.snapshot(), moves=2)
    assert count(reloaded.snapshot(), "A", 1) == 1


def test_decision_infrastructure_and_production_facts_keep_distinct_sources(tmp_path):
    db = _database(tmp_path)
    _select_all_buildings(db)
    result = MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    facts = list(state["event_facts"].values())
    assert len(facts) == 7
    assert all(valid_fact(fact) for fact in facts)
    use_id = result.applied_decision_uses["A"]["id"]
    for index, (building, resource, yield_, _) in enumerate(BUILDINGS):
        decision, production = facts[index], facts[index + 3]
        assert decision["source"] == {"kind": "decision_used", "id": f"{use_id}:{index}"}
        assert decision["cause_id"] == use_id
        assert decision["payload"] == {"resource": building, "pool": "regular", "before": 0,
                                       "after": 1, "requested_delta": 1, "applied_delta": 1}
        assert production["source"] == {"kind": "production", "id": f"1:B:{resource}"}
        assert production["cause_id"] == "move:1"
        assert production["payload"] == {"resource": resource, "pool": "regular", "before": 0,
                                         "after": yield_, "requested_delta": yield_, "applied_delta": yield_}
        assert decision["country"] == production["country"] == "B"
        assert decision["move"] == production["move"] == 1
    assert facts[-1]["kind"] == "move_opened" and facts[-1]["move"] == 2
    assert Database(path=db.path, remote_mirror=None).snapshot()["event_facts"] == state["event_facts"]


def test_scheduled_building_grant_waits_until_next_production_pass():
    state = _state()
    state["scheduled_campaign_effects"] = [{
        "id": "later", "name": "Later construction", "enabled": True,
        "scope": "country", "target_mode": "one", "target_countries": ["A"],
        "start_move": 1, "end_move": 1, "every_moves": 1, "conditions": [],
        "resource_changes": {"factories": 1}, "global_changes": {},
    }]

    first = resolve_move(state, caps={})
    assert first.state["countries"]["A"]["resources"]["factories"] == 1
    assert first.state["countries"]["A"]["resources"]["money"] == 0
    second = resolve_move(first.state, caps={})
    assert second.state["countries"]["A"]["resources"]["money"] == 50


def test_trigger_building_grant_waits_until_next_production_pass(tmp_path):
    db = _database(tmp_path)
    db.add_admin(10)
    decision = db.upsert_control_decision("A", {"number": 1, "name": "Source"})
    created = TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Later construction", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 1, "conditions": [], "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "factories", "value": 1},
        ]},
    })
    assert created.status == "created"
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"

    first = MoveService(db).progress(caps={}, expected_move=1)
    assert len(first.applied_triggers) == 1
    assert db.snapshot()["countries"]["A"]["resources"]["factories"] == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0
    MoveService(db).progress(caps={}, expected_move=2)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 50


def test_approval_building_grant_waits_for_approval_and_next_production_pass(tmp_path):
    db = _database(tmp_path)
    config = BotConfig(bot_token="123:test", sysadmins=[10])
    db.upsert_control_decision("A", {
        "number": 1, "name": "Approved construction", "approval_stages": [{
            "id": "approve", "kind": "admin_approval", "decline_effects": [],
            "accept_effects": [{"type": "add_resource", "target": "acting",
                                "resource": "factories", "value": 1}],
        }],
    })
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    first = MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["countries"]["A"]["resources"]["factories"] == 0
    record = db.snapshot()["resolutions"][first.created_resolution_ids[0]]
    resolved = ResolutionService(db, config=config).respond(
        resolution_id=record["id"], expected_revision=record["revision"],
        stage_id="approve", expected_stage_revision=record["stage_revision"],
        option_id="accept", actor_user_id=10,
    )
    assert resolved.status == "resolved"
    assert db.snapshot()["countries"]["A"]["resources"]["factories"] == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0
    MoveService(db).progress(caps={}, expected_move=2)
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 50
