"""Country fixed caps share the existing resource-cap enforcement boundary."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Barrier

import pytest

from bot.domain.economy import enforce_caps

from bot.application.admin_resources import AdminResourceService
from bot.application.countries import CountryService
from bot.application.moves import MoveService
from bot.application.resource_caps import CountryResourceCapService
from bot.application.resolutions import ResolutionService
from bot.application.trades import TradeService
from bot.application.triggers import TriggerService
from bot.config import BotConfig, CountryConfig, CountryModifiers
from bot.database import Database, country_record_from_template, initialise_from_config
from bot.domain.effects import apply_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.models import Trade
from bot.utils import build_country, trade_to_record


CAPS = {"happiness": {"min": 0, "max": 100},
        "divisions": {"per_resource": {"steel": 1}},
        "ships": {"per_resource": {"oil": 1}}}


def country(steel=300, **fields):
    return {"name": "A", "flag": "🏳️", "resources": {
        "steel": steel, "oil": 20, "happiness": 150, "money": 1000,
        "factories": 0, "military_factories": 0, "shipyards": 0,
        "divisions": 400, "ships": 40}, "modifiers": {},
        "extra_resources": {}, "disabled_resources": [], "deals": [], **fields}


def test_characterize_shared_steel_cap_affects_every_country():
    countries = [country(255), country(135), country(130), country(160)]
    for record in countries:
        enforce_caps(record, {**CAPS, "steel": {"max": 100}})
    assert [record["resources"]["steel"] for record in countries] == [100] * 4


def test_characterize_no_global_steel_cap_allows_dossier_maxima_to_be_exceeded():
    countries = [country(255), country(135), country(130), country(160)]
    for record in countries:
        enforce_caps(record, CAPS)
    assert [record["resources"]["steel"] for record in countries] == [255, 135, 130, 160]


def test_characterize_global_dynamic_caps_modifiers_and_exempt_pools():
    record = country(20, modifiers={"division_cap_multiplier": .5,
                                    "ship_cap_multiplier": 1.5},
                     cap_exempt={"divisions": 50, "ships": 60})
    enforce_caps(record, CAPS)
    assert record["resources"]["happiness"] == 100
    assert record["resources"]["divisions"] == 10
    assert record["resources"]["ships"] == 30
    assert record["cap_exempt"] == {"divisions": 50, "ships": 60}



CONFIG = BotConfig(bot_token="token", admins=[10], sysadmins=[90])


def world(tmp_path, *, defaults=None, overrides=True):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    if defaults is not None:
        for resource, bounds in defaults.items():
            db.set_resource_cap(resource, bounds)
    for name, maximum in (("A", 200), ("B", 100), ("C", 85), ("D", None)):
        record = country(50, name=name)
        if maximum is not None and overrides:
            record["resource_caps"] = {"steel": {"max": maximum}}
        db.create_country(name, record)
        user_id = ord(name)
        db.register_player(user_id)
        db.add_player_country(user_id, name)
    return db


def edit(db, country_name="B", resource="steel", bounds=None, actor=10, **expected):
    state = db.snapshot()
    return CountryResourceCapService(db, CONFIG).edit(
        country=country_name, resource=resource, bounds=bounds, actor_user_id=actor,
        expected_overrides=expected.get("overrides", state["countries"][country_name].get("resource_caps", {})),
        expected_defaults=expected.get("defaults", state["resource_caps"]))


def balance(db, name, resource="steel"):
    return db.snapshot()["countries"][name]["resources"][resource]


BUILDING_MODIFIERS = {
    "factories": "factory_cost_multiplier",
    "military_factories": "military_factory_cost_multiplier",
    "shipyards": "shipyard_cost_multiplier",
}


def buy_building(db, resource, *, for_player=True, **options):
    arguments = dict(country="D", resource=resource, quantity=1,
                     base_prices={resource: 50}, global_modifiers={},
                     modifier_key=BUILDING_MODIFIERS[resource])
    arguments.update(options)
    service = CountryService(db)
    if for_player:
        arguments.setdefault("actor_user_id", ord("D"))
        return service.purchase_building_for_player(**arguments)
    return service.purchase_building(**arguments)


@pytest.mark.core
@pytest.mark.parametrize("resource", BUILDING_MODIFIERS)
@pytest.mark.parametrize("for_player", [True, False], ids=["player", "trusted"])
@pytest.mark.parametrize("country_caps", [None, {}], ids=["legacy-absent", "empty"])
def test_global_zero_building_cap_rejects_without_country_overrides(
    tmp_path, resource, for_player, country_caps
):
    db = world(tmp_path, defaults={resource: {"max": 0}}, overrides=False)
    db.update_global({"tension": 25})

    def configure(state):
        record = state["countries"]["D"]
        if country_caps is None:
            record.pop("resource_caps", None)
        else:
            record["resource_caps"] = country_caps

    db.commit(configure)
    saved, disk = db.snapshot(), db.path.read_bytes()
    assert saved["event_facts"] and saved["wt_threshold_receipts"]

    result = buy_building(db, resource, for_player=for_player)

    assert (result.status, result.quantity, result.cost) == ("capped", 1, 50)
    assert result.before == result.after == {"money": 900, resource: 0}
    assert db.snapshot() == saved
    assert db.path.read_bytes() == disk
    assert Database(path=db.path, remote_mirror=None).snapshot() == saved


@pytest.mark.core
@pytest.mark.parametrize("resource", BUILDING_MODIFIERS)
@pytest.mark.parametrize("country_override", [False, True], ids=["global-only", "country-policy"])
@pytest.mark.parametrize("quantity,status", [(1, "success"), (3, "success"), (4, "capped")],
                         ids=["below", "exact", "excess"])
def test_building_headroom_preserves_unrelated_balances_and_records_exact_facts(
    tmp_path, resource, country_override, quantity, status
):
    defaults = {**CAPS, **{key: {"max": 0} for key in BUILDING_MODIFIERS},
                resource: {"max": 4}, "money": {"min": 1000},
                "steel": {"max": 10}, "ore": {"max": 3}}
    db = world(tmp_path, defaults=defaults, overrides=False)

    def configure(state):
        record = state["countries"]["D"]
        record["resources"].update({key: 3 for key in BUILDING_MODIFIERS})
        record["resources"][resource] = 1
        record["extra_resources"] = {"ore": 20}
        record["cap_exempt"] = {"divisions": 70, "ships": 80}
        if country_override:
            record["resource_caps"] = {"steel": {"max": 15}}

    db.commit(configure)
    saved, disk = db.snapshot(), db.path.read_bytes()
    result = buy_building(db, resource, quantity=quantity)
    assert (result.status, result.quantity, result.cost) == (status, quantity, 50 * quantity)
    assert result.before == {"money": 1000, resource: 1}
    if status == "capped":
        assert result.after == result.before
        assert db.snapshot() == saved
        assert db.path.read_bytes() == disk
        return

    after = db.snapshot()
    expected = deepcopy(saved)
    expected["countries"]["D"]["resources"].update(
        {"money": 1000 - 50 * quantity, resource: 1 + quantity})
    assert result.after == {"money": 1000 - 50 * quantity, resource: 1 + quantity}
    facts = list(after["event_facts"].values())
    assert len(facts) == 3
    assert all(fact["country"] == "D" and fact["source"]["kind"] == "building_purchase"
               for fact in facts)
    assert len({fact["cause_id"] for fact in facts}) == 1
    assert [fact["payload"] for fact in facts] == [
        {"resource": "money", "pool": "regular", "before": 1000,
         "requested_delta": -50 * quantity, "applied_delta": -50 * quantity,
         "after": 1000 - 50 * quantity},
        {"resource": resource, "pool": "regular", "before": 1,
         "requested_delta": quantity, "applied_delta": quantity, "after": 1 + quantity},
        {"resource": resource, "quantity": quantity},
    ]
    expected["event_facts"] = after["event_facts"]
    expected["sequence"]["event_fact_id"] += 3
    assert after == expected
    assert Database(path=db.path, remote_mirror=None).snapshot() == after


@pytest.mark.core
@pytest.mark.parametrize("resource", BUILDING_MODIFIERS)
@pytest.mark.parametrize("global_bounds,override,quantity,status", [
    ({"min": 2, "max": 5}, None, 1, "capped"),
    ({"min": 2, "max": 5}, None, 2, "success"),
    ({"max": 0}, {"max": 4}, 4, "success"),
    ({"max": 5}, {"max": 2}, 3, "capped"),
    ({"min": 2, "max": 5}, {"max": 4}, 1, "capped"),
    ({"min": 2, "max": 5}, {"min": 0}, 1, "success"),
    ({"max": 6, "per_resource": {"steel": .1, "oil": .1}}, None, 3, "capped"),
    ({"max": 6, "per_resource": {"steel": .1, "oil": .1}}, {"max": 9}, 2, "success"),
    ({"max": 6, "per_resource": {"steel": .1, "oil": .1}}, {"max": 9}, 3, "capped"),
    ({"per_resource": {"money": .01}}, None, 7, "capped"),
], ids=["global-min", "exact-min", "override-raises-max", "override-lowers-max",
        "inherited-min", "overridden-min", "tightest-ratio", "ratio-exact-with-override",
        "ratio-kept-with-override", "ratio-after-full-payment"])
def test_building_purchase_uses_shared_fixed_and_ratio_bounds(
    tmp_path, resource, global_bounds, override, quantity, status
):
    db = world(tmp_path, defaults={resource: global_bounds}, overrides=False)
    if override is not None:
        db.commit(lambda state: state["countries"]["D"].update(resource_caps={resource: override}))
    saved, disk = db.snapshot(), db.path.read_bytes()

    result = buy_building(db, resource, quantity=quantity)

    assert result.status == status
    if status == "success":
        assert result.after == {"money": 1000 - 50 * quantity, resource: quantity}
    else:
        assert result.after == result.before
        assert db.snapshot() == saved
        assert db.path.read_bytes() == disk


@pytest.mark.core
@pytest.mark.parametrize("case,options,status", [
    ("disabled", {}, "disabled"),
    ("unaffordable", {"quantity": 21}, "insufficient"),
    ("unauthorized", {"actor_user_id": 123456}, "unauthorized"),
    ("zero", {"quantity": 0}, "invalid"),
    ("negative", {"quantity": -1}, "invalid"),
    ("boolean", {"quantity": True}, "invalid"),
    ("fraction", {"quantity": 1.5}, "invalid"),
    ("unpriced", {"base_prices": {}}, "unavailable"),
    ("missing", {"country": "missing", "for_player": False}, "missing"),
])
def test_building_cap_check_preserves_existing_rejection_status_and_complete_state(
    tmp_path, case, options, status
):
    db = world(tmp_path, defaults={"factories": {"max": 0}}, overrides=False)
    if case == "disabled":
        db.commit(lambda state: state["countries"]["D"].update(disabled_resources=["factories"]))
    saved, disk = db.snapshot(), db.path.read_bytes()

    assert buy_building(db, "factories", **options).status == status
    assert db.snapshot() == saved
    assert db.path.read_bytes() == disk


@pytest.mark.core
@pytest.mark.parametrize("resource", BUILDING_MODIFIERS)
def test_concurrent_building_purchases_share_remaining_cap_headroom(tmp_path, resource):
    db = world(tmp_path, defaults={resource: {"max": 3}}, overrides=False)
    ready = Barrier(2)

    def purchase(_):
        ready.wait(timeout=5)
        return buy_building(db, resource, quantity=2)

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(purchase, range(2)))

    assert sorted(result.status for result in results) == ["capped", "success"]
    assert balance(db, "D", resource) == 2
    assert balance(db, "D", "money") == 900
    assert len(db.snapshot()["event_facts"]) == 3
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.core
@pytest.mark.parametrize("resource", BUILDING_MODIFIERS)
def test_building_purchase_atomic_write_failure_and_retry(tmp_path, monkeypatch, resource):
    db = world(tmp_path, defaults={resource: {"max": 2}}, overrides=False)
    saved, disk = db.snapshot(), db.path.read_bytes()
    replace = Path.replace

    def fail_database_replacement(path, target):
        if Path(target) == db.path:
            raise OSError("disk full")
        return replace(path, target)

    with monkeypatch.context() as failure:
        failure.setattr(Path, "replace", fail_database_replacement)
        with pytest.raises(OSError, match="disk full"):
            buy_building(db, resource, quantity=2)

    assert db.snapshot() == saved
    assert db.path.read_bytes() == disk
    assert not list(tmp_path.glob(".db.json.*.tmp"))
    assert Database(path=db.path, remote_mirror=None).snapshot() == saved
    assert buy_building(db, resource, quantity=2).status == "success"
    accepted, accepted_disk = db.snapshot(), db.path.read_bytes()
    assert balance(db, "D", resource) == 2
    assert balance(db, "D", "money") == 900
    assert len(accepted["event_facts"]) == 3
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot() == accepted
    assert buy_building(reloaded, resource).status == "capped"
    assert reloaded.snapshot() == accepted
    assert db.path.read_bytes() == accepted_disk


def test_austria_belgium_poland_maxima_coexist_and_fourth_country_is_unaffected(tmp_path):
    db = world(tmp_path, defaults=CAPS)
    AdminResourceService(db).adjust_many(resource="steel", delta=300, caps=CAPS)
    assert [balance(db, name) for name in "ABCD"] == [200, 100, 85, 350]
    assert all(balance(db, name, "happiness") == 100 for name in "ABCD")


def test_bound_merge_replaces_only_explicit_fixed_bounds_without_mutating_defaults():
    from bot.domain.economy import effective_resource_caps
    defaults = {**CAPS, "steel": {"min": 0, "max": 500},
                "divisions": {"min": 0, "max": 400, "per_resource": {"steel": 1}}}
    saved = deepcopy(defaults)
    record = country(resource_caps={"steel": {"max": 100}, "divisions": {"max": 80}})
    assert effective_resource_caps(record, defaults)["steel"] == {"min": 0, "max": 100}
    assert effective_resource_caps(record, defaults)["divisions"] == {
        "min": 0, "max": 80, "per_resource": {"steel": 1}}
    enforce_caps(record, defaults)
    assert record["resources"]["divisions"] == 80
    assert defaults == saved


def test_overridden_base_is_capped_before_dynamic_military_cap():
    for ordered in (CAPS, dict(reversed(list(CAPS.items())))):
        record = country(resource_caps={"steel": {"max": 100}},
                         cap_exempt={"divisions": 50, "ships": 60},
                         modifiers={"division_cap_multiplier": .5, "ship_cap_multiplier": 1.5})
        enforce_caps(record, ordered)
        assert record["resources"]["steel"] == 100
        assert record["resources"]["divisions"] == 50
        assert record["resources"]["ships"] == 30
        assert record["cap_exempt"] == {"divisions": 50, "ships": 60}


def test_runtime_edit_is_isolated_and_removal_restores_default(tmp_path):
    db = world(tmp_path, defaults={"steel": {"max": 500}})
    assert edit(db, bounds={"max": 45}) == "updated"
    assert balance(db, "B") == 45
    assert [balance(db, name) for name in "ACD"] == [50] * 3
    assert edit(db, bounds={"max": 85}) == "updated"
    AdminResourceService(db).adjust_many(resource="steel", delta=100)
    assert [balance(db, name) for name in "ABCD"] == [150, 85, 85, 150]
    assert edit(db, bounds=None) == "updated"
    AdminResourceService(db).adjust_single(country="B", resource="steel", delta=600,
                                         caps=db.get_resource_caps())
    assert balance(db, "B") == 500
    assert "steel" not in db.snapshot()["countries"]["B"]["resource_caps"]


def test_country_bounds_round_trip_config_seed_model_reload_and_recovery(tmp_path):
    raw = {"steel": {"max": 100}, "influence": {"min": 0, "max": 100}, "oil": {"min": 3}}
    template = CountryConfig(name="A", flag="🏳️", resources={"steel": 20}, resource_caps=raw)
    restored = CountryConfig.parse_raw(template.json())
    assert country_record_from_template(restored, CountryModifiers())["resource_caps"] == raw
    config = BotConfig(bot_token="token", countries=[restored], seed_countries=["A"])
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    initialise_from_config(config, db)
    assert build_country(db.snapshot()["countries"]["A"]).resource_caps == raw
    saved = db.snapshot()
    for _ in range(2):
        db = Database(path=db.path, remote_mirror=None)
        assert db.snapshot() == saved
    db.replace_data(saved, event_mode="recovery")
    assert db.snapshot()["countries"]["A"]["resource_caps"] == raw
    # Startup seeding must not reinstate an explicitly removed Admin override.
    assert edit(db, country_name="A", bounds=None) == "updated"
    initialise_from_config(config, db)
    assert "steel" not in db.snapshot()["countries"]["A"]["resource_caps"]


def test_legacy_missing_field_normalizes_without_new_country_policy(tmp_path):
    db = world(tmp_path, overrides=False, defaults=CAPS)
    # New creation is complete; simulate an older persisted record explicitly.
    db.commit(lambda state: [record.pop("resource_caps", None)
                            for record in state["countries"].values()])
    previous = db.snapshot()
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot() == previous
    for record in reloaded.snapshot()["countries"].values():
        assert "resource_caps" not in record
        enforce_caps(record, CAPS)
        assert record["resources"]["steel"] == 50


@pytest.mark.parametrize("caps", [None, [], {"steel": {"min": 101, "max": 100}},
    {"steel": {"max": "bad"}}, {"steel": {"per_resource": {"oil": 2}}},
    {"steel": {"unknown": 1}}, {"cap_exempt.divisions": {"max": 10}},
    {"steel": 100}])
def test_malformed_country_bounds_rejected_in_config_and_recovery(tmp_path, caps):
    with pytest.raises(ValueError):
        CountryConfig(name="A", flag="🏳️", resources={}, resource_caps=caps)
    db = world(tmp_path)
    saved = db.snapshot()
    damaged = deepcopy(saved)
    damaged["countries"]["B"]["resource_caps"] = caps
    with pytest.raises(ValueError):
        db.replace_data(damaged)
    assert db.snapshot() == saved


def test_effective_conflicting_bounds_reject_edits_atomically(tmp_path):
    db = world(tmp_path, defaults={"steel": {"min": 0, "max": 500}})
    saved = db.snapshot()
    with pytest.raises(ValueError):
        edit(db, bounds={"max": -1})
    assert db.snapshot() == saved
    with pytest.raises(ValueError):
        db.set_resource_cap("steel", {"min": 150, "max": 500})
    assert db.snapshot() == saved


def test_country_policy_save_failure_rolls_back_balances_caps_and_coverage(tmp_path, monkeypatch):
    db = world(tmp_path)
    saved, disk = db.snapshot(), db.path.read_bytes()
    monkeypatch.setattr(db._store, "save", lambda state: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError):
        edit(db, bounds={"max": 25})
    assert db.snapshot() == saved
    assert db.path.read_bytes() == disk


def test_country_policy_checks_authority_and_concurrent_stale_state(tmp_path, monkeypatch):
    monkeypatch.delenv("ADMIN_IDS", raising=False)
    monkeypatch.delenv("SYSADMIN_IDS", raising=False)
    db = world(tmp_path)
    saved = db.snapshot()
    assert edit(db, bounds={"max": 45}, actor=123456) == "unauthorized"
    assert db.snapshot() == saved
    assert edit(db, bounds={"max": 85}) == "updated"
    assert edit(db, bounds={"max": 45}, overrides=saved["countries"]["B"]["resource_caps"]) == "stale"
    current = db.snapshot()
    db.set_resource_cap("steel", {"max": 500})
    assert edit(db, bounds={"max": 45}, defaults=current["resource_caps"]) == "stale"
    assert balance(db, "B") == 50


@pytest.mark.parametrize("target,maximum", [("A", 200), ("B", 100), ("C", 85)])
def test_trade_uses_destination_country_cap_and_preserves_requested_accounting(tmp_path, target, maximum):
    db = world(tmp_path)
    db.commit(lambda s: s["countries"]["D"]["resources"].update(steel=500))
    trade = Trade(f"to-{target}", "D", target, {"steel": 300}, {},
                  {"D": {ord("D"): True}, target: {ord(target): True}}, 1, 100)
    db.commit(lambda s: s["trades"].update({trade.trade_id: trade_to_record(trade)}))
    result = TradeService(db, clock=lambda: 12).execute(trade, caps={})
    assert result.status == "success"
    assert balance(db, target) == maximum
    assert balance(db, "D") == 200
    fact = next(f for f in db.snapshot()["event_facts"].values() if f["country"] == target)
    assert (fact["payload"]["requested_delta"], fact["payload"]["applied_delta"]) == (300, maximum - 50)
    assert TradeService(db).execute(trade, caps={}).status == "missing"


def test_admin_adjust_single_bulk_extra_and_disabled_behaviour(tmp_path):
    db = world(tmp_path)
    assert AdminResourceService(db).adjust_single(country="B", resource="steel", delta=100)["B"] == (50, 100)
    fact = list(db.snapshot()["event_facts"].values())[-1]
    assert (fact["payload"]["requested_delta"], fact["payload"]["applied_delta"]) == (100, 50)
    db.commit(lambda s: s["countries"]["B"].update(disabled_resources=["steel"]))
    changes, count, total = AdminResourceService(db).adjust_many(resource="steel", delta=20)
    assert (count, total) == (3, 4)
    assert "B" not in changes
    assert edit(db, resource="influence", bounds={"max": 100}) == "updated"
    AdminResourceService(db).set_extra_resources(country="B", updates=[("influence", 300)])
    assert db.snapshot()["countries"]["B"]["extra_resources"]["influence"] == 100


def test_move_decision_and_scheduled_effect_use_country_cap(tmp_path):
    db = world(tmp_path, defaults=CAPS)
    db.upsert_control_decision("B", {"number": 1, "name": "Gain", "resource_changes": {"steel": 150}})
    # The ordinary selected-decision path and an unrelated scheduled gain share the move boundary.
    db.commit(lambda s: s["control_decision_choices"].update(B={"number": 1, "move": 1}))
    from bot.domain.campaign_effects import normalize_scheduled_effect
    db.create_scheduled_effect(normalize_scheduled_effect({
        "id": "gain", "name": "Grant", "enabled": True, "scope": "country", "target_mode": "one",
        "target_countries": ["C"], "start_move": 1, "end_move": None, "every_moves": 1,
        "conditions": [], "resource_changes": {"steel": 150}, "global_changes": {}}))
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert "B" in result.applied_decisions
    assert balance(db, "C") == 85
    assert result.applied_scheduled_effects[0]["country"] == "C"
    assert balance(db, "B") == 100
    facts = [f for f in db.snapshot()["event_facts"].values() if f["source"]["kind"] == "decision_used"]
    assert (facts[0]["payload"]["requested_delta"], facts[0]["payload"]["applied_delta"]) == (150, 50)


def test_opening_trigger_uses_override_without_global_caps(tmp_path):
    db = world(tmp_path)
    db.add_admin(10)
    definition = TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Gain", "enabled": True, "source": {"kind": "opening_move", "country": "B", "move": 2},
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "steel", "value": 200}]},
    }).definition
    MoveService(db).progress(caps={}, expected_move=1)
    assert balance(db, "B") == 100
    saved = db.snapshot()
    assert Database(path=db.path, remote_mirror=None).snapshot() == saved
    ref = next(f for f in saved["event_facts"].values() if f["kind"] == "move_opened")
    db.commit(lambda s: s.setdefault("_trigger_source_refs", []).append(ref))
    assert balance(db, "B") == 100
    occurrences = [o for o in db.snapshot()["trigger_occurrences"].values() if o["trigger"]["id"] == definition["id"]]
    assert len(occurrences) == 1


@pytest.mark.parametrize("kind", ["add_resource", "set_resource"])
def test_resolution_generic_gain_and_exact_set_use_effective_cap(tmp_path, kind):
    db = world(tmp_path, defaults=CAPS)
    service = ResolutionService(db, config=CONFIG)
    record = service.create(
        source_kind="decision", source_id="example", source_country="B", source_use_id="use",
        source_move=1, source_definition={}, available_move=1, title="Gain", description="",
        stages=[{"id": "choice", "kind": "choice", "scope": {"kind": "country", "country": "B"},
                 "options": [{"id": "yes", "label": "Yes", "result": "success", "effects": [
                     {"type": kind, "target": "acting", "resource": "steel", "value": 300}]}]}],
    ).resolution
    result = service.respond(resolution_id=record["id"], expected_revision=1,
                             stage_id="choice", expected_stage_revision=1,
                             option_id="yes", actor_user_id=ord("B"))
    assert result.status == "resolved"
    assert balance(db, "B", "happiness") == 100
    assert balance(db, "B") == 100
    fact = next(f for f in db.snapshot()["event_facts"].values() if f["source"]["kind"] == "resolution")
    assert fact["payload"]["requested_delta"] == (300 if kind == "add_resource" else 250)
    assert fact["payload"]["applied_delta"] == 50
    assert service.respond(resolution_id=record["id"], expected_revision=1,
                           stage_id="choice", expected_stage_revision=1,
                           option_id="yes", actor_user_id=ord("B")).status == "already_resolved"


def test_fixed_deal_and_building_purchase_cannot_bypass_country_bound(tmp_path):
    db = world(tmp_path)
    db.commit(lambda s: s["countries"]["B"]["deals"].append({
        "id": "steel", "label": "Steel", "inputs": {"money": 50}, "outputs": {"steel": 200},
        "max_per_move": 0, "revision": 1}))
    result = CountryService(db).purchase_deal(country="B", deal_id="steel", quantity=1, move=1)
    assert result.status == "capped"
    assert balance(db, "B") == 50
    assert balance(db, "B", "money") == 1000
    assert db.snapshot().get("deal_purchases", {}) == {}
    assert edit(db, resource="factories", bounds={"max": 2}) == "updated"
    result = CountryService(db).purchase_building(country="B", resource="factories", quantity=3,
        base_prices={"factories": 50}, global_modifiers={}, modifier_key="factory_cost_multiplier")
    assert result.status == "capped"
    assert result.after["factories"] == 0
    assert balance(db, "B", "money") == 1000
    assert db.snapshot()["event_facts"] == {}
    result = CountryService(db).purchase_building(country="B", resource="factories", quantity=2,
        base_prices={"factories": 50}, global_modifiers={}, modifier_key="factory_cost_multiplier")
    assert result.status == "success"
    assert result.after["factories"] == 2
    assert balance(db, "B", "money") == 900


def test_fixed_military_overrides_apply_only_to_regular_pool_and_exact_assignment():
    source = {"countries": {"A": country(resource_caps={"divisions": {"max": 10}, "ships": {"max": 0}},
               cap_exempt={"divisions": 50, "ships": 60})}, "global_variables": {"move_number": 1}}
    apply_effects(source, {"effects": [
        {"type": "set_resource", "target": "acting", "resource": "divisions", "value": 80}]},
        EvaluationContext("A", 1), caps=CAPS)
    record = source["countries"]["A"]
    assert record["resources"]["divisions"] == 10
    assert record["resources"]["ships"] == 0
    assert record["cap_exempt"] == {"divisions": 50, "ships": 60}


def test_production_cap_logic_is_generic():
    from pathlib import Path
    for path in ("bot/domain/economy.py", "bot/application/resource_caps.py", "bot/telegram/admin_country_caps.py"):
        text = Path(path).read_text()
        assert not any(name in text for name in ("Austria", "Belgium", "Poland", "Hungary", "UNR", "Угорщина", "Бельгія"))


def test_country_minimum_and_exact_assignment_keep_requested_and_applied_facts(tmp_path):
    db = world(tmp_path, defaults={"steel": {"min": 0, "max": 500}})
    assert edit(db, bounds={"min": 20, "max": 100}) == "updated"
    db.commit(lambda state: apply_effects(state, {"effects": [
        {"type": "set_resource", "target": "acting", "resource": "steel", "value": 0}]},
        EvaluationContext("B", 1), source_kind="resolution", source_id="set", cause_id="set",
        caps=state["resource_caps"]))
    assert balance(db, "B") == 20
    fact = list(db.snapshot()["event_facts"].values())[-1]
    assert fact["payload"] == {"resource": "steel", "pool": "regular", "before": 50,
                               "after": 20, "requested_delta": -50, "applied_delta": -30}


def test_counter_trigger_gain_outside_move_obeys_country_cap_and_correct_credit(tmp_path):
    db = world(tmp_path)
    db.add_admin(10)
    for value, resource, kind in ((200, "steel", "admin_resource"), (1, "oil", "trigger_occurrence")):
        TriggerService(db).save(actor_user_id=10, candidate={
            "name": f"Gain {resource}", "enabled": True,
            "source": {"kind": "resource_gain", "country": "B",
                       "resource": "happiness" if kind == "admin_resource" else "steel",
                       "pool": "regular", "source_kinds": [kind], "threshold": 100 if kind == "trigger_occurrence" else 1,
                       "accumulation": "positive_applied_per_move", "repeat": "each_threshold"},
            "action": {"kind": "effects", "effects": [
                {"type": "add_resource", "target": "acting", "resource": resource, "value": value}]}})
    AdminResourceService(db).adjust_single(country="B", resource="happiness", delta=1)
    assert balance(db, "B") == 100
    # The steel cap admits only +50, so the downstream +100-applied counter does not fire.
    assert balance(db, "B", "oil") == 20
    facts = [f for f in db.snapshot()["event_facts"].values() if f["source"]["kind"] == "trigger_occurrence"]
    assert len(facts) == 1
    assert (facts[0]["payload"]["requested_delta"], facts[0]["payload"]["applied_delta"]) == (200, 50)


def test_two_country_edits_race_without_losing_an_update(tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    db = world(tmp_path)
    initial = db.snapshot()
    with ThreadPoolExecutor(max_workers=2) as pool:
        statuses = list(pool.map(lambda maximum: edit(db, bounds={"max": maximum},
            overrides=initial["countries"]["B"]["resource_caps"]), (45, 85)))
    assert sorted(statuses) == ["stale", "updated"]
    assert db.snapshot()["countries"]["B"]["resource_caps"]["steel"]["max"] in (45, 85)
    assert [balance(db, name) for name in "ACD"] == [50] * 3


def test_country_edit_is_recovery_configuration_without_reward_or_political_automation(tmp_path):
    db = world(tmp_path)
    saved = db.snapshot()
    assert edit(db, bounds={"max": 25}) == "updated"
    state = db.snapshot()
    assert state["event_facts"] == saved["event_facts"]
    assert state["spirits"] == saved["spirits"]
    assert state["control_decisions"] == saved["control_decisions"]
    assert state["world_war"] == saved["world_war"]
    assert state["event_fact_coverage"]["status"] == "incomplete_before_cutover"


def test_cap_exempt_admin_and_mandatory_losses_preserve_existing_pool_semantics(tmp_path):
    db = world(tmp_path, defaults=CAPS)
    assert edit(db, resource="divisions", bounds={"max": 10}) == "updated"
    AdminResourceService(db).adjust_single(country="B", resource="divisions", delta=100,
                                          pool="cap_exempt")
    assert db.snapshot()["countries"]["B"]["cap_exempt"]["divisions"] == 100
    assert balance(db, "B", "divisions") == 10
    AdminResourceService(db).adjust_single(country="B", resource="divisions", delta=-30)
    assert balance(db, "B", "divisions") == 0
    assert db.snapshot()["countries"]["B"]["cap_exempt"]["divisions"] == 80
    db.commit(lambda s: s["global_variables"].update(tension=100))
    assert balance(db, "B", "factories") == 0
    assert db.snapshot()["countries"]["B"]["cap_exempt"]["divisions"] == 80


@pytest.mark.parametrize("local", [False, True])
def test_legacy_due_trigger_bundle_keeps_end_of_batch_cap_timing(tmp_path, local, monkeypatch):
    from bot.application.decisions import DecisionWarService
    db = world(tmp_path, overrides=local)
    if not local:
        db.set_resource_cap("steel", {"max": 100})
    db.add_admin(10)
    decision = db.upsert_control_decision("B", {"number": 1, "name": "Source", "resource_changes": {}})
    from types import SimpleNamespace
    from bot.domain.triggers import occurrence_key
    monkeypatch.setattr("bot.domain.decision_history.uuid4", lambda: SimpleNamespace(hex="use"))
    ordered_ids = sorted(("first", "second"), key=lambda key: occurrence_key(key, "decision_used", "use"))
    for trigger_id, delta in zip(ordered_ids, (200, -150)):
        TriggerService(db).save(actor_user_id=10, candidate={
            "id": trigger_id, "name": trigger_id, "enabled": True,
            "source": {"kind": "decision_used", "country": "B", "decision_id": decision["id"]},
            "delay_moves": 1, "conditions": [], "action": {"kind": "effects", "effects": [
                {"type": "add_resource", "target": "acting", "resource": "steel", "value": delta}]}})
    assert DecisionWarService(db).select_decision(country="B", number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert len(result.applied_triggers) == 2
    assert result.failed_triggers == []
    assert balance(db, "B") == 100


def test_null_bounds_inherit_defaults_and_coercion_stabilizes_at_commit_and_reload(tmp_path):
    db = world(tmp_path, defaults={"steel": {"min": 0, "max": 500}})
    db.commit(lambda state: state["countries"]["B"].update(resource_caps={
        "steel": {"min": None, "max": "100"}}))
    saved = db.snapshot()
    assert saved["countries"]["B"]["resource_caps"] == {"steel": {"max": 100}}
    assert Database(path=db.path, remote_mirror=None).snapshot() == saved
    record = country(-5, resource_caps={"steel": {"min": None, "max": 100}})
    enforce_caps(record, {"steel": {"min": 0, "max": 500}})
    assert record["resources"]["steel"] == 0


def test_malformed_loaded_country_policy_does_not_overwrite_source_json(tmp_path):
    import json
    db = world(tmp_path)
    raw = db.snapshot()
    raw["countries"]["B"]["resource_caps"] = {"steel": {"min": 200, "max": 100}}
    db.path.write_text(json.dumps(raw))
    disk = db.path.read_bytes()
    with pytest.raises(ValueError):
        Database(path=db.path, remote_mirror=None)
    assert db.path.read_bytes() == disk


def test_unconfigured_country_keeps_legacy_effect_and_omitted_admin_cap_boundaries(tmp_path):
    db = world(tmp_path, defaults={"happiness": {"max": 100}, "steel": {"max": 500}})
    AdminResourceService(db).adjust_many(resource="steel", delta=600)
    assert balance(db, "B") == 100
    assert balance(db, "D") == 650
    # Outside a move, legacy effect bundles historically defer caps; only a
    # country with its own policy opts into the new immediate enforcement.
    db.commit(lambda state: apply_effects(state, {"effects": [
        {"type": "set_resource", "target": {"fixed": "D"}, "resource": "steel", "value": 900}]},
        EvaluationContext("D", 1), caps=state["resource_caps"]))
    assert balance(db, "D") == 900
    MoveService(db).progress(caps={}, expected_move=1)
    assert balance(db, "D") == 500


def test_two_destinations_in_one_campaign_receive_their_own_trade_caps(tmp_path):
    db = world(tmp_path)
    db.commit(lambda state: state["countries"]["D"]["resources"].update(steel=1000))
    for target in ("A", "B"):
        trade = Trade(f"trade-{target}", "D", target, {"steel": 300}, {},
                      {"D": {ord("D"): True}, target: {ord(target): True}}, 1, 100)
        db.commit(lambda state: state["trades"].update({trade.trade_id: trade_to_record(trade)}))
        assert TradeService(db, clock=lambda: 12).execute(trade, caps={}).status == "success"
    assert [balance(db, name) for name in "ABCD"] == [200, 100, 50, 400]
    assert len(db.snapshot()["completed_trades"]) == 2


def test_move_exact_set_country_floor_preserves_requested_and_applied_facts(tmp_path):
    db = world(tmp_path)
    assert edit(db, bounds={"min": 20, "max": 100}) == "updated"
    db.upsert_control_decision("B", {"number": 1, "name": "Set", "effects": [
        {"type": "set_resource", "target": "acting", "resource": "steel", "value": 0}]})
    db.set_control_decision_choice("B", 1, 1)
    MoveService(db).progress(caps={}, expected_move=1)
    assert balance(db, "B") == 20
    fact = next(f for f in db.snapshot()["event_facts"].values() if f["source"]["kind"] == "decision_used")
    assert (fact["payload"]["requested_delta"], fact["payload"]["applied_delta"], fact["payload"]["after"]) == (-50, -30, 20)


def test_opening_trigger_floor_applies_before_next_gain_and_counter(tmp_path):
    db = world(tmp_path)
    assert edit(db, bounds={"min": 20, "max": 100}) == "updated"
    db.add_admin(10)
    for trigger_id, kind, value in (("first", "set_resource", 0), ("second", "add_resource", 100)):
        TriggerService(db).save(actor_user_id=10, candidate={
            "id": trigger_id, "name": trigger_id, "enabled": True,
            "source": {"kind": "opening_move", "country": "B", "move": 2},
            "action": {"kind": "effects", "effects": [
                {"type": kind, "target": "acting", "resource": "steel", "value": value}]}})
    counter = TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Applied steel", "enabled": True,
        "source": {"kind": "resource_gain", "country": "B", "resource": "steel",
                   "pool": "regular", "source_kinds": ["trigger_occurrence"], "threshold": 100,
                   "accumulation": "positive_applied_per_move", "repeat": "each_threshold"},
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "oil", "value": 1}]}}).definition
    MoveService(db).progress(caps={}, expected_move=1)
    assert balance(db, "B") == 100
    assert balance(db, "B", "oil") == 20
    facts = [fact["payload"] for fact in db.snapshot()["event_facts"].values()
             if fact["source"]["kind"] == "trigger_occurrence"]
    assert [(fact["requested_delta"], fact["applied_delta"], fact["after"])
            for fact in facts] == [(-50, -30, 20), (100, 80, 100)]
    assert not any(item["trigger"]["id"] == counter["id"]
                   for item in db.snapshot()["trigger_occurrences"].values())
