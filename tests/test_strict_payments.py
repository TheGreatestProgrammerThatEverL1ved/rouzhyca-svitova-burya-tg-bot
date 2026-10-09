"""Explicit payment/penalty flags across real transactions and accepted snapshots."""
from concurrent.futures import ThreadPoolExecutor
import csv
from collections import Counter
import json
from pathlib import Path
from unittest.mock import Mock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.application.resolutions import ResolutionService
from bot.database import Database
from bot.domain.decision_history import uses
from bot.domain.effects import EffectError
from bot.domain.resources import MILITARY_RESOURCES, resource_value, total_military_strength
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from test_resolution_foreign_conditions import world, consume, respond, branch, FOREIGN, assert_blocked


# Source-explicit spending/exchanges. Mixed consequences are deliberately absent.
PAYMENT_BALANCES = {
    "germany-decision-08": [("money", 50)],
    "germany-decision-10": [("money", 200), ("ships", 20)],
    "austria-hungary-decision-01": [("money", 25)],
    "russia-decision-05": [("money", 250)],
    "russia-decision-11": [("money", 150)],
    "ottomans-decision-01": [("factories", 1), ("military_factories", 1)],
    "france-decision-01": [("money", 200)],
    "britain-decision-03": [("money", 100), ("ships", 30), ("divisions", 30)],
    "britain-decision-07": [("money", 400)],
    "britain-decision-09": [("money", 300)],
    "britain-decision-10": [("money", 150), ("imperial_influence", 15)],
    "usa-decision-08": [("money", 50)],
    "bulgaria-decision-08": [("factories", 2)],
    "romania-decision-02": [("money", 150)],
    "romania-decision-10": [("money", 50)],
    "serbia-decision-03": [("money", 150)],
    "greece-decision-01": [("money", 100)],
    "greece-decision-06": [("money", 100)],
    "greece-decision-12": [("money", 150)],
    "belgium-decision-12": [("money", 100)],
    "insurgents-decision-03": [("money", 100)],
    "insurgents-decision-08": [("factories", 2)],
}


