"""Step 8.4: audited automatic mechanics authored through the generic services."""
from __future__ import annotations

from copy import deepcopy
from html import unescape
import json
from pathlib import Path
import re

import pytest

from bot.application.admin_resources import AdminResourceService
from bot.application.admin_globals import AdminGlobalService
from bot.application.countries import CountryService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService, StaleMoveError
from bot.application.resolutions import ResolutionService
from bot.application.spirits import SpiritService
from bot.application.trades import TradeService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.database import Database
from bot.domain.event_facts import source_refs
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.domain.triggers import RESOURCE_SOURCES
from bot.models import Trade
from bot.presentation import paginate_markdown_html
from bot.utils import trade_to_record


COUNTRIES = ("Russia", "Ottoman Empire", "Britain", "Greece", "Poland", "USA", "Romania", "France", "Germany")
PLAYERS = {"Ottoman Empire": (11, 12), "France": (21, 22), "Britain": (31, 32),
           "USA": (41, 42), "Romania": (51, 52), "Germany": (61, 62)}
COUNTRY_SOURCE = (Path(__file__).resolve().parents[1] /
                  "docs/Games/Third-Svitova-Burya-1910/COUNTRIES.md").read_text(encoding="utf-8")
DESCRIPTION_SECTIONS = {
    "prison_of_nations": ("Тюрма народів", "### Тюрма народів\n", "\n### Вєлікая Пабєда!"),
    "silk_shackles": ("Шовкові кайдани", "### Шовкові кайдани\n", "\n### Меч і півмісяць"),
    "imperial_balance": ("Імперська рівновага", "## Унікальна механіка: «Імперська рівновага»\n",
                         "\n## Міжнародні домовленості"),
    "children_of_eirene": ("Діти Ерени", "### Діти Ерени\n", "\n## Унікальна механіка:"),
    "ocean_legacy": ("За океаном", "### За океаном\n", "\n## Національна мета"),
}


def canonical_display(spirit_id):
    _, start, end = DESCRIPTION_SECTIONS[spirit_id]
    assert COUNTRY_SOURCE.count(start) == 1
    section = COUNTRY_SOURCE.split(start, 1)[1]
    assert end in section
    from test_production_1910 import source_display
    return source_display(section.split(end, 1)[0])


def canonical_description(spirit_id):
    return canonical_display(spirit_id)[0]


MANUAL_TEXT = {spirit_id: canonical_description(spirit_id)
               for spirit_id in DESCRIPTION_SECTIONS}
POLAND_HAPPINESS_SOURCES = (
    "admin_extra_resource", "admin_resource", "building_purchase", "completed_trade",
    "deal_purchase", "decision_used", "long_war_penalty", "production", "resolution",
    "scheduled_effect", "trigger_occurrence", "wt_threshold",
)


def world(path):
    db = Database(path=path / "campaign.json", remote_mirror=None)
    for name in COUNTRIES:
        db.create_country(name, {
            "resources": {"money": 1000, "happiness": 50, "divisions": 200,
                          "steel": 50, "oil": 50,
                          "factories": 2 if name == "Ottoman Empire" else 0,
                          "military_factories": 2 if name == "Ottoman Empire" else 0,
                          "shipyards": 0, "ships": 5},
            "extra_resources": ({"imperial_influence": 50} if name == "Britain" else
                                {"elite_support": 0} if name == "Poland" else
                                {}),
            "disabled_resources": [], "modifiers": {}, "players": [], "deals": [],
            "can_trade": name != "USA",
        })
    db.add_admin(10)
    for country, actors in PLAYERS.items():
        for actor in actors:
            db.register_player(actor)
            db.add_player_country(actor, country)
    return db


def reload(db):
    return Database(path=db.path, remote_mirror=None)


def effect(resource, value, target="acting"):
    return {"type": "add_resource", "target": target, "resource": resource, "value": value}


def action(*effects):
    return {"kind": "effects", "effects": list(effects)}


def source(db, id, country, source, effects=None, conditions=(), resolution=None):
    result = TriggerService(db).save(actor_user_id=10, candidate={
        "id": id, "name": id, "enabled": True,
        "source": {"country": country, **source}, "conditions": list(conditions),
        "action": resolution or action(*effects),
        **({"delay_moves": 1} if source["kind"] == "decision_used" else {}),
    })
    assert result.status == "created"
    return result.definition


def spirit(db, id, country, *, active):
    result = SpiritService(db).save(actor_user_id=10, candidate={
        "id": id, "country": country, "name": DESCRIPTION_SECTIONS[id][0],
        "description": MANUAL_TEXT[id],
        **({"manual_action": canonical_display(id)[1]} if canonical_display(id)[1] else {}),
        "active": active, "modifiers": {},
    })
    assert result.status == "created"
    return result.spirit


def occurrences(db, id):
    return [item for item in db.snapshot()["trigger_occurrences"].values()
            if item["trigger"]["id"] == id]


def balance(db, country, resource):
    record = db.snapshot()["countries"][country]
    return record["extra_resources"].get(resource, record["resources"].get(resource))


def advance(db, through):
    while db.snapshot()["global_variables"]["move_number"] < through:
        move = db.snapshot()["global_variables"]["move_number"]
        MoveService(db).progress(caps={}, expected_move=move)


def respond(db, request, actor, option):
    stage = request["stages"][request["current_stage"]]
    return ResolutionService(db).respond(
        resolution_id=request["id"], expected_revision=request["revision"],
        stage_id=stage["id"], expected_stage_revision=request["stage_revision"],
        option_id=option, actor_user_id=actor)


def assert_sources(db):
    state = db.snapshot()
    for record in state["trigger_occurrences"].values():
        assert record["context"]["source_occurrence_id"] == record["id"]
        assert record["context"]["source_move"] == record["source"]["move"]
        if record["resolution_id"]:
            request = state["resolutions"][record["resolution_id"]]
            assert request["source"]["use_id"] == record["id"]
            assert request["source"]["definition"]["source"] == record["source"]
            assert request["source"]["definition"]["action"] == record["action"]
            assert request["source"]["definition"]["trigger"] == record["trigger"]
    for fact in state["event_facts"].values():
        if fact["source"]["kind"] == "trigger_occurrence":
            assert fact["source"]["id"].startswith(fact["cause_id"] + ":")
            assert fact["cause_id"] in state["trigger_occurrences"]


