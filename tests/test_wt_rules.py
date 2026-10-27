from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock
import asyncio
import re

import pytest

from bot.application.countries import CountryService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.application.resolutions import ResolutionService
from bot.application.triggers import TriggerService
from bot.application.wt_rules import WtRuleService
from bot.database import Database
from bot.domain.economy import purchase_cost
from bot.domain.effects import apply_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.domain.wt_rules import building_base_increment
from bot.config import BotConfig
from bot.i18n import I18nManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.admin_help import admin_help_text
from bot.telegram.country import _build_country_view_keyboard
from bot.utils import build_country


def _country(name):
    return {"name": name,
            "resources": {"money": 50, "happiness": 20, "factories": 1,
                          "military_factories": 0, "shipyards": 0,
                          "divisions": 0, "ships": 0, "steel": 0, "oil": 0},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {},
            "players": [], "deals": []}


def _db(tmp_path):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.create_country("A", _country("A"))
    db.create_country("B", _country("B"))
    return db


@pytest.mark.parametrize("wt,keys", [
    (24, []), (25, ["25"]), (49, ["25"]), (50, ["25", "50"]),
    (74, ["25", "50"]), (75, ["25", "50", "75"]),
    (99, ["25", "50", "75"]), (100, ["25", "50", "75", "100"]),
])
def test_exact_boundaries_and_clamped_bundles(tmp_path, wt, keys):
    db = _db(tmp_path)
    db.update_global({"tension": wt})
    state = db.snapshot()
    assert list(state["wt_threshold_receipts"]) == keys
    for country in state["countries"].values():
        resources = country["resources"]
        assert resources["money"] == 0 if wt >= 25 else resources["money"] == 50
        assert resources["happiness"] == (0 if wt >= 100 else 5 if wt >= 50 else 20)
        assert resources["factories"] == (0 if wt >= 100 else 1)
        assert resources["military_factories"] == (1 if wt >= 100 else 0)
        assert resources["divisions"] == (20 if wt >= 75 else 0)
        assert resources["ships"] == (10 if wt >= 75 else 0)
    assert state["world_war"] == 0


def test_re_cross_keeps_receipts_but_live_cost_reactivates(tmp_path):
    db = _db(tmp_path)
    db.update_global({"tension": 50})
    first = db.snapshot()
    assert first["countries"]["A"]["resources"]["happiness"] == 5
    assert building_base_increment(first, "factories") == 50
    db.update_global({"tension": 49})
    low = db.snapshot()
    assert building_base_increment(low, "shipyards") == 0
    db.update_global({"tension": 50})
    again = db.snapshot()
    assert again["wt_threshold_receipts"] == first["wt_threshold_receipts"]
    assert again["countries"]["A"]["resources"]["happiness"] == 5
    assert building_base_increment(again, "military_factories") == 50


def test_legacy_above_threshold_manual_fire_and_world_war_are_independent(tmp_path):
    db = _db(tmp_path)
    legacy = db.snapshot()
    legacy["global_variables"]["tension"] = 100
    legacy.pop("wt_thresholds")
    legacy.pop("wt_threshold_receipts")
    legacy.pop("world_war")
    db.replace_data(legacy)
    state = db.snapshot()
    assert state["wt_threshold_receipts"] == {}
    assert state["countries"]["A"]["resources"]["happiness"] == 20
    assert building_base_increment(state, "factories") == 50
    db = Database(path=db.path, remote_mirror=None)
    db.add_admin(7)
    service = WtRuleService(db)
    assert service.fire(actor_user_id=8, threshold="50", expected_revision=1) == "unauthorized"
    assert service.fire(actor_user_id=7, threshold="50", expected_revision=1) == "fired"
    assert service.fire(actor_user_id=7, threshold="50", expected_revision=1) == "already_fired"
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 5
    assert db.snapshot()["wt_threshold_receipts"]["50"]["source"] == "manual"
    db.update_global({"tension": 49})
    db.update_global({"tension": 50})
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 5
    assert db.snapshot()["wt_threshold_receipts"]["50"]["source"] == "manual"
    assert service.set_world_war(actor_user_id=7, expected=0, value=1) == "updated"
    assert service.set_world_war(actor_user_id=7, expected=0, value=1) == "stale"
    assert db.snapshot()["world_war"] == 1
    assert Database(path=db.path, remote_mirror=None).snapshot()["world_war"] == 1