def test_complete_underflow_inventory_matches_every_negative_operation():
    root = Path(__file__).resolve().parents[1]
    campaign = root / "docs/Games/Third-Svitova-Burya-1910"
    bundle = json.loads((root / "config.json").read_text())["campaign_bootstrap"]

    def negatives(value, path=()):
        if isinstance(value, dict):
            if value.get("type") == "add_resource" and value["value"] < 0:
                yield "/".join(map(str, path)), value
            for key, item in value.items():
                yield from negatives(item, (*path, key))
        elif isinstance(value, list):
            for index, item in enumerate(value):
                yield from negatives(item, (*path, index))

    expected = {}
    for country, definitions in bundle["control_decisions"].items():
        for definition in definitions:
            for path, effect in negatives(definition):
                expected[definition["id"], path] = country, effect
    for key in ("trigger_definitions", "spirits"):
        for identity, definition in bundle[key].items():
            country = definition["source"]["country"] if key == "trigger_definitions" else definition["country"]
            for path, effect in negatives(definition):
                expected[identity, path] = country, effect
    with (campaign / "UNDERFLOW_INVENTORY.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    assert len(rows) == len(expected) == 296
    assert {(r["definition_id"], r["effect_path"]) for r in rows} == expected.keys()
    for row in rows:
        country, effect = expected[row["definition_id"], row["effect_path"]]
        target = effect["target"]
        target_name = country if target == "acting" else target.get("fixed", "binding:" + target.get("binding", ""))
        assert row["acting_country"] == country and row["target"] == target_name
        assert row["resource"] == effect["resource"] and int(row["requested_delta"]) == effect["value"]
        assert row["clamp_at_zero"] == (str(effect["clamp_at_zero"]).lower() if "clamp_at_zero" in effect else "absent")
        assert row["reason"] and row["suggested_classification"]
    assert Counter(r["economic_meaning"] for r in rows) == {
        "source-explicit payment": 24, "explicit strict payment": 4,
        "approved foreign political/support penalty": 59, "approved infrastructure loss": 16,
        "explicit mandatory penalty": 2, "historical deduction; classification unresolved": 191}


def requirement(resource, amount, country="acting"):
    return {"compare": {"left": {"resource": {"country": country, "name": resource}},
                        "op": ">=", "right": {"number": amount}}}


@pytest.mark.parametrize("deduct", [False, True])
@pytest.mark.parametrize("before", [4, 5])
@pytest.mark.parametrize("country", ["A", "B"])
def test_required_balance_is_a_condition_and_only_effects_spend(tmp_path, deduct, before, country):
    db, config = world(tmp_path)
    set_balance(db, country, "tokens", before)
    effects = [addition("money", 3)]
    if deduct:
        effects.append(addition("tokens", -5, {"fixed": country}, clamp_at_zero=False))
    db.upsert_control_decision("A", {"number": 1, "name": "Required balance",
        "conditions": [requirement("tokens", 5, {"fixed": country})], "effects": effects})
    expected_selection = "conditions_not_met" if country == "A" and before < 5 else "saved"
    assert DecisionWarService(db).select_decision(country="A", number=1).status == expected_selection
    result = MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    assert bool(result.applied_decisions) == (before == 5)
    assert balance(state, "A", "money") == (13 if before == 5 else 10)
    assert balance(state, country, "tokens") == (0 if before == 5 and deduct else before)
    assert len(uses(state, country="A")) == int(before == 5)
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


def test_foreign_payment_condition_prevents_implicit_clamp_after_deferred_reload(tmp_path):
    db, config = world(tmp_path)
    # A historical unflagged operation can remain unchanged: the explicit source
    # condition now blocks its payment when the foreign balance has fallen.
    effects = [addition("money", 3), addition("tokens", -5, {"fixed": "B"})]
    record = consume(db, [requirement("tokens", 5, {"fixed": "B"})], player_branch=branch(effects))
    set_balance(db, "B", "tokens", 1)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert_blocked(db, service, record)
    set_balance(db, "B", "tokens", 5)
    assert respond(service, record).status == "resolved"
    state = db.snapshot()
    assert balance(state, "A", "money") == 13 and balance(state, "B", "tokens") == 0
    assert service.get(record["id"])["source"] == record["source"]


def test_new_bootstrap_payment_conditions_do_not_migrate_installed_definitions_or_pending_sources(tmp_path):
    from copy import deepcopy
    from bot.config import BotConfig
    from bot.database import initialise_from_config
    from test_production_1910 import NAMES, use, request, respond as production_respond, COUNTRY

    payload = json.loads((Path(__file__).resolve().parents[1] / "config.json").read_text())
    old = deepcopy(payload)
    for definitions in old["campaign_bootstrap"]["control_decisions"].values():
        for definition in definitions:
            identity = definition["id"]
            if identity in PAYMENT_BALANCES:
                count = 1 if identity in {"britain-decision-03", "ottomans-decision-01"} else len(PAYMENT_BALANCES[identity])
                definition["conditions"] = definition["conditions"][:-count]
    db = Database(path=tmp_path / "installed.json", remote_mirror=None)
    assert initialise_from_config(BotConfig(bot_token="offline", **old), db) == "applied"
    for actor, country in enumerate(NAMES, 1):
        db.register_player(actor)
        db.add_player_country(actor, country)
    use(db, "greece", 12)
    accepted = request(db, "greece", 12)
    assert accepted["source"]["definition"]["conditions"] == []
    before, disk = db.snapshot(), db.path.read_bytes()
    assert initialise_from_config(BotConfig(bot_token="offline", **payload), db) == "already_applied"
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = Database(path=db.path, remote_mirror=None)
    db.commit(lambda state: state["countries"][COUNTRY["britain"]]["resources"].update(money=149))
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match="negative resource"):
        production_respond(db, accepted, "accept", 6)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db.commit(lambda state: state["countries"][COUNTRY["britain"]]["resources"].update(money=150))
    assert production_respond(db, accepted, "accept", 6).status == "resolved"
    assert db.snapshot()["resolutions"][accepted["id"]]["source"] == accepted["source"]
    assert balance(db.snapshot(), COUNTRY["britain"], "money") == 0