def britain(db):
    spirit(db, "imperial_balance", "Britain", active=True)
    tick = {"kind": "spirit_tick", "spirit_id": "imperial_balance",
            "anchor": "campaign", "first_move": 1, "interval_moves": 1}
    influence = {"resource": {"country": "acting", "name": "imperial_influence"}}
    def band(op, number):
        return {"compare": {"left": influence, "op": op, "right": {"number": number}}}
    source(db, "britain_golden", "Britain", tick,
           effects=[effect("money", 50), effect("happiness", 5)], conditions=[band(">=", 90)])
    source(db, "britain_crisis_penalty", "Britain", tick,
           effects=[effect("money", -75), effect("happiness", -5)], conditions=[band("<", 30)])


@pytest.mark.parametrize("influence,money,happiness", [
    (29, -75, -5), (30, 0, 0), (39, 0, 0),
    (40, 0, 0), (89, 0, 0), (90, 50, 5), (100, 50, 5),
])
def test_britain_exact_bands_and_recurring_effect(tmp_path, influence, money, happiness):
    db = world(tmp_path)
    britain(db)
    AdminResourceService(db).adjust_single(country="Britain", resource="imperial_influence",
                                           delta=influence - 50)
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    assert balance(db, "Britain", "money") == 1000 + money
    assert balance(db, "Britain", "happiness") == 50 + happiness
    accepted = deepcopy(db.snapshot()["trigger_occurrences"])
    db = reload(db)
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "already_initialized"
    assert db.snapshot()["trigger_occurrences"] == accepted
    assert_sources(db)
    assert db.snapshot()["control_decision_history"]["uses"] == []


def test_britain_prospective_bands_and_deals_are_separate(tmp_path):
    db = world(tmp_path)
    britain(db)
    db.commit(lambda state: state["countries"]["Britain"]["deals"].append({
        "id": "fixed_oil", "label": "Approved 1:1 Influence for oil",
        "inputs": {"imperial_influence": 10}, "outputs": {"oil": 10}, "max_per_move": 0}))
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    AdminResourceService(db).adjust_single(country="Britain", resource="imperial_influence", delta=40)
    assert balance(db, "Britain", "money") == 1000
    db = reload(db)
    advance(db, 2)
    assert balance(db, "Britain", "money") == 1050
    assert balance(db, "Britain", "happiness") == 55
    before = len(db.snapshot()["completed_trades"])
    assert CountryService(db).purchase_deal_for_player(
        actor_user_id=31, country="Britain", deal_id="fixed_oil", quantity=1).status == "success"
    assert len(db.snapshot()["completed_trades"]) == before
    assert "1:1.5" not in json.dumps(db.snapshot()["countries"]["Britain"]["deals"])
    assert "1:1.5" not in db.snapshot()["spirits"]["imperial_balance"]["description"]
    assert balance(db, "Britain", "imperial_influence") == 80
    assert balance(db, "Britain", "oil") == 60
    db = reload(db)
    advance(db, 3)
    assert balance(db, "Britain", "money") == 1050
    assert balance(db, "Britain", "happiness") == 55
    assert len(occurrences(db, "britain_golden")) == 3
    assert [item["status"] for item in occurrences(db, "britain_golden")] == ["skipped", "applied", "skipped"]
    admin = AdminResourceService(db)
    admin.adjust_single(country="Britain", resource="imperial_influence", delta=-51)
    advance(db, 4)
    assert (balance(db, "Britain", "money"), balance(db, "Britain", "happiness")) == (975, 50)
    admin.adjust_single(country="Britain", resource="imperial_influence", delta=11)
    advance(db, 5)
    assert (balance(db, "Britain", "money"), balance(db, "Britain", "happiness")) == (975, 50)
    admin.adjust_single(country="Britain", resource="imperial_influence", delta=50)
    db = reload(db)
    advance(db, 6)
    assert (balance(db, "Britain", "money"), balance(db, "Britain", "happiness")) == (1025, 55)
    assert len([item for item in occurrences(db, "britain_golden") if item["status"] == "applied"]) == 2
    assert len([item for item in occurrences(db, "britain_crisis_penalty") if item["status"] == "applied"]) == 1
    assert_sources(db)


def test_russia_war_duration_spirit_and_restarted_war(tmp_path):
    db = world(tmp_path)
    spirit(db, "prison_of_nations", "Russia", active=True)
    source(db, "russia_long_war", "Russia",
           {"kind": "spirit_tick", "spirit_id": "prison_of_nations", "anchor": "campaign",
            "first_move": 1, "interval_moves": 1},
           effects=[effect("divisions", -15)],
           conditions=[{"war_duration": {"country": "acting", "op": ">=", "moves": 5}}])
    first = db.start_war("Russia", "Germany")
    advance(db, 4)
    assert balance(db, "Russia", "divisions") == 200
    assert all(item["status"] == "skipped" for item in occurrences(db, "russia_long_war"))
    db = reload(db)
    advance(db, 5)
    assert balance(db, "Russia", "divisions") == 185
    assert len([item for item in occurrences(db, "russia_long_war") if item["status"] == "applied"]) == 1
    accepted = deepcopy(occurrences(db, "russia_long_war"))
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=4)
    assert occurrences(db, "russia_long_war") == accepted
    db.end_war("Russia", "Germany", occurrence_id=first["id"])
    advance(db, 6)
    assert balance(db, "Russia", "divisions") == 185
    restarted = db.start_war("Russia", "Germany")
    assert restarted["id"] != first["id"]
    advance(db, 9)
    assert balance(db, "Russia", "divisions") == 185
    advance(db, 10)
    assert balance(db, "Russia", "divisions") == 170
    SpiritService(db).set_active(actor_user_id=10, spirit_id="prison_of_nations",
                                 active=False, expected_revision=1)
    advance(db, 11)
    assert balance(db, "Russia", "divisions") == 170
    assert_sources(db)
    assert db.snapshot()["control_decision_history"]["uses"] == []