def test_world_war_rejects_non_admin_effects_and_invalid_values(tmp_path):
    db = _db(tmp_path)
    db.add_admin(7)
    service = WtRuleService(db)
    with pytest.raises(ValueError, match="world_war must be 0 or 1"):
        service.set_world_war(actor_user_id=7, expected=0, value=2)
    with pytest.raises(ValueError, match="world_war requires"):
        db.update_global({"world_war": 1})
    with pytest.raises(ValueError, match="cannot be changed"):
        db.commit(lambda state: apply_effects(
            state, {"effects": [{"type": "add_global", "name": "world_war", "value": 1}]},
            EvaluationContext("A", 1)))
    with pytest.raises(ValueError, match="cannot be changed"):
        db.commit(lambda state: apply_effects(
            state, {"global_changes": {"world_war": 1}}, EvaluationContext("A", 1)))
    assert db.snapshot()["world_war"] == 0


def test_effect_wt_intermediate_crossing_and_rollback(tmp_path, monkeypatch):
    db = _db(tmp_path)
    def mutate(state):
        apply_effects(state, {"effects": [
            {"type": "add_global", "name": "tension", "value": 50},
            {"type": "add_global", "name": "tension", "value": -50},
        ]}, EvaluationContext("A", 1))
    db.commit(mutate)
    state = db.snapshot()
    assert state["global_variables"]["tension"] == 0
    assert list(state["wt_threshold_receipts"]) == ["25", "50"]
    assert building_base_increment(state, "factories") == 0
    before = deepcopy(state)
    with pytest.raises(ValueError):
        db.commit(lambda state: (state["global_variables"].update(tension=100),
                                 state["countries"]["B"]["resources"].update(factories="bad")))
    assert db.snapshot() == before
    def fail_save(_state):
        raise OSError("save failed")
    monkeypatch.setattr(db._store, "save", fail_save)
    with pytest.raises(OSError, match="save failed"):
        db.update_global({"tension": 100})
    assert db.snapshot() == before


def test_configured_mandatory_losses_clamp_extra_and_exempt_resources(tmp_path):
    db = _db(tmp_path)
    def configure(state):
        state["wt_thresholds"] = {"10": {"revision": 1, "effects": {
            "money": -100, "factories": -3, "happiness": -30,
            "ore": -50, "divisions": -5}}}
        state["countries"]["A"]["extra_resources"]["ore"] = 2
        state["countries"]["A"]["resources"]["divisions"] = 1
        state["countries"]["A"]["cap_exempt"]["divisions"] = 1
    db.commit(configure)
    db.update_global({"tension": 10})
    record = db.snapshot()["countries"]["A"]
    assert {key: record["resources"][key] for key in
            ("money", "factories", "happiness", "divisions")} == {
                "money": 0, "factories": 0, "happiness": 0, "divisions": 0}
    assert record["extra_resources"]["ore"] == 0
    assert record["cap_exempt"]["divisions"] == 0
    assert list(db.snapshot()["wt_threshold_receipts"]) == ["10"]


def test_cost_display_formula_and_charge_match_current_state(tmp_path):
    db = _db(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=500))
    db.commit(lambda state: state["countries"]["A"]["modifiers"].update(
        factory_cost_multiplier=0.5))
    db.update_global({"tension": 50})
    state = db.snapshot()
    shown = purchase_cost({"factories": 100}, {"factories": 1.2},
                          {"factory_cost_multiplier": 0.5}, "factories",
                          "factory_cost_multiplier", state=state)
    charged = CountryService(db).purchase_building(
        country="A", resource="factories", base_prices={"factories": 100},
        global_modifiers={"factories": 1.2}, modifier_key="factory_cost_multiplier")
    assert shown == charged.cost == 90