@pytest.mark.parametrize("identity", PAYMENT_BALANCES)
def test_campaign_source_explicit_payment_conditions_and_reviewed_fidelity(identity):
    from test_1910_documentation import approved_sections
    from test_1910_human_rulebook import ledger
    from campaign_documentation import accounting_context

    root = Path(__file__).resolve().parents[1]
    payload = json.loads((root / "config.json").read_text())
    state, _ = accounting_context(payload)
    country, definition = next((country, d) for country, ds in state["control_decisions"].items()
                               for d in ds if d["id"] == identity)
    target = "Великобританія" if identity == "greece-decision-12" else country
    ref = {"fixed": target} if target != country else "acting"
    checks = [requirement(resource, amount, ref) for resource, amount in PAYMENT_BALANCES[identity]]
    alternative = identity in {"britain-decision-03", "ottomans-decision-01"}
    guard = {"any": checks} if alternative else {"all": checks}
    configured = definition["conditions"][-1:] if alternative else definition["conditions"][-len(checks):]
    assert configured == ([guard] if alternative else checks)
    context = EvaluationContext(country, 1)
    for resource, amount in PAYMENT_BALANCES[identity]:
        field = "resources" if resource in state["countries"][target]["resources"] else "extra_resources"
        state["countries"][target][field][resource] = amount - 1
        if resource in MILITARY_RESOURCES:
            state["countries"][target]["cap_exempt"][resource] = 0
    assert evaluate_tree(guard, state, context) is False
    for resource, amount in PAYMENT_BALANCES[identity]:
        field = "resources" if resource in state["countries"][target]["resources"] else "extra_resources"
        state["countries"][target][field][resource] = amount
    assert evaluate_tree(guard, state, context) is True
    marker = "; R3 user-confirmed eligibility condition: "
    assert {r["superseding_correction"].split(marker)[1] for r in approved_sections()
            if marker in r["superseding_correction"]} == set(PAYMENT_BALANCES)
    assert {r["reviewed_change"].split(marker)[1] for r in ledger("1910_human_fidelity.csv")
            if marker in r["reviewed_change"]} == set(PAYMENT_BALANCES)


def addition(resource, value, target="acting", **flags):
    return {"type": "add_resource", "target": target, "resource": resource,
            "value": value, **flags}


def balance(state, country, resource):
    record = state["countries"][country]
    return (total_military_strength(record, resource) if resource in MILITARY_RESOURCES
            else resource_value(record, resource))


def set_balance(db, country, resource, amount):
    def mutate(state):
        record = state["countries"][country]
        field = "extra_resources" if resource == "tokens" else "resources"
        record[field][resource] = amount
        if resource in MILITARY_RESOURCES:
            record["resources"][resource] = max(0, amount - 2)
            record["cap_exempt"][resource] = min(2, amount)
    db.commit(mutate)


@pytest.mark.parametrize("resource", ["money", "happiness", "tokens", "factories", "divisions", "ships"])
@pytest.mark.parametrize("country", ["A", "B"])
@pytest.mark.parametrize("clamp,before", [(False, 4), (False, 5), (True, 1), (True, 0)])
def test_deferred_full_payment_or_actual_penalty_after_reload(tmp_path, resource, country, clamp, before):
    db, config = world(tmp_path)
    effects = [addition("money", 3), addition(resource, -5, {"fixed": country}, clamp_at_zero=clamp)]
    record = consume(db, player_branch=branch(effects))
    # Accepted stage/source flags survive live editing and ordinary reload.
    db.upsert_control_decision("A", {"number": 1, "name": "Changed", "player_branch": branch([])})
    set_balance(db, country, resource, before)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert service.get(record["id"]) == record
    original, disk = db.snapshot(), db.path.read_bytes()
    # The earlier gain participates in list-order affordability.
    effective_before = before + (3 if country == "A" and resource == "money" else 0)
    if not clamp and effective_before < 5:
        with pytest.raises(EffectError, match="negative resource"):
            respond(service, record)
        assert db.snapshot() == original and db.path.read_bytes() == disk
        set_balance(db, country, resource, 5)
        original = db.snapshot()
        effective_before = 5 + (3 if country == "A" and resource == "money" else 0)
    result = respond(service, record)
    assert result.status == "resolved"
    state = db.snapshot()
    assert balance(state, country, resource) == max(0, effective_before - 5)
    fact = next(f for f in state["event_facts"].values()
                if f["cause_id"] == record["id"] and f["country"] == country
                and f["payload"].get("requested_delta") == -5)
    assert fact["payload"]["before"] == effective_before
    assert fact["payload"]["applied_delta"] == -min(5, effective_before)
    assert fact["payload"]["after"] == max(0, effective_before - 5)
    if resource in MILITARY_RESOURCES:
        assert state["countries"][country]["cap_exempt"][resource] == 0
    assert len(uses(state, country="A")) == 1
    assert respond(service, record).status == "already_resolved"
    assert db.snapshot() == state
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