def test_russia_overlapping_wars_charge_once_per_qualifying_move(tmp_path):
    db = world(tmp_path)
    spirit(db, "prison_of_nations", "Russia", active=True)
    source(db, "russia_long_war", "Russia",
           {"kind": "spirit_tick", "spirit_id": "prison_of_nations", "anchor": "campaign",
            "first_move": 1, "interval_moves": 1},
           effects=[effect("divisions", -15)],
           conditions=[{"war_duration": {"country": "acting", "op": ">=", "moves": 5}}])
    first = db.start_war("Russia", "Germany")
    db.start_war("Russia", "France")
    advance(db, 5)
    assert balance(db, "Russia", "divisions") == 185
    assert len([item for item in occurrences(db, "russia_long_war") if item["status"] == "applied"]) == 1
    db.end_war("Russia", "Germany", occurrence_id=first["id"])
    db = reload(db)
    advance(db, 6)
    assert balance(db, "Russia", "divisions") == 170
    assert len([item for item in occurrences(db, "russia_long_war") if item["status"] == "applied"]) == 2


def ottoman(db):
    spirit(db, "silk_shackles", "Ottoman Empire", active=False)
    source(db, "ottoman_activate", "Ottoman Empire", {"kind": "opening_move", "move": 4},
           effects=[{"type": "activate_spirit", "spirit_id": "silk_shackles"}])
    tick = {"kind": "spirit_tick", "spirit_id": "silk_shackles", "anchor": "campaign",
            "first_move": 4, "interval_moves": 1}
    until_eight = {"compare": {"left": {"move": "current"}, "op": "<=", "right": {"number": 8}}}
    source(db, "ottoman_loss", "Ottoman Empire", tick, effects=[effect("divisions", -10)],
           conditions=[until_eight])
    source(db, "ottoman_choice", "Ottoman Empire", tick, conditions=[until_eight], resolution={
        "kind": "resolution", "title": {"en": "Silk Shackles", "uk": "Шовкові кайдани"},
        "description": {"en": "Choose the recurring cost.", "uk": "Оберіть щохідну втрату."},
        "stages": [{"id": "cost", "kind": "choice", "scope": {"kind": "country", "country": "Ottoman Empire"},
                    "options": [
                        {"id": "money", "label": {"en": "Money", "uk": "Гроші"}, "result": "success",
                         "effects": [effect("money", -50)]},
                        {"id": "happiness", "label": {"en": "Happiness", "uk": "Щастя"},
                         "result": "success", "effects": [effect("happiness", -5)]}]}]})
    source(db, "ottoman_terminal", "Ottoman Empire", {"kind": "opening_move", "move": 8},
           effects=[effect("factories", -2), effect("military_factories", -2),
                    {"type": "deactivate_spirit", "spirit_id": "silk_shackles"}],
           conditions=[{"spirit": {"id": "silk_shackles", "state": "active"}}])


def test_ottoman_timed_choices_terminal_and_pending_after_deactivation(tmp_path):
    db = world(tmp_path)
    ottoman(db)
    advance(db, 3)
    assert not db.snapshot()["spirits"]["silk_shackles"]["active"]
    assert occurrences(db, "ottoman_loss") == []
    advance(db, 4)
    assert len(occurrences(db, "ottoman_loss")) == 1
    assert len(db.snapshot()["resolutions"]) == 1
    db = reload(db)
    advance(db, 7)
    assert len(occurrences(db, "ottoman_loss")) == 4
    assert len(db.snapshot()["resolutions"]) == 4
    advance(db, 8)
    state = db.snapshot()
    assert len(occurrences(db, "ottoman_loss")) == 5
    assert all(item["result"]["effects"][0]["after"] - item["result"]["effects"][0]["before"] == -10
               for item in occurrences(db, "ottoman_loss"))
    assert (balance(db, "Ottoman Empire", "factories"),
            balance(db, "Ottoman Empire", "military_factories")) == (0, 0)
    assert not state["spirits"]["silk_shackles"]["active"]
    assert len(state["resolutions"]) == 5
    assert state["control_decision_history"]["uses"] == []
    request = sorted(state["resolutions"].values(), key=lambda item: item["source"]["move"])[0]
    assert respond(db, request, 21, "money").status == "unauthorized"
    assert respond(db, request, 12, "money").status == "resolved"
    assert respond(db, request, 11, "money").status == "already_resolved"
    db = reload(db)
    advance(db, 9)
    assert len(occurrences(db, "ottoman_loss")) == 5
    assert len(db.snapshot()["resolutions"]) == 5
    assert len(occurrences(db, "ottoman_terminal")) == 1
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=8)
    assert_sources(db)