@pytest.mark.parametrize("resource", ["factories", "military_factories", "shipyards"])
def test_keyboard_cost_equals_transaction_charge_at_wt_50(tmp_path, resource):
    db = _db(tmp_path)
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=2000))
    db.update_global({"tension": 50})
    config = BotConfig(bot_token="token", enable_i18n=True)
    manager = I18nManager(config)
    translate = lambda context, key, **kwargs: manager.translate(
        context, key, language="en", **kwargs)
    state = db.snapshot()
    keyboard = _build_country_view_keyboard(
        config, build_country(state["countries"]["A"]), translate,
        snapshot=state)
    button = next(button for row in keyboard.inline_keyboard for button in row
                  if button.callback_data == f"country:buy:{resource}")
    shown = int(re.search(r"\(-?(\d+)", button.text).group(1))
    result = CountryService(db).purchase_building(
        country="A", resource=resource, base_prices=config.purchase_prices.dict(),
        global_modifiers=config.purchase_price_modifiers.dict(),
        modifier_key={"factories": "factory_cost_multiplier",
                      "military_factories": "military_factory_cost_multiplier",
                      "shipyards": "shipyard_cost_multiplier"}[resource])
    assert result.status == "success"
    assert shown == result.cost


def test_concurrent_crossing_fires_once(tmp_path):
    db = _db(tmp_path)
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda wt: db.update_global({"tension": wt}), [50, 75]))
    state = db.snapshot()
    assert list(state["wt_threshold_receipts"]) == ["25", "50", "75"]
    assert state["countries"]["A"]["resources"]["happiness"] == 5


def test_decision_and_scheduled_effect_writers_cross_thresholds(tmp_path):
    db = _db(tmp_path)
    db.upsert_control_decision("A", {
        "number": 1, "name": "Raise WT", "max_uses": 1,
        "global_changes": {"tension": 25},
    })
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    assert list(db.snapshot()["wt_threshold_receipts"]) == ["25"]
    db.create_scheduled_effect({
        "id": "wt-scheduled", "name": "Raise WT", "enabled": True,
        "scope": "global", "start_move": 2, "every_moves": 1,
        "global_changes": {"tension": 25},
    })
    MoveService(db).progress(caps={}, expected_move=2)
    assert list(db.snapshot()["wt_threshold_receipts"]) == ["25", "50"]
    assert Database(path=db.path, remote_mirror=None).snapshot()["wt_threshold_receipts"] == db.snapshot()["wt_threshold_receipts"]


def test_resolution_writer_crosses_threshold(tmp_path):
    db = _db(tmp_path)
    db.register_player(11)
    db.add_player_country(11, "A")
    service = ResolutionService(db, config=BotConfig(bot_token="token"))
    created = service.create(
        source_kind="decision", source_id="decision-1", source_country="A",
        source_use_id="use-1", source_move=1, available_move=1,
        source_definition={"id": "decision-1", "description": "Accepted"},
        title={"en": "Choice", "uk": "Вибір"},
        description={"en": "Choice", "uk": "Вибір"},
        stages=[{"id": "choice", "kind": "choice", "scope": {"kind": "country", "country": "A"},
                 "options": [{"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                              "result": "success", "effects": [
                                  {"type": "add_global", "name": "tension", "value": 25}]}]}],
    ).resolution
    result = service.respond(
        resolution_id=created["id"], expected_revision=created["revision"],
        stage_id="choice", expected_stage_revision=created["stage_revision"],
        option_id="yes", actor_user_id=11)
    assert result.status == "resolved"
    assert list(db.snapshot()["wt_threshold_receipts"]) == ["25"]


def test_trigger_writer_crosses_threshold(tmp_path):
    db = _db(tmp_path)
    db.add_admin(10)
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "Schedule WT", "max_uses": 1,
    })
    created = TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Raise WT later", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 1, "conditions": [],
        "action": {"kind": "effects", "effects": [
            {"type": "add_global", "name": "tension", "value": 25}]},
    })
    assert created.status == "created"
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    assert list(db.snapshot()["wt_threshold_receipts"]) == ["25"]


