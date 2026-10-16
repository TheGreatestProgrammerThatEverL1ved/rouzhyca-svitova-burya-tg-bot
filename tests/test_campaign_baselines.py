"""Source fidelity, pristine snapshots and executable fictional seed mechanics."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import CountryService, DecisionWarService, MoveService, ResolutionService, TradeService, TriggerService
from bot.application.wt_rules import WtRuleService
from bot.campaign_baseline import build_campaign_baseline
from bot.campaign_bootstrap import validated_bundle
from bot.config import BotConfig
from bot.database import DEFAULT_DB, Database, initialise_from_config
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.trigger_counters import new_progress
from bot.domain.triggers import COUNTER_KINDS
from bot.showcase import SHOWCASE_SEED, load_showcase_seed
from test_test_mode import _environment, main

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "docs/Games/Third-Svitova-Burya-1910/database.json"
NAMES = ("Gryffindor", "Slytherin", "Ravenclaw", "Hufflepuff", "Death Eaters", "Ministry of Magic")


def _assert_pristine(payload):
    for field in ("players", "admins", "sysadmins", "trades", "trade_history", "completed_trades", "event_facts",
                  "control_decision_choices", "control_decision_history", "resolutions", "trigger_occurrences", "wars",
                  "long_war_penalty_receipts", "wt_threshold_receipts", "sequence", "spirit_timer_anchors",
                  "event_fact_coverage", "completed_trade_coverage", "global_variables", "world_war"):
        assert payload[field] == DEFAULT_DB[field], field
    assert not payload["settings"]["registration_password"]
    assert not payload["settings"]["pending_trade_broadcasts"]
    assert all(not record["players"] for record in payload["countries"].values())
    assert payload["trigger_counter_progress"] == {
        key: new_progress(payload, definition["revision"])
        for key, definition in payload["trigger_definitions"].items()
        if definition["source"]["kind"] in COUNTER_KINDS}


def test_1910_baseline_is_reproducible_canonical_pristine_and_once_only(tmp_path, monkeypatch):
    monkeypatch.setattr("bot.database.R2Storage.from_env", Mock(side_effect=AssertionError("remote discovery")))
    raw = json.loads((ROOT / "config.json").read_text())
    raw.update(bot_token="offline", admins=[999], sysadmins=[888], registration_password="do-not-persist")
    config = BotConfig.parse_obj(raw)
    expected = json.loads(BASELINE.read_text())
    generated = build_campaign_baseline(config)
    assert generated == expected == build_campaign_baseline(config)
    assert BASELINE.read_text() == json.dumps(generated, ensure_ascii=False, indent=2) + "\n"
    _assert_pristine(expected)
    definitions = validated_bundle(config, generated["resource_caps"])
    for key, entries in definitions.items():
        assert generated[key] == entries
    assert (len(generated["countries"]), sum(map(len, generated["control_decisions"].values())),
            len(generated["spirits"]), len(generated["trigger_definitions"]),
            sum(len(record["deals"]) for record in generated["countries"].values())) == (18, 202, 38, 17, 10)
    db = Database(path=tmp_path / "1910.json", remote_mirror=None)
    db.replace_data(expected)
    content = db.path.read_bytes()
    assert initialise_from_config(config, db) == "already_applied"
    assert db.snapshot() == expected and db.path.read_bytes() == content
    assert Database(path=db.path, remote_mirror=None).snapshot() == expected
    assert not db.snapshot()["event_facts"]  # Loading does not initialize opening move.
    assert generated["countries"]["Великобританія"]["resources"]["money"] == 150
    assert generated["countries"]["Великобританія"]["resources"]["factories"] == 2
    assert generated["countries"]["США"]["can_trade"] is False
    assert not generated["countries"]["УНР"]["resource_caps"].get("steel")
    assert not generated["countries"]["Угорщина"]["resource_caps"].get("steel")


def test_showcase_schema_pristine_stable_id_inventory_and_config_independence(tmp_path):
    payload = load_showcase_seed()
    _assert_pristine(payload)
    assert tuple(payload["countries"]) == (*NAMES[:4], NAMES[5], NAMES[4])
    assert payload["campaign_bootstrap_receipt"] == {"dataset_id": "hogwarts-showcase-v2"}
    assert sum(map(len, payload["control_decisions"].values())) == 18
    assert len(payload["spirits"]) == 7 and len(payload["trigger_definitions"]) == 11
    assert {entry["id"] for entry in payload["scheduled_campaign_effects"]} == {"ministry-apprentice-aid"}
    assert {entry["id"] for entry in payload["campaign_modifiers"]} == {"ravenclaw-peace-economy"}
    source = SHOWCASE_SEED.read_bytes()
    db = Database(path=tmp_path / "showcase.json", remote_mirror=None)
    db.replace_data(payload)
    assert db.snapshot() == payload
    assert Database(path=db.path, remote_mirror=None).snapshot() == payload
    assert SHOWCASE_SEED.read_bytes() == source
    for country, record in payload["countries"].items():
        assert record["description"] and record["national_goal"]
        assert set(record["resources"]) == {"money", "happiness", "factories", "military_factories", "shipyards",
                                             "divisions", "ships", "steel", "oil"}
        assert set(record["extra_resources"]) == {"mana", "influence"}
        assert record["cap_exempt"] == {"divisions": 2, "ships": 1}
    campaign = json.loads(BASELINE.read_text())
    assert set(payload["countries"]).isdisjoint(campaign["countries"])
    assert set(payload["spirits"]).isdisjoint(campaign["spirits"])


@pytest.mark.parametrize("corruption", ["player", "history", "reference", "counter", "schedule", "duplicate", "opening"])
def test_showcase_source_rejects_nonpristine_or_invalid_definitions(tmp_path, monkeypatch, corruption):
    payload = load_showcase_seed()
    if corruption == "player":
        payload["countries"][NAMES[0]]["players"] = [123]
    elif corruption == "history":
        payload["control_decision_history"]["legacy_counts"] = {NAMES[0]: {"1": 1}}
    elif corruption == "reference":
        payload["trigger_definitions"]["hufflepuff-delayed-grant"]["source"]["decision_id"] = "missing"
    elif corruption == "counter":
        payload["trigger_counter_progress"]["slytherin-forge-counter"]["total"] = 1
    elif corruption == "schedule":
        payload["scheduled_campaign_effects"][0]["target_countries"] = ["Missing"]
    elif corruption == "duplicate":
        payload["campaign_modifiers"].append(deepcopy(payload["campaign_modifiers"][0]))
    else:
        payload["event_facts"] = {"fake-opening": {"kind": "move_opened"}}
    path = tmp_path / "bad-seed.json"
    path.write_text(json.dumps(payload))
    monkeypatch.setattr("bot.showcase.SHOWCASE_SEED", path)
    with pytest.raises((ValueError, KeyError)):
        load_showcase_seed()


@pytest.fixture
def showcase(tmp_path):
    db = Database(path=tmp_path / "showcase.json", remote_mirror=None)
    db.replace_data(load_showcase_seed())
    db.add_sysadmin(91)
    for actor, name in enumerate(NAMES, 11):
        db.register_player(actor)
        db.add_player_country(actor, name)
    return db


def _use(db, country, number):
    assert DecisionWarService(db).select_decision(country=country, number=number).status == "saved"
    return MoveService(db).progress(caps=db.get_resource_caps(),
                                    expected_move=db.snapshot()["global_variables"]["move_number"])


def _respond(service, record, actor, option):
    stage = record["stages"][record["current_stage"]]
    return service.respond(resolution_id=record["id"], expected_revision=record["revision"],
                           stage_id=stage["id"], expected_stage_revision=record["stage_revision"],
                           option_id=option, actor_user_id=actor)


def _pending(db, country):
    return next(record for record in db.snapshot()["resolutions"].values()
                if record["source"]["country"] == country and record["status"] == "pending")


def test_immediate_conditional_repeatable_decisions_and_opening_once(showcase):
    db = showcase
    assert TriggerService(db).initialize_campaign(actor_user_id=11) == "unauthorized"
    assert TriggerService(db).initialize_campaign(actor_user_id=91) == "initialized"
    assert db.snapshot()["countries"][NAMES[0]]["extra_resources"]["mana"] == 20
    assert TriggerService(db).initialize_campaign(actor_user_id=91) == "already_initialized"
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()
    before_money = db.snapshot()["countries"][NAMES[0]]["resources"]["money"]
    _use(db, NAMES[0], 1)
    assert db.snapshot()["countries"][NAMES[0]]["extra_resources"]["mana"] == 16
    assert db.snapshot()["countries"][NAMES[0]]["resources"]["money"] == before_money - 60 + 150
    _use(db, NAMES[0], 1)
    assert db.snapshot()["countries"][NAMES[0]]["extra_resources"]["mana"] == 12
    db.commit(lambda state: state["countries"][NAMES[1]]["extra_resources"].update(mana=0))
    assert DecisionWarService(db).select_decision(country=NAMES[1], number=2).status == "conditions_not_met"
    db.commit(lambda state: state["countries"][NAMES[1]]["extra_resources"].update(mana=20))
    _use(db, NAMES[1], 2)
    assert db.snapshot()["countries"][NAMES[1]]["resources"]["factories"] == 4
    assert db.snapshot()["countries"][NAMES[1]]["extra_resources"]["mana"] == 14
    assert DecisionWarService(db).select_decision(country=NAMES[1], number=2).status == "already_used"


@pytest.mark.parametrize("option", ["civil", "guard"])
def test_branch_country_and_sysadmin_approval_target_binding_reload_and_duplicate(showcase, option):
    db = showcase
    for country in NAMES[:3]:
        assert DecisionWarService(db).select_decision(country=country, number=3).status == "saved"
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    db = Database(path=db.path, remote_mirror=None)
    service = ResolutionService(db)
    branch = _pending(db, NAMES[0])
    assert service.view(branch["id"], language="uk")["stage"]["options"][0]["label"] == "Збір допомоги"
    before = db.snapshot()["countries"][NAMES[0]]
    assert _respond(service, branch, 12, option).status == "unauthorized"
    accepted = _respond(service, branch, 11, option)
    assert accepted.status == "resolved"
    after = db.snapshot()["countries"][NAMES[0]]
    assert after["resources"]["money"] == before["resources"]["money"] + (100 if option == "civil" else 0)
    assert after["cap_exempt"]["divisions"] == before["cap_exempt"]["divisions"] + (4 if option == "guard" else 0)
    state = db.snapshot()
    assert _respond(service, branch, 11, option).status == "already_resolved"
    assert db.snapshot() == state
    approval = _pending(db, NAMES[1])
    first = _respond(service, approval, 13, "accept")
    assert first.status == "advanced"
    assert _respond(service, first.resolution, 12, "accept").status == "unauthorized"
    assert _respond(service, first.resolution, 91, "accept").status == "resolved"
    assert db.snapshot()["countries"][NAMES[1]]["resources"]["steel"] == 30
    target = _pending(db, NAMES[2])
    binding = service.edit_proposal(resolution_id=target["id"], expected_revision=target["revision"],
                                   actor_user_id=13, slot_binding="ally", target_country=NAMES[5])
    assert binding.status == "updated"
    result = _respond(service, binding.resolution, 13, "confirm")
    assert result.status == "resolved"
    assert db.snapshot()["countries"][NAMES[5]]["extra_resources"]["influence"] == 33
    assert db.snapshot()["countries"][NAMES[2]]["extra_resources"]["mana"] == 32  # 32 + tick 2 + approval 3 - 5


def test_delayed_grant_scheduled_aid_spirit_ticks_and_conditional_production(showcase):
    db = showcase
    effective = resolve_effective_modifiers(db.snapshot(), NAMES[2])
    assert effective["factory_production"] == pytest.approx(1.32)
    _use(db, NAMES[3], 3)
    state = db.snapshot()
    assert state["countries"][NAMES[3]]["resources"]["money"] == 1380
    assert state["countries"][NAMES[5]]["extra_resources"]["mana"] == 24
    assert state["countries"][NAMES[2]]["extra_resources"]["mana"] == 34
    assert any(item["status"] == "pending" for item in state["trigger_occurrences"].values())
    db = Database(path=db.path, remote_mirror=None)
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=2)
    assert db.snapshot()["countries"][NAMES[3]]["resources"]["money"] == 1720
    assert db.snapshot()["countries"][NAMES[5]]["extra_resources"]["mana"] == 26
    assert WtRuleService(db).set_world_war(actor_user_id=91, expected=0, value=1) == "updated"
    assert db.snapshot()["spirits"]["ministry-emergency"]["active"] is True
    assert resolve_effective_modifiers(db.snapshot(), NAMES[2])["factory_production"] == 1.1
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=3)
    assert db.snapshot()["countries"][NAMES[5]]["extra_resources"]["mana"] == 26  # aid suppressed during World War
    assert db.snapshot()["countries"][NAMES[2]]["extra_resources"]["mana"] == 36


def test_deals_caps_exempt_pools_infrastructure_counter_and_trade_access(showcase):
    db, country = showcase, NAMES[1]
    service = CountryService(db)
    args = dict(actor_user_id=12, country=country, deal_id="slytherin-crystals", quantity=2, expected_revision=1)
    assert service.purchase_deal_for_player(**args).status == "success"
    purchased = db.snapshot()
    assert service.purchase_deal_for_player(**args).status == "limit"
    assert db.snapshot() == purchased  # Rejection neither charges nor emits facts.
    args.update(deal_id="slytherin-volunteers", quantity=3)
    assert service.purchase_deal_for_player(**args).status == "success"
    assert db.snapshot()["countries"][country]["cap_exempt"]["divisions"] == 8
    assert db.snapshot()["countries"][country]["resources"]["divisions"] == 12
    for _ in range(2):
        result = service.purchase_building_for_player(actor_user_id=12, country=country, resource="factories",
                    base_prices={"factories":200}, global_modifiers={}, modifier_key="factory_cost_multiplier")
        assert result.status == "success"
    assert db.snapshot()["countries"][country]["extra_resources"]["influence"] == 24
    disabled = service.purchase_building_for_player(actor_user_id=15, country=NAMES[4], resource="shipyards",
                    base_prices={"shipyards":250}, global_modifiers={}, modifier_key="shipyard_cost_multiplier")
    assert disabled.status == "disabled"
    db.commit(lambda state: state["countries"][country]["extra_resources"].update(mana=60))
    args.update(deal_id="slytherin-crystals", quantity=1)
    MoveService(db).progress(caps=db.get_resource_caps(), expected_move=1)
    capped = db.snapshot()
    assert service.purchase_deal_for_player(**args).status == "capped"
    assert db.snapshot() == capped
    with pytest.raises(ValueError, match="trade_blocked"):
        TradeService(db).create(from_country=NAMES[4], to_country=NAMES[0], offer_from={"mana":1},offer_to={},
                                trade_type="standard", timeout_seconds=300, actor_user_id=15)
    _use(db, NAMES[4], 3)
    assert db.snapshot()["countries"][NAMES[4]]["can_trade"] is True
    assert db.snapshot()["spirits"]["death-eaters-archives"]["active"] is False
    assert db.snapshot()["countries"][NAMES[4]]["extra_resources"]["influence"] == 8


def test_trade_signature_counter_war_and_wt_world_war_independence(showcase):
    db = showcase
    service = TradeService(db, clock=lambda:100)
    trade = service.create(from_country=NAMES[3],to_country=NAMES[5],offer_from={"steel":2},offer_to={"oil":1},
                           trade_type="standard",timeout_seconds=300,actor_user_id=14)
    assert service.set_signature(trade_id=trade.trade_id,user_id=14,signed=True,caps=db.get_resource_caps()).status == "signed"
    final = service.set_signature(trade_id=trade.trade_id,user_id=16,signed=True,caps=db.get_resource_caps())
    assert final.execution.status == "success"
    assert db.snapshot()["countries"][NAMES[3]]["extra_resources"]["influence"] == 11
    war = DecisionWarService(db, clock=lambda:100).start_war(NAMES[0], NAMES[4], actor_id=91)
    assert war and db.snapshot()["countries"][NAMES[0]]["extra_resources"]["mana"] == 20
    assert DecisionWarService(db, clock=lambda:100).end_war(NAMES[0],NAMES[4],actor_id=91)
    assert db.snapshot()["countries"][NAMES[0]]["resources"]["happiness"] == 80
    _use(db, NAMES[5], 3)
    state = db.snapshot()
    assert state["global_variables"]["tension"] == 25 and state["world_war"] == 0
    assert set(state["wt_threshold_receipts"]) == {"25"}
    assert state["countries"][NAMES[5]]["extra_resources"]["influence"] == 25
    assert Database(path=db.path,remote_mirror=None).snapshot() == state


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_showcase_allows_real_registration_route_before_assignment(tmp_path, language):
    manager, app, contexts = _environment(tmp_path, language)
    content = manager.normal.path.read_bytes()
    manager.switch(app, mode="showcase", actor_user_id=91)
    user = SimpleNamespace(id=11, full_name="Demo participant", username=None, first_name="Demo", last_name=None)
    message = SimpleNamespace(reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=user, message=message, callback_query=None)
    await main.start(update, contexts[11])
    assert manager.active.is_player_registered(11)
    assert manager.active.get_player_countries(11) == []
    manager.active.set_player_language(11, language)
    manager.active.add_player_country(11, NAMES[0])
    assert manager.active.get_player_countries(11) == [NAMES[0]]
    assert manager.normal.path.read_bytes() == content