@pytest.mark.parametrize("decline_at", [None, "france", "britain"])
def test_ottoman_early_removal_requires_both_foreign_approvals(tmp_path, decline_at):
    db = world(tmp_path)
    ottoman(db)
    source(db, "ottoman_removal", "Ottoman Empire",
           {"kind": "spirit_changed", "spirit_id": "silk_shackles", "active": True},
           resolution={
               "kind": "resolution", "title": {"en": "Removal", "uk": "Зняття"},
               "description": {"en": "Ask both countries.", "uk": "Згода обох країн."},
               "stages": [
                   {"id": "france", "kind": "country_approval", "scope": {"kind": "country", "country": "France"},
                    "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"}, "result": "continue", "effects": []},
                                {"id": "no", "label": {"en": "No", "uk": "Ні"}, "result": "failure", "effects": []}]},
                        {"id": "britain", "kind": "country_approval", "scope": {"kind": "country", "country": "Britain"},
                        "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"}, "result": "success",
                                 "effects": [effect("money", -200, {"fixed": "France"}),
                                             effect("happiness", -10, {"fixed": "France"}),
                                             effect("money", -200, {"fixed": "Britain"}),
                                             effect("happiness", -10, {"fixed": "Britain"}),
                                             {"type": "deactivate_spirit", "spirit_id": "silk_shackles"}]},
                                {"id": "no", "label": {"en": "No", "uk": "Ні"}, "result": "failure", "effects": []}]}]})
    advance(db, 4)
    request = next(item for item in db.snapshot()["resolutions"].values()
                   if item["source"]["id"] == "ottoman_removal")
    assert respond(db, request, 31, "yes").status == "unauthorized"
    if decline_at == "france":
        assert respond(db, request, 21, "no").status == "resolved"
        assert db.snapshot()["spirits"]["silk_shackles"]["active"]
        assert db.snapshot()["resolutions"][request["id"]]["outcome"]["effects"] == []
        assert (balance(db, "France", "money"), balance(db, "Britain", "money")) == (1000, 1000)
        db = reload(db)
        advance(db, 5)
        assert len(occurrences(db, "ottoman_loss")) == 2
        return
    assert respond(db, request, 22, "yes").status == "advanced"
    request = db.snapshot()["resolutions"][request["id"]]
    assert respond(db, request, 11, "yes").status == "unauthorized"
    if decline_at == "britain":
        assert respond(db, request, 31, "no").status == "resolved"
        assert db.snapshot()["spirits"]["silk_shackles"]["active"]
        assert db.snapshot()["resolutions"][request["id"]]["outcome"]["effects"] == []
        assert (balance(db, "France", "money"), balance(db, "Britain", "money")) == (1000, 1000)
        db = reload(db)
        advance(db, 5)
        assert len(occurrences(db, "ottoman_loss")) == 2
        return
    assert respond(db, request, 32, "yes").status == "resolved"
    assert not db.snapshot()["spirits"]["silk_shackles"]["active"]
    assert balance(db, "Ottoman Empire", "happiness") == 50
    assert (balance(db, "France", "money"), balance(db, "France", "happiness")) == (800, 40)
    assert (balance(db, "Britain", "money"), balance(db, "Britain", "happiness")) == (800, 40)
    removal_effects = db.snapshot()["resolutions"][request["id"]]["outcome"]["effects"]
    assert [(item["country"], item["after"] - item["before"]) for item in removal_effects[:4]] == [
        ("France", -200), ("France", -10), ("Britain", -200), ("Britain", -10)]
    db = reload(db)
    advance(db, 5)
    assert len(occurrences(db, "ottoman_loss")) == 1
    assert_sources(db)


def greece(db):
    spirit(db, "children_of_eirene", "Greece", active=False)
    source(db, "greece_activate", "Greece", {
        "kind": "world_war_changed", "to": 1, "repeat": "once"},
        effects=[{"type": "activate_spirit", "spirit_id": "children_of_eirene"}])
    source(db, "greece_war_entry", "Greece", {"kind": "world_war_war_active"},
           effects=[effect("steel", 20), effect("divisions", 25),
                    {"type": "deactivate_spirit", "spirit_id": "children_of_eirene"}],
           conditions=[{"spirit": {"id": "children_of_eirene", "state": "active"}}])


def test_greece_fixture_uses_only_canonical_visible_state_and_generic_sources(tmp_path):
    db = world(tmp_path)
    initial = db.snapshot()
    greece(db)
    state = reload(db).snapshot()
    assert state["countries"] == initial["countries"]
    assert state["global_variables"] == initial["global_variables"]
    assert state["world_war"] == initial["world_war"]
    assert set(state["spirits"]) == {"children_of_eirene"}
    assert set(state["trigger_definitions"]) == {"greece_activate", "greece_war_entry"}
    assert state["trigger_definitions"]["greece_activate"]["source"] == {
        "kind": "world_war_changed", "country": "Greece", "to": 1, "repeat": "once"}
    assert state["trigger_definitions"]["greece_activate"]["action"] == action(
        {"type": "activate_spirit", "spirit_id": "children_of_eirene"})
    assert state["trigger_definitions"]["greece_war_entry"]["action"] == action(
        effect("steel", 20), effect("divisions", 25),
        {"type": "deactivate_spirit", "spirit_id": "children_of_eirene"})


@pytest.mark.parametrize("first", ["war", "world_war"])
@pytest.mark.parametrize("peace", [False, True])
def test_greece_one_time_transition_both_orders(tmp_path, first, peace):
    db = world(tmp_path)
    greece(db)
    assert occurrences(db, "greece_war_entry") == []
    assert db.snapshot()["spirits"]["children_of_eirene"]["active"] is False
    if first == "war":
        db.start_war("Greece", "Germany")
        assert balance(db, "Greece", "steel") == 50
        assert WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    else:
        assert WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
        assert balance(db, "Greece", "steel") == 50
        assert db.snapshot()["spirits"]["children_of_eirene"]["active"] is True
        activated = db.snapshot()
        db = reload(db)
        assert db.snapshot() == activated
        ref = next(source_refs(db.snapshot(), kind="world_war_changed"))
        db.commit(lambda state: state.setdefault("_trigger_source_refs", []).extend([ref, ref]))
        assert db.snapshot() == activated
        db.start_war("Greece", "Germany")
    assert (balance(db, "Greece", "steel"), balance(db, "Greece", "divisions")) == (70, 225)
    assert not db.snapshot()["spirits"]["children_of_eirene"]["active"]
    activation = occurrences(db, "greece_activate")
    assert len(activation) == 1 and activation[0]["status"] == "applied"
    activation_facts = [item for item in source_refs(db.snapshot(), kind="spirit_changed")
                        if item["related_id"] == "children_of_eirene"
                        and item["payload"]["active"] is True]
    assert len(activation_facts) == 1
    assert activation_facts[0]["cause_id"] == activation[0]["id"]
    accepted = db.snapshot()
    db = reload(db)
    assert db.snapshot() == accepted
    ref = next(source_refs(db.snapshot(), kind="world_war_changed"))
    db.commit(lambda state: state.setdefault("_trigger_source_refs", []).extend([ref, ref]))
    assert db.snapshot() == accepted
    assert WtRuleService(db).set_world_war(actor_user_id=10, expected=1, value=0) == "updated"
    if peace:
        war = next(item for item in db.snapshot()["wars"].values()
                   if item["ended_at"] is None)
        db.end_war("Greece", "Germany", occurrence_id=war["id"])
    assert WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    assert db.snapshot()["spirits"]["children_of_eirene"]["active"] is False
    if peace:
        db.start_war("Greece", "Germany")
    db = reload(db)
    assert db.snapshot()["trigger_occurrences"] == accepted["trigger_occurrences"]
    assert (balance(db, "Greece", "steel"), balance(db, "Greece", "divisions")) == (70, 225)
    assert db.snapshot()["spirits"]["children_of_eirene"]["active"] is False
    assert db.snapshot()["countries"]["Greece"]["extra_resources"] == {}
    assert db.snapshot()["global_variables"] == accepted["global_variables"]
    assert_sources(db)