def test_admin_wt_controls_are_localized_and_stale_safe(tmp_path):
    db = _db(tmp_path)
    legacy = db.snapshot()
    legacy["global_variables"]["tension"] = 100
    db.replace_data(legacy)
    config = BotConfig(bot_token="token", admins=[7], enable_i18n=True)
    db.register_player(7)
    db.set_player_language(7, "uk")
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(
        bot_data={"config": config, "db": db, "i18n": I18nManager(config)}))
    query = SimpleNamespace(from_user=SimpleNamespace(id=7),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    asyncio.run(handle_admin_actions(query, "wt_rules", context, config, db))
    text = query.edit_message_text.await_args.args[0]
    assert "Світова війна: 0" in text and "не спрацював" in text
    asyncio.run(handle_admin_actions(query, "wt_rules:fire:50:1", context, config, db))
    assert db.snapshot()["wt_threshold_receipts"]["50"]["source"] == "manual"
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 5
    asyncio.run(handle_admin_actions(query, "wt_rules:fire:50:1", context, config, db))
    query.answer.assert_awaited_with("Поріг уже спрацював або керування застаріло.",
                                    show_alert=True)
    asyncio.run(handle_admin_actions(query, "wt_rules:world_war:0", context, config, db))
    assert db.snapshot()["world_war"] == 1
    asyncio.run(handle_admin_actions(query, "wt_rules:world_war:0", context, config, db))
    assert db.snapshot()["world_war"] == 1
    asyncio.run(handle_admin_actions(query, "wt_rules:world_war:bad", context, config, db))
    assert db.snapshot()["world_war"] == 1


def test_admin_cutover_reload_and_live_rule_receipts_in_both_languages(tmp_path):
    db = _db(tmp_path)
    legacy = db.snapshot()
    legacy["global_variables"]["tension"] = 100
    for key in ("wt_thresholds", "wt_threshold_receipts", "world_war"):
        legacy.pop(key)
    db.replace_data(legacy)
    config = BotConfig(bot_token="token", admins=[7], enable_i18n=True)
    db.register_player(7)
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(
        bot_data={"config": config, "db": db, "i18n": I18nManager(config)}))
    query = SimpleNamespace(from_user=SimpleNamespace(id=7),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    asyncio.run(handle_admin_actions(query, "wt_rules", context, config, db))
    assert "World War: 0" in query.edit_message_text.await_args.args[0]
    assert "base-cost increment: +50 (active" in query.edit_message_text.await_args.args[0]
    assert db.snapshot()["wt_threshold_receipts"] == {}
    asyncio.run(handle_admin_actions(query, "wt_rules:fire:50:1", context, config, db))
    db = Database(path=db.path, remote_mirror=None)
    db.update_global({"tension": 20})
    db.update_global({"tension": 75})
    assert list(db.snapshot()["wt_threshold_receipts"]) == ["50", "25", "75"]
    assert db.snapshot()["wt_threshold_receipts"]["50"]["source"] == "manual"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0
    assert db.snapshot()["countries"]["A"]["resources"]["happiness"] == 5
    context.application.bot_data["db"] = db
    for language, phrase in (("en", "fired in move 1 at WT 100 (manual)"),
                             ("uk", "спрацював у ході 1 за ГН 100 (вручну)")):
        db.set_player_language(7, language)
        asyncio.run(handle_admin_actions(query, "wt_rules", context, config, db))
        rendered = query.edit_message_text.await_args.args[0]
        assert phrase in rendered
        assert ("+50 (active" if language == "en" else "+50 (чинне") in rendered
        help_text = admin_help_text(I18nManager(config).get_translator(language), "wt_rules")
        assert "50" in help_text and "100" in help_text
        asyncio.run(handle_admin_actions(query, "wt_rules:help", context, config, db))
        callbacks = [button.callback_data for row in query.edit_message_text.await_args.kwargs[
            "reply_markup"].inline_keyboard for button in row]
        state = context.user_data["admin_state"]
        assert state["help_session"]["back"] == "admin:wt_rules"
        token = next(k for k, v in state["keyboard_tokens"]["help_topics"]["values"].items() if v == "back")
        assert f"admin:help_topic:{token}" in callbacks
        asyncio.run(handle_admin_actions(query, f"help_topic:{token}", context, config, db))
        assert phrase in query.edit_message_text.await_args.args[0]
    before = db.snapshot()
    for action in ("wt_rules:world_war:-1", "wt_rules:world_war:xyz",
                   "wt_rules:fire:75:-1", "wt_rules:fire:999:1"):
        asyncio.run(handle_admin_actions(query, action, context, config, db))
    assert db.snapshot() == before