@pytest.mark.parametrize("path", ["decision", "scheduled", "trigger"])
@pytest.mark.parametrize("clamp,before", [(False, 4), (False, 5), (True, 1)])
def test_foreign_custom_payment_never_gives_free_sibling_benefit(tmp_path, path, clamp, before):
    db, config = world(tmp_path)
    set_balance(db, "B", "tokens", before)
    effects = [addition("money", 3), addition("tokens", -5, {"fixed": "B"}, clamp_at_zero=clamp)]
    if path == "decision":
        db.upsert_control_decision("A", {"number": 1, "name": "Payment", "effects": effects})
        # Selection cannot reveal whether the foreign payment is affordable.
        assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    elif path == "scheduled":
        db.create_scheduled_effect({"name": "Payment", "scope": "country", "target_mode": "one",
            "target_countries": ["A"], "start_move": 1, "every_moves": 1, "effects": effects})
    else:
        assert TriggerService(db, config=config).save(actor_user_id=90, candidate={
            "name": "Payment", "enabled": True,
            "source": {"kind": "opening_move", "country": "A", "move": 2},
            "conditions": [], "action": {"kind": "effects", "effects": effects}}).status == "created"
    db = Database(path=db.path, remote_mirror=None)
    original = db.snapshot()
    result = MoveService(db).progress(caps={}, expected_move=1)
    state = db.snapshot()
    paid = clamp or before >= 5
    assert balance(state, "A", "money") == 10 + (3 if paid else 0)
    assert balance(state, "B", "tokens") == (max(0, before - 5) if paid else before)
    kinds = {"decision": "decision_used", "scheduled": "scheduled_effect", "trigger": "trigger_occurrence"}
    facts = [f for f in state["event_facts"].values() if f["source"]["kind"] == kinds[path]
             and f["kind"] == "resource_changed"]
    assert len(facts) == (2 if paid else 0)
    if path == "decision":
        assert len(uses(state, country="A")) == int(paid)
        assert bool(result.failed_decisions) == (not paid)
    elif path == "scheduled":
        assert bool(result.skipped_scheduled_effects) == (not paid)
    else:
        assert bool(result.failed_triggers) == (not paid)
        occurrence = next(iter(state["trigger_occurrences"].values()))
        assert occurrence["action"]["effects"] == effects
    assert state["countries"]["B"]["resources"] == original["countries"]["B"]["resources"]
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


@pytest.mark.parametrize("kind", ["country_approval", "admin_approval"])
def test_deferred_custom_payment_preserves_r2_retry_save_failure_and_competing_responses(tmp_path, kind):
    db, config = world(tmp_path)
    payment = addition("tokens", -5, {"fixed": "B"}, clamp_at_zero=False)
    record = consume(db, [FOREIGN], player_branch=branch([addition("money", 3)]), approval_stages=[{
        "id": "approval", "kind": kind, **({"country": "B"} if kind == "country_approval" else {}),
        "accept_effects": [payment], "decline_effects": []}])
    service = ResolutionService(db, config=config)
    record = respond(service, record).resolution
    actor = 21 if kind == "country_approval" else 91
    set_balance(db, "B", "money", 0)
    assert_blocked(db, service, record, option="accept", actor=actor)
    set_balance(db, "B", "money", 10)
    set_balance(db, "B", "tokens", 4)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(EffectError, match="negative resource"):
        respond(service, record, option="accept", actor=actor)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    set_balance(db, "B", "tokens", 5)
    before, disk, save = db.snapshot(), db.path.read_bytes(), db._store.save
    db._store.save = Mock(side_effect=OSError("save failed"))
    with pytest.raises(OSError, match="save failed"):
        respond(service, record, option="accept", actor=actor)
    db._store.save = save
    assert db.snapshot() == before and db.path.read_bytes() == disk
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db, config=config)
    assert service.get(record["id"]) == record
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: respond(service, record, option="accept", actor=actor), range(2)))
    assert sorted(r.status for r in results) == ["already_resolved", "resolved"]
    state = db.snapshot()
    assert balance(state, "B", "tokens") == 0 and balance(state, "A", "money") == 13
    assert len([f for f in state["event_facts"].values() if f["cause_id"] == record["id"]]) == 2
    assert state["control_decision_history"] == before["control_decision_history"]
    assert state["resolutions"][record["id"]]["source"] == record["source"]
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