def poland(db):
    assert set(POLAND_HAPPINESS_SOURCES) == RESOURCE_SOURCES
    source(db, "poland_happiness", "Poland", {
        "kind": "resource_gain", "resource": "happiness", "pool": "regular",
        "source_kinds": list(POLAND_HAPPINESS_SOURCES),
        "threshold": 10, "accumulation": "positive_requested_per_move", "repeat": "each_threshold",
    }, effects=[effect("elite_support", 1)])
    source(db, "poland_construction", "Poland", {
        "kind": "construction_count", "types": ["factories", "military_factories", "shipyards"],
        "threshold": 2, "repeat": "each_threshold",
    }, effects=[effect("elite_support", 1)])


def test_poland_requested_gain_and_built_infrastructure(tmp_path):
    db = world(tmp_path)
    poland(db)
    admin = AdminResourceService(db)
    admin.adjust_single(country="Poland", resource="happiness", delta=5)
    db = reload(db)
    admin = AdminResourceService(db)
    admin.adjust_single(country="Poland", resource="happiness", delta=5)
    assert balance(db, "Poland", "elite_support") == 1
    ref = next(item for item in source_refs(db.snapshot(), kind="resource_changed")
               if item["country"] == "Poland" and item["payload"]["after"] == 60)
    db.commit(lambda state: state.setdefault("_trigger_source_refs", []).extend([ref, ref]))
    assert balance(db, "Poland", "elite_support") == 1
    admin.adjust_single(country="Poland", resource="happiness", delta=20)
    assert balance(db, "Poland", "elite_support") == 3
    admin.adjust_single(country="Poland", resource="happiness", delta=-10)
    admin.adjust_single(country="Poland", resource="happiness", delta=10,
                        caps={"happiness": {"max": 75}})
    assert balance(db, "Poland", "elite_support") == 4
    assert db.snapshot()["trigger_counter_progress"]["poland_happiness"]["remainder"] == 0
    advance(db, 2)
    assert db.snapshot()["trigger_counter_progress"]["poland_happiness"]["remainder"] == 0
    admin.adjust_single(country="Poland", resource="happiness", delta=-10)
    admin.adjust_single(country="Poland", resource="happiness", delta=5)
    assert balance(db, "Poland", "elite_support") == 4
    admin.adjust_single(country="Poland", resource="happiness", delta=5)
    assert balance(db, "Poland", "elite_support") == 5
    before = balance(db, "Poland", "elite_support")
    purchase = CountryService(db)
    assert purchase.purchase_building(country="Poland", resource="factories", quantity=1,
                                      base_prices={"factories": 10}, global_modifiers={},
                                      modifier_key=None).status == "success"
    assert balance(db, "Poland", "elite_support") == before
    assert purchase.purchase_building(country="Poland", resource="military_factories", quantity=1,
                                      base_prices={"military_factories": 10}, global_modifiers={},
                                      modifier_key=None).status == "success"
    assert balance(db, "Poland", "elite_support") == before + 1
    db = reload(db)
    assert CountryService(db).purchase_building(
        country="Poland", resource="shipyards", quantity=4, base_prices={"shipyards": 10},
        global_modifiers={}, modifier_key=None).status == "success"
    assert balance(db, "Poland", "elite_support") == before + 3
    before_progress = deepcopy(db.snapshot()["trigger_counter_progress"]["poland_construction"])
    assert CountryService(db).purchase_building(
        country="Poland", resource="shipyards", quantity=1000, base_prices={"shipyards": 10},
        global_modifiers={}, modifier_key=None).status == "insufficient"
    admin = AdminResourceService(db)
    admin.adjust_single(country="Poland", resource="factories", delta=2)
    admin.adjust_single(country="Poland", resource="factories", delta=-1)
    assert db.snapshot()["trigger_counter_progress"]["poland_construction"] == before_progress
    db.commit(lambda state: state["countries"]["Poland"]["deals"].append({
        "id": "elite_exchange", "label": "Approved exchange", "inputs": {"money": 75},
        "outputs": {"elite_support": 1}, "max_per_move": 0}))
    before_trades = len(db.snapshot()["completed_trades"])
    assert CountryService(db).purchase_deal(
        country="Poland", deal_id="elite_exchange", quantity=1, move=2).status == "success"
    assert len(db.snapshot()["completed_trades"]) == before_trades
    assert db.snapshot()["trigger_counter_progress"]["poland_construction"] == before_progress
    assert balance(db, "Poland", "elite_support") == before + 4
    assert_sources(db)


