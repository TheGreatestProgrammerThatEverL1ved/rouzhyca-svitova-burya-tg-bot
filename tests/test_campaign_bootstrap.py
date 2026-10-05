"""Generic campaign startup fixtures; no production dossier or remote services."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from bot.application.triggers import TriggerService
from bot.campaign_bootstrap import campaign_evidence
from bot.config import BotConfig, SUPPORTED_MODIFIER_KEYS, load_config
from bot.database import DEFAULT_DB, Database, initialise_from_config
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.telegram.auth import bootstrap_roles

FIXTURE = Path(__file__).parent / "fixtures" / "campaign_bootstrap.json"


def config_payload():
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


@pytest.fixture
def config():
    return BotConfig(**config_payload())


@pytest.fixture
def db(tmp_path):
    database = Database(path=tmp_path / "database.json", remote_mirror=None)
    database.commit(lambda state: None)
    return database


def restart(config, db):
    reloaded = Database(path=db.path, remote_mirror=None)
    assert initialise_from_config(config, reloaded) == "already_applied"
    return reloaded


def test_complete_bundle_receipt_and_config_reload(config, db):
    assert initialise_from_config(config, db) == "applied"
    state = db.snapshot()
    country = state["countries"]["Alpha"]
    assert country["national_goal"] == "A complete goal"
    assert country["cap_exempt"] == {"divisions": 3, "ships": 2}
    assert country["extra_resources"] == {"influence": 2}
    assert country["disabled_resources"] == ["shipyards"]
    assert country["can_trade"] is False
    assert country["resource_caps"] == {"steel": {"max": 20}}
    assert country["modifiers"]["factory_production"] == 1.25
    assert country["deals"][0]["outputs"] == {"steel": 2}
    assert country["description"] == "Manual narrative"
    assert country["flag"] == "🏳️" and country["name"] == "Alpha"
    decision = state["control_decisions"]["Alpha"][0]
    assert decision["id"] == "alpha-choice" and decision["revision"] == 1
    assert len(decision["player_branch"]["options"]) == 2
    assert decision["approval_stages"][0]["country"] == "Beta"
    assert state["spirits"]["alpha-spirit"]["id"] == "alpha-spirit"
    assert state["trigger_definitions"]["followup"]["source"]["decision_id"] == "alpha-choice"
    assert state["campaign_bootstrap_receipt"] == {"dataset_id": "generic-fixture:v1"}
    assert json.loads(db.path.read_text()) == state
    before = db.path.read_bytes()
    assert initialise_from_config(config, db) == "already_applied"
    assert db.snapshot() == state and db.path.read_bytes() == before
    assert restart(config, db).snapshot() == state
    assert db.path.read_bytes() == before


def test_runtime_settings_and_roles_are_benign(config, db):
    config.admins = [7]
    config.sysadmins = [8]
    RuntimeConfig(config, db, I18nManager(config)).initialise()
    bootstrap_roles(config, db)
    db.set_registration_password("operator")
    db.update(lambda state: state.update(
        resource_caps={"happiness": {"max": 99}},
        seed_metadata={"settings": {"registration_password": "operator"}},
    ))
    assert campaign_evidence(db.snapshot()) == []
    assert initialise_from_config(config, db) == "applied"
    state = db.snapshot()
    assert state["settings"]["registration_password"] == "operator"
    assert state["resource_caps"]["happiness"] == {"min": 0, "max": 99}
    assert state["admins"] == [7] and state["sysadmins"] == [8]


@pytest.mark.parametrize("move", [1, 7])
def test_existing_campaign_is_unchanged(config, db, move, caplog):
    db.create_country("Existing", {"resources": {"money": 321}})
    db.update(lambda state: state["global_variables"].update(move_number=move))
    state, disk = db.snapshot(), db.path.read_bytes()
    assert initialise_from_config(config, db) == "existing_campaign"
    assert db.snapshot() == state and db.path.read_bytes() == disk
    assert "Existing campaign / bootstrap not applied" in caplog.text
    assert not state["control_decisions"] and not state["spirits"] and not state["trigger_definitions"]


@pytest.mark.parametrize("field", [
    "countries", "players", "trades", "trade_history", "completed_trades",
    "event_facts", "control_decisions", "control_decision_choices",
    "resolutions", "spirits", "retired_spirit_ids", "trigger_definitions",
    "trigger_occurrences", "trigger_counter_progress", "scheduled_campaign_effects",
    "campaign_modifiers", "wars", "long_war_penalty_receipts", "wt_threshold_receipts",
    "spirit_timer_anchors", "future_gameplay_extension",
])
def test_each_campaign_collection_blocks_freshness(field):
    state = deepcopy(DEFAULT_DB)
    state[field] = {"evidence": True}
    assert field in campaign_evidence(state)


@pytest.mark.parametrize("field,value", [
    ("control_decision_history", {"legacy_counts": {"Deleted": {"1": 1}}, "uses": []}),
    ("global_variables", {"move_number": 7, "tension": 0}),
    ("global_variables", {"move_number": 1, "tension": 1}),
    ("world_war", 1), ("sequence", {"trade_id": 2, "war_id": 0, "event_fact_id": 0, "trade_completion_id": 0}),
    ("event_fact_coverage", {"status": "incomplete_before_cutover", "cutover_move": 1, "cutover_sequence": 0}),
    ("completed_trade_coverage", {"status": "incomplete_before_cutover", "cutover_at": 123}),
])
def test_progress_history_and_cutovers_are_campaign_evidence(field, value):
    state = deepcopy(DEFAULT_DB)
    state[field] = value
    assert field in campaign_evidence(state)


@pytest.mark.parametrize("played", [False, True])
def test_deleting_all_countries_does_not_erase_campaign_evidence(config, db, played):
    db.create_country("Deleted", {"resources": {"money": 100}})
    if played:
        db.add_admin(7)
        assert TriggerService(db).initialize_campaign(actor_user_id=7) == "initialized"
    db.delete_country("Deleted")
    reloaded = Database(path=db.path, remote_mirror=None)
    before, disk = reloaded.snapshot(), db.path.read_bytes()
    assert not before["countries"]
    assert before["campaign_state_seen"] is True
    assert initialise_from_config(config, reloaded) == "existing_campaign"
    assert reloaded.snapshot() == before and db.path.read_bytes() == disk


def test_bootstrapped_country_delete_and_admin_edits_survive(config, db):
    initialise_from_config(config, db)
    db.delete_country("Beta")
    db.update(lambda state: state["countries"]["Alpha"].update(
        resource_caps={"steel": {"max": 17}}, can_trade=True,
        resources={"money": 456}))
    before = db.snapshot()
    assert restart(config, db).snapshot() == before
    assert "Beta" not in before["countries"]


@pytest.mark.parametrize("collection,key", [
    ("control_decisions", "Alpha"), ("spirits", "alpha-spirit"),
    ("trigger_definitions", "opening"),
])
@pytest.mark.parametrize("action", ["edit", "delete"])
def test_definition_admin_changes_survive(config, db, collection, key, action):
    initialise_from_config(config, db)

    def change(state):
        records = state[collection]
        if action == "delete":
            records.pop(key)
        else:
            record = records[key][0] if collection == "control_decisions" else records[key]
            record.update(name="Admin edited", revision=2)
    db.commit(change)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert restart(config, db).snapshot() == before
    assert db.path.read_bytes() == disk


@pytest.mark.parametrize("change", [
    lambda b: b["trigger_definitions"]["opening"].update(enabled="yes"),
    lambda b: b["spirits"]["alpha-spirit"].update(active="yes"),
    lambda b: b["control_decisions"]["Alpha"][0].update(effects=[{"type": "unknown"}]),
    lambda b: b["control_decisions"]["Alpha"][0].update(player_branch={"options": []}),
    lambda b: b["control_decisions"]["Alpha"][0].update(conditions=["unsupported"]),
    lambda b: b["control_decisions"]["Alpha"].append(deepcopy(b["control_decisions"]["Alpha"][0])),
    lambda b: b["control_decisions"]["Beta"][0].update(id="alpha-choice"),
    lambda b: b["spirits"]["alpha-spirit"].update(id="wrong-key"),
    lambda b: b["trigger_definitions"]["opening"].update(id="wrong-key"),
    lambda b: b["countries"].append(deepcopy(b["countries"][0])),
    lambda b: b["countries"][0]["deals"].append(deepcopy(b["countries"][0]["deals"][0])),
    lambda b: b["countries"][0]["resources"].update({"cap_exempt.divisions": 3}),
    lambda b: b["countries"][0].update(modifiers={"factory_production": float("nan")}),
])
def test_invalid_bundle_has_zero_writes(config, db, change, monkeypatch):
    payload = config_payload()
    change(payload["campaign_bootstrap"])
    before, disk = db.snapshot(), db.path.read_bytes()
    writes = []
    monkeypatch.setattr(db._store, "save", lambda state: writes.append(state))
    with pytest.raises(ValueError):
        initialise_from_config(BotConfig(**payload), db)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert writes == []


@pytest.mark.parametrize("change", [
    lambda b: b["trigger_definitions"]["opening"]["source"].update(country="Missing"),
    lambda b: b["trigger_definitions"]["followup"]["source"].update(decision_id="Missing"),
    lambda b: b["trigger_definitions"]["followup"]["source"].update(country="Beta"),
    lambda b: b["trigger_definitions"]["tick"]["source"].update(spirit_id="Missing"),
    lambda b: b["trigger_definitions"]["tick"]["source"].update(spirit_id="alpha-spirit"),
    lambda b: b["spirits"]["alpha-spirit"].update(country="Missing"),
    lambda b: b["control_decisions"]["Alpha"][0]["approval_stages"][0].update(country="Missing"),
    lambda b: b["control_decisions"]["Alpha"][0]["player_branch"]["options"][1]["effects"][0].update(target={"fixed": "Missing"}),
    lambda b: b["control_decisions"]["Alpha"][0].update(conditions=[{"spirit": {"id": "Missing", "state": "active"}}]),
    lambda b: b["control_decisions"]["Alpha"][0].update(conditions=[{"decision": {"country": "acting", "number": 1, "test": "used", "definition_id": "Missing"}}]),
    lambda b: b["control_decisions"]["Alpha"][0].update(country_resource_changes={"Missing": {"money": 1}}),
])
def test_invalid_cross_reference_is_atomic(config, db, change):
    payload = config_payload()
    change(payload["campaign_bootstrap"])
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError):
        initialise_from_config(BotConfig(**payload), db)
    assert db.snapshot() == before and db.path.read_bytes() == disk


def test_storage_failure_rolls_back_and_retry_commits_once(config, db, monkeypatch):
    before, disk = db.snapshot(), db.path.read_bytes()
    original = db._store.save
    writes = []

    def fail(state):
        writes.append(deepcopy(state))
        raise OSError("write failed")
    monkeypatch.setattr(db._store, "save", fail)
    with pytest.raises(OSError, match="write failed"):
        initialise_from_config(config, db)
    assert len(writes) == 1
    assert writes[0]["campaign_bootstrap_receipt"] == {"dataset_id": config.campaign_bootstrap.dataset_id}
    assert set(writes[0]["countries"]) == {"Alpha", "Beta"}
    assert writes[0]["spirits"] and writes[0]["control_decisions"] and writes[0]["trigger_definitions"]
    assert db.snapshot() == before and db.path.read_bytes() == disk
    monkeypatch.setattr(db._store, "save", original)
    assert initialise_from_config(config, db) == "applied"
    assert initialise_from_config(config, db) == "already_applied"


def test_atomic_file_replace_failure(config, db, monkeypatch):
    import os
    before, disk = db.snapshot(), db.path.read_bytes()
    original = os.replace
    monkeypatch.setattr(os, "replace", lambda *args: (_ for _ in ()).throw(OSError("replace failed")))
    with pytest.raises(OSError, match="replace failed"):
        initialise_from_config(config, db)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    monkeypatch.setattr(os, "replace", original)
    assert initialise_from_config(config, db) == "applied"


def test_dataset_mismatch_is_non_mutating(config, db, caplog):
    initialise_from_config(config, db)
    before, disk = db.snapshot(), db.path.read_bytes()
    config.campaign_bootstrap.dataset_id = "generic-fixture:v2"
    assert initialise_from_config(config, db) == "dataset_mismatch"
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert "dataset mismatch" in caplog.text


def test_bootstrap_emits_no_gameplay_and_explicit_opening_still_works(config, db):
    initialise_from_config(config, db)
    state = db.snapshot()
    for key in ("event_facts", "trigger_occurrences", "trigger_counter_progress", "spirit_timer_anchors"):
        assert state[key] == {}
    assert state["event_fact_coverage"] == DEFAULT_DB["event_fact_coverage"]
    assert state["sequence"] == DEFAULT_DB["sequence"]
    assert state["countries"]["Alpha"]["resources"]["money"] == 100
    db.add_admin(7)
    service = TriggerService(db)
    assert service.initialize_campaign(actor_user_id=7) == "initialized"
    assert db.snapshot()["countries"]["Alpha"]["resources"]["money"] == 107
    assert len(db.snapshot()["trigger_occurrences"]) == 1
    assert service.initialize_campaign(actor_user_id=7) == "already_initialized"
    assert db.snapshot()["countries"]["Alpha"]["resources"]["money"] == 107


def test_concurrent_startups_install_once(config, db):
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: initialise_from_config(config, db), range(2)))
    assert sorted(results) == ["already_applied", "applied"]
    assert restart(config, db).snapshot() == db.snapshot()


def test_fake_r2_restore_protects_existing_campaign(config, tmp_path):
    class Mirror:
        def download_to_file(self, key, path):
            state = deepcopy(DEFAULT_DB)
            state["global_variables"]["move_number"] = 7
            path.write_text(json.dumps(state), encoding="utf-8")
            return True

        def upload_file(self, path, key):
            return True
    database = Database(path=tmp_path / "restored.json", remote_mirror=Mirror())
    before, disk = database.snapshot(), database.path.read_bytes()
    assert initialise_from_config(config, database) == "existing_campaign"
    assert database.snapshot() == before and database.path.read_bytes() == disk
    assert database.shutdown_remote(1)


@pytest.mark.parametrize("field", ["seed_countries", "seed_players", "seed_global_variables"])
def test_campaign_and_legacy_seeds_cannot_mix(field):
    payload = config_payload()
    payload[field] = {"seed_countries": ["Alpha"], "seed_players": [{"user_id": 1}],
                      "seed_global_variables": {"tension": 0}}[field]
    with pytest.raises(ValidationError, match="legacy gameplay seeds"):
        BotConfig(**payload)


def test_invalid_bootstrap_config_loader_does_not_replace_config(tmp_path, monkeypatch):
    payload = config_payload()
    payload["campaign_bootstrap"]["dataset_id"] = ""
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    disk = path.read_bytes()
    monkeypatch.setenv("BOT_TOKEN", "offline-test")
    with pytest.raises(ValidationError):
        load_config(path)
    assert path.read_bytes() == disk


def test_structured_conditions_runtime_slots_and_resolution_templates(db):
    payload = config_payload()
    bundle = payload["campaign_bootstrap"]
    entry = bundle["control_decisions"]["Alpha"][0]
    entry["conditions"] = [{"all": [
        {"decision": {"country": "acting", "number": 1, "test": "not_used", "definition_id": "alpha-choice"}},
        {"compare": {"left": {"resource": {"country": "acting", "name": "money"}},
                     "op": ">=", "right": {"number": 0}}},
        {"not": {"war": {"country": "acting", "with": {"fixed": "Beta"}}}},
    ]}]
    slot = {"kind": "country", "bindings": ["target"], "min": 1, "max": 1, "allow_self": False}
    effect = {"type": "add_resource", "target": {"binding": "target"}, "resource": "money", "value": 5}
    bundle["control_decisions"]["Beta"].append({
        "id": "targeted", "revision": 1, "number": 2, "name": "Targets",
        "target_slots": [slot], "resolution_effects": [effect],
    })
    bundle["trigger_definitions"]["opening"]["action"] = {
        "kind": "resolution", "title": "Opening choice", "description": "Generic",
        "stages": [{"id": "choice", "kind": "choice", "scope": {"kind": "country", "country": "Beta"},
                    "options": [{"id": "a", "label": "A", "result": "success", "effects": []},
                                {"id": "b", "label": "B", "result": "failure", "effects": []}]}],
    }
    config = BotConfig(**payload)
    assert initialise_from_config(config, db) == "applied"
    assert restart(config, db).snapshot() == db.snapshot()
    assert db.snapshot()["control_decisions"]["Beta"][1]["resolution_effects"] == [effect]


@pytest.mark.parametrize("condition", [
    "Missing.money >= 0", "at war with Missing",
    {"decision": {"country": "acting", "number": 99, "test": "used"}},
    {"compare": {"left": {"resource": {"country": {"fixed": "Missing"}, "name": "money"}},
                 "op": ">", "right": {"number": 0}}},
])
def test_all_condition_country_references_checked_before_write(db, condition):
    payload = config_payload()
    payload["campaign_bootstrap"]["control_decisions"]["Alpha"][0]["conditions"] = [condition]
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError):
        initialise_from_config(BotConfig(**payload), db)
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("country_change", [
    {"cap_exempt": {"divisions": -1}},
    {"resource_caps": {"steel": {"min": 10, "max": 5}}},
    {"resource_caps": {"steel": {"per_resource": {"money": 1}}}},
    {"name": "Non-player country"},
    {"deals": [{"id": "invalid", "inputs": {"money": 0}, "outputs": {"steel": 1}}]},
])
def test_invalid_country_config_does_not_mutate_db(db, country_change):
    payload = config_payload()
    payload["campaign_bootstrap"]["countries"][0].update(country_change)
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError):
        initialise_from_config(BotConfig(**payload), db)
    assert db.snapshot() == before and db.path.read_bytes() == disk


def test_legacy_deleted_seed_still_restored(db):
    config = BotConfig(bot_token="offline", countries=[{"name": "Legacy", "flag": "🏳️", "resources": {}}],
                       seed_countries=["Legacy"])
    initialise_from_config(config, db)
    db.delete_country("Legacy")
    initialise_from_config(config, db)
    assert "Legacy" in db.snapshot()["countries"]


def test_existing_persisted_country_load_retains_deletion_evidence(config, tmp_path):
    path = tmp_path / "database.json"
    state = deepcopy(DEFAULT_DB)
    state["countries"] = {"Old": {"name": "Old", "resources": {}}}
    path.write_text(json.dumps(state), encoding="utf-8")
    database = Database(path=path, remote_mirror=None)
    database.delete_country("Old")
    reloaded = Database(path=path, remote_mirror=None)
    assert reloaded.snapshot()["campaign_state_seen"] is True
    assert initialise_from_config(config, reloaded) == "existing_campaign"


def test_empty_definition_collections_are_reload_stable(db):
    payload = config_payload()
    bundle = payload["campaign_bootstrap"]
    bundle.update(control_decisions={"Alpha": []}, spirits={}, trigger_definitions={})
    config = BotConfig(**payload)
    assert initialise_from_config(config, db) == "applied"
    before, disk = db.snapshot(), db.path.read_bytes()
    assert before["control_decisions"] == {}
    assert restart(config, db).snapshot() == before
    assert db.path.read_bytes() == disk


@pytest.mark.parametrize("receipt", [None, {}, {"dataset_id": ""}, {"dataset_id": "a", "extra": True}])
def test_malformed_persisted_receipt_is_not_silently_rebootstrap(config, tmp_path, receipt):
    path = tmp_path / "database.json"
    state = deepcopy(DEFAULT_DB)
    state["campaign_bootstrap_receipt"] = receipt
    path.write_text(json.dumps(state), encoding="utf-8")
    disk = path.read_bytes()
    with pytest.raises(ValueError, match="bootstrap receipt"):
        Database(path=path, remote_mirror=None)
    assert path.read_bytes() == disk


def test_duplicate_json_collection_keys_fail_closed(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    raw = FIXTURE.read_text(encoding="utf-8").replace(
        '"dataset_id": "generic-fixture:v1",',
        '"dataset_id": "generic-fixture:v1", "dataset_id": "other:v1",',
    )
    path.write_text(raw, encoding="utf-8")
    monkeypatch.setenv("BOT_TOKEN", "offline-test")
    with pytest.raises(ValueError, match="duplicate campaign configuration key"):
        load_config(path)
    assert path.read_text(encoding="utf-8") == raw


def test_unknown_decision_field_is_not_dropped(db):
    payload = config_payload()
    payload["campaign_bootstrap"]["control_decisions"]["Alpha"][0]["mistyped_effects"] = []
    before, disk = db.snapshot(), db.path.read_bytes()
    with pytest.raises(ValueError, match="unknown bootstrap Decision fields"):
        initialise_from_config(BotConfig(**payload), db)
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("country_change,field", [
    ({"unsupported": True}, "country"),
    ({"national_goall": "typo"}, "country"),
    ({"modifiers": {"unsupported": 1.25}}, "modifier"),
    ({"modifiers": {"factory_productionn": 1.25}}, "modifier"),
    ({"modifiers": {"income_multiplier": 1.25}}, "modifier"),
    ({"deals": [{"id": "bad", "inputs": {"money": 5}, "outputs": {"steel": 1},
                 "unsupported": True}]}, "Deal"),
    ({"deals": [{"id": "bad", "inputs": {"money": 5}, "outputs": {"steel": 1},
                 "max_per_movee": 2}]}, "Deal"),
    ({"deals": [{"id": "bad", "resource": "steel", "price_per_unit": 5,
                 "unsupported": True}]}, "Deal"),
    ({"deals": [{"id": "bad", "resource": "steel", "price_per_unitt": 5}]}, "Deal"),
])
@pytest.mark.parametrize("loader", ["direct", "file"])
def test_unknown_bootstrap_country_fields_fail_before_write(
    db, tmp_path, monkeypatch, country_change, field, loader,
):
    payload = config_payload()
    country = payload["campaign_bootstrap"]["countries"][-1]
    country.update(deepcopy(country_change))
    if "deals" in country_change:
        country["deals"].insert(0, {"id": "valid", "resource": "oil", "price_per_unit": 2})
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    config_disk, config_inode = path.read_bytes(), path.stat().st_ino
    before, disk = db.snapshot(), db.path.read_bytes()
    writes = []
    monkeypatch.setenv("BOT_TOKEN", "offline-test")
    monkeypatch.setattr(db._store, "save", lambda state: writes.append(state))
    with pytest.raises(ValidationError, match=f"unknown bootstrap {field} fields"):
        config = BotConfig(**payload) if loader == "direct" else load_config(path)
        initialise_from_config(config, db)
    assert writes == []
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert path.read_bytes() == config_disk and path.stat().st_ino == config_inode


@pytest.mark.parametrize("deal", [
    {"id": "exchange", "label": " Exchange ", "inputs": {"money": 5},
     "outputs": {"steel": 1}, "max_per_move": 3, "revision": 2},
    {"id": "exchange", "label": " Exchange ", "resource": "steel",
     "price_per_unit": "5", "max_per_move": "3", "revision": "2"},
])
def test_bootstrap_deal_formats_preserve_normalization_and_reload(db, deal):
    payload = config_payload()
    payload["campaign_bootstrap"]["countries"][0]["deals"] = [deal]
    config = BotConfig(**payload)
    assert initialise_from_config(config, db) == "applied"
    assert db.snapshot()["countries"]["Alpha"]["deals"] == [{
        "id": "exchange", "label": "Exchange", "inputs": {"money": 5},
        "outputs": {"steel": 1}, "max_per_move": 3, "revision": 2,
    }]
    assert restart(config, db).snapshot() == db.snapshot()


def test_bootstrap_all_canonical_modifiers_preserve_values(db):
    payload = config_payload()
    modifiers = {key: 1.25 for key in SUPPORTED_MODIFIER_KEYS}
    payload["campaign_bootstrap"]["countries"][0]["modifiers"] = modifiers
    config = BotConfig(**payload)
    assert initialise_from_config(config, db) == "applied"
    assert db.snapshot()["countries"]["Alpha"]["modifiers"] == modifiers
    assert restart(config, db).snapshot() == db.snapshot()


@pytest.mark.parametrize("change,error", [
    (lambda country: list(country.items()) + [("national_goall", "typo")], "country must be a mapping"),
    (lambda country: dict(country, modifiers=[("factory_productionn", 1.25)]), "modifiers must be a mapping"),
    (lambda country: dict(country, deals=iter([
        {"id": "bad", "inputs": {"money": 5}, "outputs": {"steel": 1}, "unsupported": True},
    ])), "deals must be a list"),
])
def test_bootstrap_raw_shapes_cannot_bypass_field_validation(change, error):
    payload = config_payload()
    countries = payload["campaign_bootstrap"]["countries"]
    countries[0] = change(countries[0])
    with pytest.raises(ValidationError, match=error):
        BotConfig(**payload)


@pytest.mark.parametrize("loader", ["direct", "file"])
@pytest.mark.parametrize("seeded", [False, True])
def test_legacy_country_unknown_fields_and_alias_remain_compatible(
    db, tmp_path, monkeypatch, loader, seeded,
):
    payload = {
        "bot_token": "offline-test",
        "countries": [{
            "name": "Legacy", "flag": "🏳️", "resources": {"money": 20},
            "national_goall": "ignored", "unsupported": True,
            "modifiers": {"income_multiplier": 1.25, "factory_productionn": 2},
            "deals": [
                {"id": "canonical", "inputs": {"money": 5}, "outputs": {"steel": 1},
                 "unsupported": True},
                {"id": "compatibility", "resource": "oil", "price_per_unit": 3,
                 "unsupported": True},
            ],
        }],
        "seed_countries": ["Legacy"] if seeded else [],
    }
    path = tmp_path / "legacy.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    disk = path.read_bytes()
    monkeypatch.setenv("BOT_TOKEN", "offline-test")
    config = BotConfig(**payload) if loader == "direct" else load_config(path)
    template = config.countries[0]
    assert template.national_goal == ""
    assert template.modifiers.factory_production == 1.25
    assert template.deals[0].outputs == {"steel": 1}
    assert template.deals[1].inputs == {"money": 3}
    assert "unsupported" not in template.dict()
    assert path.read_bytes() == disk
    initialise_from_config(config, db)
    if seeded:
        country = db.snapshot()["countries"]["Legacy"]
        assert country["modifiers"]["factory_production"] == 1.25
        db.delete_country("Legacy")
        initialise_from_config(config, db)
        assert db.snapshot()["countries"]["Legacy"] == country
    else:
        assert db.snapshot()["countries"] == {}


def test_bootstrap_schema_words_remain_opaque_data_names(db):
    payload = config_payload()
    country = payload["campaign_bootstrap"]["countries"][0]
    names = {"country": 2, "decision": 3, "spirit_id": 4}
    narrative = 'national_goall and factory_productionn are narrative; {"unsupported": true}'
    country.update(description=narrative, national_goal=narrative)
    country["extra_resources"].update(names)
    country["deals"] = [{"id": "names", "label": narrative,
                         "inputs": {"country": 1}, "outputs": {"decision": 1, "spirit_id": 1}}]
    config = BotConfig(**payload)
    assert initialise_from_config(config, db) == "applied"
    stored = db.snapshot()["countries"]["Alpha"]
    assert stored["description"] == stored["national_goal"] == narrative
    assert all(stored["extra_resources"][name] == amount for name, amount in names.items())
    assert stored["deals"][0]["outputs"] == {"decision": 1, "spirit_id": 1}
    assert restart(config, db).snapshot() == db.snapshot()


def test_resource_and_narrative_names_do_not_become_structural_references(db):
    payload = config_payload()
    bundle = payload["campaign_bootstrap"]
    bundle["countries"][0]["extra_resources"].update(spirit_id=2, decision=3, country=4)
    entry = bundle["control_decisions"]["Alpha"][0]
    entry["resource_changes"] = {"spirit_id": 1, "decision": 1, "country": 1}
    entry["country_resource_changes"] = {"Beta": {"spirit_id": 1}}
    entry["description"] = "Keep resource references as ordinary currency names"
    config = BotConfig(**payload)
    assert initialise_from_config(config, db) == "applied"
    assert restart(config, db).snapshot() == db.snapshot()


def test_bootstrap_counter_progress_is_atomic_and_reload_preserves_it(tmp_path, monkeypatch):
    from bot.application.admin_resources import AdminResourceService
    from bot.domain.trigger_counters import valid_progress
    data = config_payload()
    data['campaign_bootstrap']['trigger_definitions']['counter'] = {
        'id':'counter', 'revision':1, 'name':'Counter', 'enabled':True,
        'source': {'kind':'resource_gain', 'country':'Alpha', 'resource':'happiness',
                   'pool':'regular', 'source_kinds':['admin_resource'], 'threshold':10,
                   'accumulation':'positive_requested_per_move', 'repeat':'each_threshold'},
        'action': {'kind':'effects', 'effects':[{'type':'add_resource', 'target':'acting',
                                               'resource':'money', 'value':1}]}}
    config = BotConfig(**data)
    db = Database(path=tmp_path/'campaign.json', remote_mirror=None)
    before = db.snapshot()
    assert not db.path.exists()
    original_save = db._store.save
    attempted = []

    def fail_save(state):
        attempted.append(deepcopy(state))
        raise OSError('counter installation failed')

    monkeypatch.setattr(db._store, 'save', fail_save)
    with pytest.raises(OSError, match='counter installation failed'):
        initialise_from_config(config,db)
    assert len(attempted)==1
    assert valid_progress(attempted[0]['trigger_counter_progress']['counter'])
    assert attempted[0]['campaign_bootstrap_receipt']['dataset_id']==config.campaign_bootstrap.dataset_id
    assert db.snapshot()==before and not db.path.exists()
    monkeypatch.setattr(db._store, 'save', original_save)
    assert initialise_from_config(config,db) == 'applied'
    progress = db.snapshot()['trigger_counter_progress']['counter']
    assert valid_progress(progress) and progress['total'] == 0
    assert not db.snapshot()['event_facts']
    AdminResourceService(db).adjust_single(country='Alpha',resource='happiness',delta=10)
    assert db.snapshot()['trigger_counter_progress']['counter']['total'] == 1
    assert db.snapshot()['countries']['Alpha']['resources']['money'] == 101
    state = db.snapshot()
    assert restart(config,db).snapshot() == state
