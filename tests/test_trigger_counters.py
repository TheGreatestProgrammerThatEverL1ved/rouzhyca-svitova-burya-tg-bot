"""Forward-only Trigger counters over authoritative committed sources."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application.admin_resources import AdminResourceService
from bot.application.countries import CountryService
from bot.application.moves import MoveService
from bot.application.trades import TradeService
from bot.application.triggers import TriggerService
from bot.database import Database
from bot.domain.effects import apply_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.triggers import TriggerError, normalize_source
from bot.models import Trade
from bot.telegram.trades import broadcast_standard_trades
from bot.utils import trade_to_record


def world(tmp_path, happiness=0):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    for name in ("A", "B", "C"):
        db.create_country(name, {"resources": {"money": 1000, "happiness": happiness,
                                               "factories": 0, "military_factories": 0,
                                               "shipyards": 0, "divisions": 0, "ships": 0},
                                 "extra_resources": {}, "disabled_resources": [],
                                 "modifiers": {}, "players": [], "deals": []})
    db.add_admin(10)
    return db


def counter(db, source, reward="money", value=1, id=None):
    return TriggerService(db).save(actor_user_id=10, candidate={
        **({"id": id} if id else {}), "name": "Counter", "enabled": True,
        "source": source, "conditions": [], "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": reward, "value": value}]},
    }).definition


def resource_source(**changes):
    return {"kind": "resource_gain", "country": "A", "resource": "happiness",
            "pool": "regular", "source_kinds": ["admin_resource"],
            "threshold": 10, "accumulation": "positive_applied_per_move",
            "repeat": "each_threshold", **changes}


def occurrences(db, definition):
    return [item for item in db.snapshot()["trigger_occurrences"].values()
            if item["trigger"]["id"] == definition["id"]]


@pytest.mark.parametrize("deltas,moves,expected", [
    ([5, 5], [], 1), ([5, 5], [1], 0), ([20], [], 2),
    ([15, -10, 5], [], 2), ([20, -20], [], 2),
    ([9], [], 0), ([9, 1], [], 1),
])
def test_positive_applied_happiness_per_move(tmp_path, deltas, moves, expected):
    db = world(tmp_path)
    definition = counter(db, resource_source())
    admin = AdminResourceService(db)
    for index, delta in enumerate(deltas):
        if index in moves:
            MoveService(db).progress(caps={}, expected_move=index)
        admin.adjust_single(country="A", resource="happiness", delta=delta)
    assert len(occurrences(db, definition)) == expected
    assert all(item["status"] == "applied" for item in occurrences(db, definition))
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["total"] == expected


def test_capped_gain_and_move_boundary_discards_remainder(tmp_path):
    db = world(tmp_path, happiness=95)
    definition = counter(db, resource_source())
    admin = AdminResourceService(db)
    admin.adjust_single(country="A", resource="happiness", delta=10,
                        caps={"happiness": {"max": 100}})
    first = list(db.snapshot()["event_facts"].values())[-1]
    assert (first["payload"]["requested_delta"], first["payload"]["applied_delta"]) == (10, 5)
    assert len(occurrences(db, definition)) == 0
    MoveService(db).progress(caps={"happiness": {"max": 100}}, expected_move=1)
    progress = db.snapshot()["trigger_counter_progress"][definition["id"]]
    assert (progress["move"], progress["remainder"]) == (2, 0)
    admin.adjust_single(country="A", resource="happiness", delta=-10)
    admin.adjust_single(country="A", resource="happiness", delta=5)
    assert len(occurrences(db, definition)) == 0
    admin.adjust_single(country="A", resource="happiness", delta=10,
                        caps={"happiness": {"max": 100}})
    assert len(occurrences(db, definition)) == 1
    admin.adjust_single(country="A", resource="happiness", delta=5,
                        caps={"happiness": {"max": 100}})
    assert len(occurrences(db, definition)) == 1


def test_requested_policy_uses_requested_delta_and_preserves_applied_policy(tmp_path):
    db = world(tmp_path, happiness=95)
    requested = counter(db, resource_source(accumulation="positive_requested_per_move"))
    applied = counter(db, resource_source())
    admin = AdminResourceService(db)
    admin.adjust_single(country="A", resource="happiness", delta=20,
                        caps={"happiness": {"max": 100}})
    fact = next(item for item in db.snapshot()["event_facts"].values()
                if item["kind"] == "resource_changed" and item["payload"]["resource"] == "happiness")
    assert (fact["payload"]["requested_delta"], fact["payload"]["applied_delta"]) == (20, 5)
    assert len(occurrences(db, requested)) == 2
    assert len(occurrences(db, applied)) == 0
    assert db.snapshot()["trigger_counter_progress"][requested["id"]]["remainder"] == 0
    assert db.snapshot()["trigger_counter_progress"][applied["id"]]["remainder"] == 5
    admin.adjust_single(country="A", resource="happiness", delta=10,
                        caps={"happiness": {"max": 100}})
    capped_fact = [item for item in db.snapshot()["event_facts"].values()
                   if item["kind"] == "resource_changed"
                   and item["payload"]["resource"] == "happiness"][-1]
    assert (capped_fact["payload"]["requested_delta"],
            capped_fact["payload"]["applied_delta"]) == (10, 0)
    assert len(occurrences(db, requested)) == 3
    assert len(occurrences(db, applied)) == 0
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["trigger_definitions"][applied["id"]]["source"]["accumulation"] == "positive_applied_per_move"
    assert len(occurrences(db, requested)) == 3
    assert len(occurrences(db, applied)) == 0


def test_requested_policy_keeps_positive_remainder_across_negative_within_move_only(tmp_path):
    db = world(tmp_path)
    definition = counter(db, resource_source(accumulation="positive_requested_per_move"))
    admin = AdminResourceService(db)
    admin.adjust_single(country="A", resource="happiness", delta=5)
    admin.adjust_single(country="A", resource="happiness", delta=-5)
    admin.adjust_single(country="A", resource="happiness", delta=5)
    assert len(occurrences(db, definition)) == 1
    admin.adjust_single(country="A", resource="happiness", delta=5)
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["remainder"] == 5
    MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["remainder"] == 0
    admin.adjust_single(country="A", resource="happiness", delta=5)
    assert len(occurrences(db, definition)) == 1
    db = Database(path=db.path, remote_mirror=None)
    assert len(occurrences(db, definition)) == 1


def test_resource_country_resource_and_source_filters(tmp_path):
    db = world(tmp_path)
    definition = counter(db, resource_source())
    admin = AdminResourceService(db)
    admin.adjust_single(country="B", resource="happiness", delta=20)
    admin.adjust_single(country="A", resource="money", delta=20)
    db.commit(lambda state: apply_effects(
        state, {"effects": [{"type": "add_resource", "target": "acting",
                             "resource": "happiness", "value": 20}]},
        EvaluationContext("A", 1), source_kind="resolution", source_id="other-source",
        cause_id="other-source"))
    assert occurrences(db, definition) == []
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["total"] == 0


def test_construction_batches_types_and_exclusions(tmp_path):
    db = world(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(factories=3))
    one = counter(db, {"kind": "construction_count", "country": "A",
                       "types": ["factories", "military_factories", "shipyards"],
                       "threshold": 1, "repeat": "each_threshold"})
    two = counter(db, {"kind": "construction_count", "country": "A",
                       "types": ["factories", "military_factories", "shipyards"],
                       "threshold": 2, "repeat": "each_threshold"})
    service = CountryService(db)
    for resource, quantity in (("factories", 1), ("military_factories", 1), ("shipyards", 4)):
        assert service.purchase_building(country="A", resource=resource, quantity=quantity,
                                         base_prices={resource: 10}, global_modifiers={},
                                         modifier_key=None).status == "success"
    assert (len(occurrences(db, one)), len(occurrences(db, two))) == (6, 3)
    before = deepcopy(db.snapshot()["trigger_counter_progress"])
    assert service.purchase_building(country="A", resource="shipyards", quantity=1000,
                                     base_prices={"shipyards": 10}, global_modifiers={},
                                     modifier_key=None).status == "insufficient"
    AdminResourceService(db).adjust_single(country="A", resource="factories", delta=3)
    AdminResourceService(db).adjust_single(country="A", resource="factories", delta=-1)
    db.commit(lambda state: state["countries"]["A"]["deals"].append({
        "id": "deal-factories", "label": "Factories", "inputs": {"money": 10},
        "outputs": {"factories": 1}, "max_per_move": 0,
    }))
    assert CountryService(db).purchase_deal(country="A", deal_id="deal-factories",
                                            quantity=2, move=1).status == "success"
    assert db.snapshot()["trigger_counter_progress"] == before


def execute_trade(db, number, kind="silent", target="B"):
    trade = Trade(str(number), "A", target, {"money": 2}, {},
                  {"A": {1: True}, target: {2: True}}, 1.0, 100.0, trade_type=kind)
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    return TradeService(db, clock=lambda: 12.5).execute(trade, caps={})


def test_completed_trade_type_counterparty_cutover_reload_and_retry(tmp_path):
    db = world(tmp_path)
    assert execute_trade(db, "old").status == "success"
    definition = counter(db, {"kind": "completed_trade_count", "country": "A",
                              "types": ["standard", "silent", "peace"],
                              "counterparty": "B", "threshold": 2,
                              "repeat": "each_threshold"})
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["cutover_trade_sequence"] == 1
    for number, kind, target in ((1, "standard", "B"), (2, "peace", "C"),
                                 (3, "silent", "B"), (4, "peace", "B")):
        assert execute_trade(db, number, kind, target).status == "success"
    assert len(occurrences(db, definition)) == 1
    progress = deepcopy(db.snapshot()["trigger_counter_progress"])
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["trigger_counter_progress"] == progress
    db.commit(lambda state: state["settings"].update(pending_trade_broadcasts=[]))
    assert len(occurrences(db, definition)) == 1
    assert execute_trade(db, 5, "standard").status == "success"
    assert len(occurrences(db, definition)) == 2


def test_completed_trade_type_and_both_participant_filters(tmp_path):
    db = world(tmp_path)
    definitions = {
        kind: counter(db, {"kind": "completed_trade_count", "country": "A",
                           "types": [kind], "counterparty": "B",
                           "threshold": 1, "repeat": "each_threshold"})
        for kind in ("standard", "silent", "peace")
    }
    receiving = counter(db, {"kind": "completed_trade_count", "country": "B",
                             "types": ["standard", "silent", "peace"],
                             "counterparty": "A", "threshold": 3,
                             "repeat": "each_threshold"})
    assert execute_trade(db, 1, "standard", "B").status == "success"
    assert execute_trade(db, 2, "silent", "B").status == "success"
    assert execute_trade(db, 3, "peace", "B").status == "success"
    assert execute_trade(db, 4, "peace", "C").status == "success"
    assert {kind: len(occurrences(db, definition)) for kind, definition in definitions.items()} == {
        "standard": 1, "silent": 1, "peace": 1}
    assert len(occurrences(db, receiving)) == 1


@pytest.mark.anyio("asyncio")
async def test_public_broadcast_retry_does_not_advance_trade_counter(tmp_path):
    db = world(tmp_path)
    definition = counter(db, {"kind": "completed_trade_count", "country": "A",
                              "types": ["standard"], "threshold": 1,
                              "repeat": "each_threshold"})
    assert execute_trade(db, 1, "standard").status == "success"
    before = deepcopy(db.snapshot()["trigger_counter_progress"])
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "db": db, "resource_emojis": {}}), bot=SimpleNamespace(send_message=AsyncMock()))
    await broadcast_standard_trades(context, db, db.snapshot())
    await broadcast_standard_trades(context, db, db.snapshot())
    assert db.snapshot()["trigger_counter_progress"] == before
    assert len(occurrences(db, definition)) == 1


def test_incomplete_legacy_coverage_starts_at_explicit_cutover(tmp_path):
    db = world(tmp_path)
    assert execute_trade(db, "old").status == "success"
    legacy = db.snapshot()
    legacy.pop("event_facts")
    legacy.pop("event_fact_coverage")
    legacy.pop("completed_trades")
    legacy.pop("completed_trade_coverage")
    legacy["sequence"].pop("event_fact_id")
    legacy["sequence"].pop("trade_completion_id")
    db.replace_data(legacy)
    resource = counter(db, resource_source())
    trade = counter(db, {"kind": "completed_trade_count", "country": "A",
                         "types": ["silent"], "threshold": 1, "repeat": "each_threshold"})
    state = db.snapshot()
    for definition in (resource, trade):
        progress = state["trigger_counter_progress"][definition["id"]]
        assert progress["event_coverage"] == progress["trade_coverage"] == "incomplete_before_cutover"
        assert progress["total"] == 0
    assert occurrences(db, trade) == []
    assert execute_trade(db, "new").status == "success"
    assert len(occurrences(db, trade)) == 1


def test_reload_between_facts_and_edit_only_affects_future_crossings(tmp_path):
    db = world(tmp_path)
    definition = counter(db, resource_source())
    AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=5)
    db = Database(path=db.path, remote_mirror=None)
    edited = TriggerService(db).save(actor_user_id=10, candidate={
        **definition, "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 3}]},
    }, expected_revision=1).definition
    AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=5)
    accepted = deepcopy(occurrences(db, edited)[0])
    assert accepted["trigger"]["revision"] == 2
    assert accepted["action"]["effects"][0]["value"] == 3
    assert db.snapshot()["trigger_counter_progress"][edited["id"]]["remainder"] == 0
    changed = TriggerService(db).save(actor_user_id=10, candidate={
        **edited, "source": resource_source(threshold=20)}, expected_revision=2).definition
    assert db.snapshot()["trigger_counter_progress"][changed["id"]]["total"] == 0
    assert occurrences(db, changed)[0] == accepted


def test_recovery_cutover_discards_partial_gain_without_repeating_rewards(tmp_path):
    db = world(tmp_path)
    definition = counter(db, resource_source())
    admin = AdminResourceService(db)
    admin.adjust_single(country="A", resource="happiness", delta=15)
    assert len(occurrences(db, definition)) == 1
    admin.adjust_single(country="A", resource="happiness", delta=1, gameplay=False)
    progress = db.snapshot()["trigger_counter_progress"][definition["id"]]
    assert (progress["total"], progress["remainder"], progress["event_coverage"]) == (
        1, 0, "incomplete_before_cutover")
    admin.adjust_single(country="A", resource="happiness", delta=5)
    assert len(occurrences(db, definition)) == 1
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["remainder"] == 5


def test_reward_facts_feed_other_counter_and_self_cycle_rolls_back(tmp_path):
    db = world(tmp_path)
    first = counter(db, resource_source(), id="first")
    second = counter(db, resource_source(resource="money", threshold=1,
                                         source_kinds=["trigger_occurrence"]),
                     reward="happiness", id="second")
    AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=10)
    assert (len(occurrences(db, first)), len(occurrences(db, second))) == (1, 1)
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 11
    cyclic = counter(db, resource_source(source_kinds=["admin_resource", "trigger_occurrence"]),
                     reward="happiness", value=10, id="cyclic")
    before = db.snapshot()
    with pytest.raises(TriggerError, match="cycle"):
        AdminResourceService(db).adjust_single(country="A", resource="happiness", delta=10)
    assert db.snapshot() == before
    assert occurrences(db, cyclic) == []


def test_move_trigger_gain_is_capped_before_counter_dispatch(tmp_path):
    db = world(tmp_path, happiness=95)
    db.set_resource_cap("happiness", {"max": 100})
    counter_definition = counter(db, resource_source(source_kinds=["trigger_occurrence"]))
    TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Opening gain", "enabled": True,
        "source": {"kind": "opening_move", "country": "A", "move": 2},
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "happiness", "value": 10}]},
    })
    MoveService(db).progress(caps={}, expected_move=1)
    assert len(occurrences(db, counter_definition)) == 0
    facts = [item for item in db.snapshot()["event_facts"].values()
             if item["kind"] == "resource_changed" and item["source"]["kind"] == "trigger_occurrence"]
    assert len(facts) == 1
    assert (facts[0]["payload"]["requested_delta"], facts[0]["payload"]["applied_delta"]) == (10, 5)


def test_repeat_once_awards_only_first_crossing(tmp_path):
    db = world(tmp_path)
    definition = counter(db, resource_source(repeat="once"))
    admin = AdminResourceService(db)
    admin.adjust_single(country="A", resource="happiness", delta=20)
    admin.adjust_single(country="A", resource="happiness", delta=10)
    assert len(occurrences(db, definition)) == 1
    assert db.snapshot()["trigger_counter_progress"][definition["id"]]["total"] == 3


def test_concurrent_gains_and_rollback_are_atomic(tmp_path, monkeypatch):
    db = world(tmp_path)
    definition = counter(db, resource_source())
    admin = AdminResourceService(db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: admin.adjust_single(country="A", resource="happiness", delta=5), range(2)))
    assert len(occurrences(db, definition)) == 1
    before = db.snapshot()
    monkeypatch.setattr(db._store, "save", lambda _: (_ for _ in ()).throw(OSError("save failed")))
    with pytest.raises(OSError, match="save failed"):
        admin.adjust_single(country="A", resource="happiness", delta=10)
    assert db.snapshot() == before


def test_invalid_counter_source_and_wrong_role_or_stale_edit(tmp_path):
    db = world(tmp_path)
    for invalid in ({"accumulation": "net"}, {"pool": []}, {"repeat": {}},
                    {"source_kinds": ["unknown"]}, {"threshold": 0},
                    {"pool": "cap_exempt"}):
        with pytest.raises(TriggerError):
            normalize_source({**resource_source(), **invalid})
    service = TriggerService(db)
    candidate = {"name": "Counter", "enabled": True, "source": resource_source(),
                 "action": {"kind": "effects", "effects": [{"type": "add_resource",
                         "target": "acting", "resource": "money", "value": 1}]}}
    assert service.save(actor_user_id=11, candidate=candidate).status == "unauthorized"
    definition = service.save(actor_user_id=10, candidate=candidate).definition
    assert service.save(actor_user_id=10, candidate={**definition, "name": "Stale"},
                        expected_revision=0).status == "stale_revision"


def test_construction_type_and_country_filter_keeps_remainder_across_moves_and_restart(tmp_path):
    db = world(tmp_path)
    db.commit(lambda state: state['countries']['A']['resources'].update(factories=3))
    definition = counter(db, {'kind': 'construction_count', 'country': 'A',
        'types': ['factories'], 'threshold': 2, 'repeat': 'each_threshold'})

    def purchase(country, resource, quantity):
        result = CountryService(db).purchase_building(country=country, resource=resource,
            quantity=quantity, base_prices={resource: 10}, global_modifiers={}, modifier_key=None)
        assert result.status == 'success'

    purchase('A', 'military_factories', 2)
    purchase('A', 'shipyards', 2)
    purchase('B', 'factories', 2)
    assert occurrences(db, definition) == []
    assert db.snapshot()['trigger_counter_progress'][definition['id']]['total'] == 0
    purchase('A', 'factories', 1)
    assert occurrences(db, definition) == []
    assert db.snapshot()['trigger_counter_progress'][definition['id']]['remainder'] == 1
    MoveService(db).progress(caps={}, expected_move=1)
    db = Database(path=db.path, remote_mirror=None)
    purchase('A', 'factories', 5)
    assert len(occurrences(db, definition)) == 3
    assert db.snapshot()['trigger_counter_progress'][definition['id']]['remainder'] == 0
    # total records threshold crossings; six purchased factories produce three.
    assert db.snapshot()['trigger_counter_progress'][definition['id']]['total'] == 3
    assert all(o['status'] == 'applied' for o in occurrences(db, definition))
    accepted = db.snapshot()
    assert Database(path=db.path, remote_mirror=None).snapshot() == accepted


@pytest.mark.parametrize("outcome", ["applied", "skipped", "failed"])
def test_white_peace_completion_trigger_is_atomic_capped_and_never_replayed(tmp_path, monkeypatch, outcome):
    from bot.domain.event_facts import source_refs
    from test_trade_multi_country import _database

    db = _database(tmp_path)
    db.add_admin(10)
    db.set_resource_cap("money", {"max": 25})
    db.commit(lambda state: state["countries"]["A"].update(resource_caps={"money": {"max": 25}}))
    definition = counter(db, {"kind": "completed_trade_count", "country": "A",
                              "types": ["peace"], "counterparty": "B",
                              "threshold": 1, "repeat": "each_threshold"}, value=10)
    if outcome != "applied":
        updates = ({"conditions": ["money > 100"]} if outcome == "skipped" else
                   {"action": {"kind": "effects", "effects": [
                       {"type": "add_resource", "target": "acting", "resource": "money", "value": -100}]}})
        definition = TriggerService(db).save(actor_user_id=10,
            candidate={**definition, **updates}, expected_revision=1).definition
    war = db.start_war("A", "B")
    service = TradeService(db, clock=lambda: 12.5)
    trade = service.create(actor_user_id=1, from_country="A", to_country="B",
                           offer_from={}, offer_to={}, trade_type="peace", timeout_seconds=30)
    for actor in (1, 2):
        assert service.set_signature(trade_id=trade.trade_id, user_id=actor, signed=True, caps={}).status == "signed"
    before, before_bytes = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as failing:
        def fail(_state):
            raise OSError("save failed")
        failing.setattr(db._store, "save", fail)
        with pytest.raises(OSError, match="save failed"):
            service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={})
    assert db.snapshot() == before and db.path.read_bytes() == before_bytes
    result = service.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={})
    assert result.status == "success" and result.execution.war_ended["id"] == war["id"]
    state = db.snapshot()
    assert len(state["completed_trades"]) == 1
    assert [ref["id"] for ref in source_refs(state, kind="trade_completed")] == [f"completed_trade:{trade.trade_id}"]
    assert len(list(source_refs(state, kind="war_ended"))) == 1
    occurrence, = occurrences(db, definition)
    assert occurrence["status"] == outcome
    assert state["trigger_counter_progress"][definition["id"]]["total"] == 1
    assert state["countries"]["A"]["resources"]["money"] == (25 if outcome == "applied" else 20)
    assert state["countries"]["B"] == before["countries"]["B"]
    facts = list(state["event_facts"].values())
    if outcome == "applied":
        fact, = facts
        assert fact["kind"] == "resource_changed" and fact["source"]["kind"] == "trigger_occurrence"
        assert fact["payload"]["requested_delta"] == 10 and fact["payload"]["applied_delta"] == 5
    else:
        assert facts == []
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot() == state
    replay = TradeService(db, clock=lambda: 12.5)
    assert replay.execute(trade, caps={}).status == "missing"
    assert replay.set_signature(trade_id=trade.trade_id, user_id=3, signed=True, caps={}).status == "missing"
    assert replay.expire(trade.trade_id) is None
    db.commit(lambda current: current.setdefault("_trigger_source_refs", []).extend([
        {"id": f"completed_trade:{trade.trade_id}", "kind": "trade_completed", "move": 1,
         "trade_id": trade.trade_id, "trade_sequence": 1, "cause_id": trade.trade_id}] * 2))
    assert db.snapshot() == state