@pytest.mark.parametrize("requested,awards", [(10, 1), (20, 2)])
def test_poland_capped_happiness_credits_requested_gain(tmp_path, requested, awards):
    db = world(tmp_path)
    AdminResourceService(db).adjust_single(country="Poland", resource="happiness", delta=45,
                                           gameplay=False)
    poland(db)
    admin = AdminResourceService(db)
    admin.adjust_single(country="Poland", resource="happiness", delta=requested,
                        caps={"happiness": {"max": 100}})
    fact = next(item for item in source_refs(db.snapshot(), kind="resource_changed")
                if item["country"] == "Poland")
    assert balance(db, "Poland", "happiness") == 100
    assert (fact["payload"]["requested_delta"], fact["payload"]["applied_delta"]) == (requested, 5)
    assert balance(db, "Poland", "elite_support") == awards
    assert db.snapshot()["trigger_counter_progress"]["poland_happiness"]["remainder"] == 0
    db = reload(db)
    advance(db, 2)
    assert db.snapshot()["trigger_counter_progress"]["poland_happiness"]["remainder"] == 0
    admin = AdminResourceService(db)
    admin.adjust_single(country="Poland", resource="happiness", delta=-10)
    admin.adjust_single(country="Poland", resource="happiness", delta=5)
    admin.adjust_single(country="Poland", resource="happiness", delta=5,
                        caps={"happiness": {"max": 100}})
    assert balance(db, "Poland", "elite_support") == awards + 1


def test_poland_counts_happiness_from_a_completed_deal_without_replaying_or_self_triggering(tmp_path):
    db = world(tmp_path)
    poland(db)
    db.commit(lambda state: state["countries"]["Poland"]["deals"].append({
        "id": "happiness_exchange", "label": "Approved happiness exchange",
        "inputs": {"money": 10}, "outputs": {"happiness": 5}, "max_per_move": 0}))
    AdminResourceService(db).adjust_single(country="Poland", resource="happiness", delta=5)
    assert db.snapshot()["trigger_counter_progress"]["poland_happiness"]["remainder"] == 5
    assert CountryService(db).purchase_deal(
        country="Poland", deal_id="happiness_exchange", quantity=1, move=1).status == "success"
    facts = [item for item in source_refs(db.snapshot(), kind="resource_changed")
             if item["country"] == "Poland" and item["payload"]["resource"] == "happiness"]
    deal_gain = next(item for item in facts if item["source"]["kind"] == "deal_purchase")
    assert (deal_gain["payload"]["requested_delta"],
            deal_gain["payload"]["applied_delta"]) == (5, 5)
    assert balance(db, "Poland", "elite_support") == 1
    assert len(occurrences(db, "poland_happiness")) == 1
    assert db.snapshot()["trigger_counter_progress"]["poland_happiness"]["remainder"] == 0
    assert db.snapshot()["completed_trades"] == {}
    assert any(item["source"]["kind"] == "trigger_occurrence"
               and item["payload"]["resource"] == "elite_support"
               for item in source_refs(db.snapshot(), kind="resource_changed"))
    db = reload(db)
    db.commit(lambda state: state.setdefault("_trigger_source_refs", []).extend([deal_gain, deal_gain]))
    assert balance(db, "Poland", "elite_support") == 1
    assert len(occurrences(db, "poland_happiness")) == 1
    AdminResourceService(db).adjust_single(country="Poland", resource="happiness", delta=10,
                                           gameplay=False)
    assert balance(db, "Poland", "elite_support") == 1
    assert len(occurrences(db, "poland_happiness")) == 1


def test_usa_move_four_access_releases_queued_trade_without_spirit_dependency(tmp_path):
    db = world(tmp_path)
    spirit(db, "ocean_legacy", "USA", active=True)
    source(db, "usa_trade_open", "USA", {"kind": "opening_move", "move": 4},
           effects=[{"type": "set_country_flag", "target": "acting", "flag": "can_trade", "value": True}])
    trade = Trade("queued", "USA", "Germany", {"money": 2}, {},
                  {"USA": {41: True, 42: True}, "Germany": {61: True, 62: True}},
                  1.0, 100.0, trade_type="silent")
    db.upsert_trade(trade.trade_id, trade_to_record(trade))
    assert TradeService(db, clock=lambda: 12.5).execute(trade, caps={}).status == "trade_blocked"
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    for move in (2, 3):
        advance(db, move)
        assert db.snapshot()["countries"]["USA"]["can_trade"] is False
    assert len(db.snapshot()["completed_trades"]) == 0
    SpiritService(db).set_active(actor_user_id=10, spirit_id="ocean_legacy",
                                 active=False, expected_revision=1)
    db.start_war("USA", "France")
    assert WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    assert db.snapshot()["countries"]["USA"]["can_trade"] is False
    db = reload(db)
    advance(db, 4)
    assert db.snapshot()["countries"]["USA"]["can_trade"] is True
    accepted = deepcopy(occurrences(db, "usa_trade_open"))
    assert TradeService(db, clock=lambda: 12.5).execute(trade, caps={}).status == "success"
    assert len(db.snapshot()["completed_trades"]) == 1
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=3)
    db = reload(db)
    assert occurrences(db, "usa_trade_open") == accepted
    advance(db, 5)
    assert occurrences(db, "usa_trade_open") == accepted
    assert_sources(db)


def test_mixed_mechanic_full_descriptions_survive_player_render_without_manual_effects(tmp_path):
    db = world(tmp_path)
    spirit(db, "prison_of_nations", "Russia", active=True)
    source(db, "russia_long_war", "Russia",
           {"kind": "spirit_tick", "spirit_id": "prison_of_nations", "anchor": "campaign",
            "first_move": 1, "interval_moves": 1},
           effects=[effect("divisions", -15)],
           conditions=[{"war_duration": {"country": "acting", "op": ">=", "moves": 5}}])
    ottoman(db)
    britain(db)
    greece(db)
    spirit(db, "ocean_legacy", "USA", active=True)
    source(db, "usa_trade_open", "USA", {"kind": "opening_move", "move": 4},
           effects=[{"type": "set_country_flag", "target": "acting", "flag": "can_trade",
                     "value": True}])
    expected_sources = {"russia_long_war", "ottoman_activate", "ottoman_loss",
                        "ottoman_choice", "ottoman_terminal", "britain_golden",
                        "britain_crisis_penalty", "greece_activate", "greece_war_entry",
                        "usa_trade_open"}
    manual_landmarks = {
        "prison_of_nations": ("Після 4 ходу", "Базова ефективність військ= 50%",
                              "перші три ходи ви не можете атакувати"),
        "silk_shackles": ("На 4 хід активується", "за згоди Франції та Британії"),
        "imperial_balance": ("Можете обміняти вплив на залізо чи нафту, як 1:1",
                             "Все залежить від вашої фантазії",
                             "домініони дають більше підтримки", "колонії можуть бунтувати"),
        "children_of_eirene": ("одразу отримайте +20 заліза та +25 солдатів",),
        "ocean_legacy": ("До початку 4-го ходу", "потрібна серйозна причина",
                         "США не можуть оголошувати війни до 7-го ходу"),
    }
    before = db.snapshot()
    assert set(before["trigger_definitions"]) == expected_sources
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    db = reload(db)
    after = db.snapshot()
    for country in ("Russia", "Ottoman Empire", "Britain", "Greece", "USA"):
        for field in ("resources", "extra_resources", "can_trade"):
            assert after["countries"][country][field] == before["countries"][country][field]
    assert after["resolutions"] == {}
    for spirit_id, landmarks in manual_landmarks.items():
        saved = after["spirits"][spirit_id]
        assert saved["description"] == canonical_description(spirit_id)
        assert saved.get("manual_action", {}) == canonical_display(spirit_id)[1]
        assert saved["modifiers"] == {}
        pages = paginate_markdown_html(saved["description"])
        assert all(len(page) <= 1800 for page in pages)
        visible = unescape("".join(re.sub(r"<[^>]+>", "", page) for page in pages))
        readable = " ".join(visible.split())
        for line in saved["description"].splitlines():
            content = " ".join(line.strip().lstrip("#- ").split())
            if content:
                assert content in readable
        assert all(landmark in readable for landmark in landmarks)
        if spirit_id == "children_of_eirene":
            assert "кожні 2 ходи" in saved["manual_action"]["uk"]
            assert "+125 фінансів" in saved["manual_action"]["uk"]
    assert "1:1.5" not in after["spirits"]["imperial_balance"]["description"]


def test_romania_five_committed_trades_condition_and_no_invented_recipient_effect(tmp_path):
    db = world(tmp_path)
    predicate = {"completed_trade_count": {"country": "acting", "op": ">=", "value": 5}}
    context = EvaluationContext("Romania", 1)
    def execute(number, target="Germany", kind="silent"):
        trade = Trade(str(number), "Romania", target, {"money": 2}, {},
                      {"Romania": {51: True, 52: True}, target: {61: True, 62: True}
                       if target == "Germany" else {21: True, 22: True}},
                      1.0, 100.0, trade_type=kind)
        db.upsert_trade(trade.trade_id, trade_to_record(trade))
        return TradeService(db, clock=lambda: 12.5).execute(trade, caps={})
    for number, kind in enumerate(("standard", "silent", "peace", "silent"), 1):
        assert execute(number, kind=kind).status == "success"
    assert evaluate_tree(predicate, db.snapshot(), context) is False
    before = deepcopy(db.snapshot()["completed_trades"])
    db = reload(db)
    assert db.snapshot()["completed_trades"] == before
    assert execute(5).status == "success"
    assert evaluate_tree(predicate, db.snapshot(), context) is True
    committed = deepcopy(db.snapshot()["completed_trades"])
    assert list(committed) == ["1", "2", "3", "4", "5"]
    assert [item["sequence"] for item in committed.values()] == [1, 2, 3, 4, 5]
    refs = list(source_refs(db.snapshot(), kind="trade_completed"))
    assert [(item["id"], item["cause_id"]) for item in refs] == [
        (f"completed_trade:{number}", str(number)) for number in range(1, 6)]
    db.commit(lambda state: state["settings"].update(pending_trade_broadcasts=[]))
    db = reload(db)
    assert db.snapshot()["completed_trades"] == committed
    assert evaluate_tree(predicate, db.snapshot(), context) is True
    assert len(db.snapshot()["completed_trades"]) == 5
    assert balance(db, "Romania", "happiness") == 50
    assert db.snapshot()["control_decision_history"]["uses"] == []


def _integrated_phase8_campaign(path):
    path.mkdir()
    tmp_path = path
    db = world(tmp_path)
    spirit(db, "prison_of_nations", "Russia", active=True)
    source(db, "russia_long_war", "Russia",
           {"kind": "spirit_tick", "spirit_id": "prison_of_nations", "anchor": "campaign",
            "first_move": 1, "interval_moves": 1},
           effects=[effect("divisions", -15)],
           conditions=[{"war_duration": {"country": "acting", "op": ">=", "moves": 5}}])
    ottoman(db)
    britain(db)
    greece(db)
    poland(db)
    source(db, "usa_trade_open", "USA", {"kind": "opening_move", "move": 4},
           effects=[{"type": "set_country_flag", "target": "acting", "flag": "can_trade", "value": True}])
    db.commit(lambda state: state["resource_caps"].update(happiness={"max": 100}))
    scheduled = db.create_scheduled_effect({
        "name": "Polish morale grant", "enabled": True, "scope": "country", "target_mode": "one",
        "target_countries": ["Poland"], "start_move": 1, "end_move": 1, "every_moves": 1,
        "conditions": [], "resource_changes": {"happiness": 10}, "global_changes": {},
    })
    decision = db.upsert_control_decision("Germany", {
        "number": 1, "name": "Ordinary decision", "max_uses": 1,
        "resource_changes": {"money": 2},
    })
    source(db, "legacy_followup", "Germany",
           {"kind": "decision_used", "decision_id": decision["id"]},
           effects=[effect("money", 3)])
    AdminResourceService(db).adjust_single(country="Britain", resource="imperial_influence", delta=40)
    AdminResourceService(db).adjust_single(country="Britain", resource="happiness", delta=45)
    war = db.start_war("Russia", "Germany")
    db.start_war("Greece", "France")
    assert TriggerService(db).initialize_campaign(actor_user_id=10) == "initialized"
    assert balance(db, "Britain", "money") == 1050
    assert balance(db, "Britain", "happiness") == 100
    assert db.snapshot()["countries"]["USA"]["can_trade"] is False
    queued = Trade("integrated_usa", "USA", "Germany", {"money": 2}, {},
                   {"USA": {41: True, 42: True}, "Germany": {61: True, 62: True}},
                   1.0, 100.0, trade_type="silent")
    db.upsert_trade(queued.trade_id, trade_to_record(queued))
    assert TradeService(db, clock=lambda: 12.5).execute(queued, caps={}).status == "trade_blocked"
    for number in range(5):
        trade = Trade(f"integrated_ro_{number}", "Romania", "Germany", {"money": 1}, {},
                      {"Romania": {51: True, 52: True}, "Germany": {61: True, 62: True}},
                      1.0, 100.0, trade_type="silent")
        db.upsert_trade(trade.trade_id, trade_to_record(trade))
        assert TradeService(db, clock=lambda: 12.5).execute(trade, caps={}).status == "success"
    assert evaluate_tree({"completed_trade_count": {"country": "acting", "op": ">=", "value": 5}},
                         db.snapshot(), EvaluationContext("Romania", 1))
    assert DecisionWarService(db).select_decision(country="Germany", number=1).status == "saved"
    advance(db, 2)
    state = db.snapshot()
    assert len(occurrences(db, "legacy_followup")) == 1
    assert occurrences(db, "legacy_followup")[0]["status"] == "applied"
    assert any(fact["source"]["kind"] == "scheduled_effect"
               and fact["source"]["id"].startswith(scheduled["id"] + ":")
               and fact["country"] == "Poland"
               and fact["payload"].get("applied_delta") == 10
               for fact in state["event_facts"].values())
    assert balance(db, "Poland", "elite_support") == 1
    assert balance(db, "Britain", "money") == 1100
    assert state["control_decision_history"]["uses"][0]["country"] == "Germany"
    db = reload(db)
    AdminGlobalService(db).set_value("tension", 25, actor_id=10)
    assert "25" in db.snapshot()["wt_threshold_receipts"]
    assert WtRuleService(db).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    assert len(occurrences(db, "greece_war_entry")) == 1
    assert balance(db, "Greece", "steel") == 70
    assert db.snapshot()["spirits"]["children_of_eirene"]["active"] is False
    advance(db, 3)
    assert db.snapshot()["countries"]["USA"]["can_trade"] is False
    assert not any(item["status"] == "applied" for item in occurrences(db, "russia_long_war"))
    advance(db, 4)
    assert db.snapshot()["countries"]["USA"]["can_trade"] is True
    assert len(occurrences(db, "usa_trade_open")) == 1
    assert occurrences(db, "usa_trade_open")[0]["source"]["move"] == 4
    assert db.snapshot()["spirits"]["silk_shackles"]["active"] is True
    assert len(occurrences(db, "ottoman_choice")) == 1
    assert not any(item["status"] == "applied" for item in occurrences(db, "russia_long_war"))
    assert "4" in db.snapshot()["long_war_penalty_receipts"]
    db = reload(db)
    advance(db, 5)
    state = db.snapshot()
    assert len([item for item in occurrences(db, "russia_long_war") if item["status"] == "applied"]) == 1
    assert war["id"] in state["wars"]
    assert len(occurrences(db, "ottoman_choice")) == 2
    assert state["countries"]["USA"]["can_trade"] is True
    assert TradeService(db, clock=lambda: 12.5).execute(queued, caps={}).status == "success"
    assert len(occurrences(db, "britain_golden")) == 5
    assert all(item["status"] == "applied" and item["result"]["effects"][0]["after"]
               - item["result"]["effects"][0]["before"] == 50
               for item in occurrences(db, "britain_golden"))
    assert len(occurrences(db, "poland_happiness")) == 1
    assert len(state["control_decision_history"]["uses"]) == 1
    assert balance(db, "Greece", "steel") == 70
    assert balance(db, "Romania", "happiness") == 50
    assert balance(db, "Britain", "happiness") == 100
    assert any(fact["country"] == "Britain" and fact["payload"].get("resource") == "happiness"
               and fact["source"]["kind"] == "trigger_occurrence"
               and fact["payload"]["requested_delta"] == 5
               and fact["payload"]["applied_delta"] == 0
               for fact in state["event_facts"].values())
    assert all(request["source"]["id"] == "ottoman_choice"
               for request in state["resolutions"].values())
    accepted = deepcopy(state["trigger_occurrences"])
    with pytest.raises(StaleMoveError):
        MoveService(db).progress(caps={}, expected_move=4)
    assert reload(db).snapshot()["trigger_occurrences"] == accepted
    final = db.snapshot()
    return {
        "move": final["global_variables"]["move_number"],
        "world_war": final["world_war"],
        "wt_receipts": sorted(final["wt_threshold_receipts"]),
        "war_penalty_moves": sorted(final["long_war_penalty_receipts"]),
        "countries": {name: {"resources": final["countries"][name]["resources"],
                             "extra_resources": final["countries"][name]["extra_resources"],
                             "can_trade": final["countries"][name]["can_trade"]}
                      for name in COUNTRIES},
        "occurrences": {name: [item["status"] for item in occurrences(db, name)]
                        for name in final["trigger_definitions"]},
        "resolution_statuses": sorted(item["status"] for item in final["resolutions"].values()),
        "completed_trades": len(final["completed_trades"]),
        "decision_uses": len(final["control_decision_history"]["uses"]),
    }


def test_integrated_phase8_campaign_with_legacy_sources_and_manual_boundaries(tmp_path):
    first = _integrated_phase8_campaign(tmp_path / "first")
    second = _integrated_phase8_campaign(tmp_path / "second")
    assert first == second
    assert first["completed_trades"] == 6
    assert first["decision_uses"] == 1
