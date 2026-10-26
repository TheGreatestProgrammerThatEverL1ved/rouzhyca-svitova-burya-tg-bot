"""Disjoint regular and cap-exempt military accounting."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.database import Database
from bot.domain.economy import enforce_caps
from bot.domain.effects import EffectError, apply_effects, normalize_effects
from bot.domain.moves import resolve_move
from bot.domain.resources import (
    apply_resource_change, cap_exempt_balance, regular_balance,
    resource_value, total_military_strength,
)
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.domain.trades import apply_trade, validate_trade
from bot.i18n import I18nManager
from bot.config import BotConfig
from bot.presentation import describe_country
from bot.utils import build_country
from bot.telegram.admin_countries import _apply_resource_adjustment
from bot.telegram.admin_entities import _build_resource_keyboard
from bot.telegram.admin_primitives import parse_assignments, parse_branch_effects, render_effects_text
from bot.main import handle_admin_actions
from bot.telegram.trades import handle_trade_actions
from bot.application import DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.application.trades import TradeService


def country(regular=10, exempt=5, *, resource="divisions"):
    return {"name": "A", "resources": {resource: regular, "steel": 10, "oil": 10},
            "cap_exempt": {"divisions": exempt if resource == "divisions" else 0,
                           "ships": exempt if resource == "ships" else 0},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": []}


def state(regular=10, exempt=5, *, resource="divisions"):
    return {"countries": {"A": country(regular, exempt, resource=resource),
                          "B": country(0, 0, resource=resource)},
            "global_variables": {"move_number": 1, "tension": 0}}


def effect(kind, value, resource="divisions", target="acting"):
    return {"type": kind, "target": target, "resource": resource, "value": value}


@pytest.mark.parametrize("resource", ["divisions", "ships"])
def test_ordinary_deltas_and_exact_aggregate_assignment(resource):
    record = country(resource=resource)
    assert regular_balance(record, resource) == 10
    assert resource_value(record, resource) == 10
    assert cap_exempt_balance(record, resource) == 5
    assert total_military_strength(record, resource) == 15
    apply_resource_change(record, resource, 7)
    assert (regular_balance(record, resource), cap_exempt_balance(record, resource)) == (17, 5)
    apply_resource_change(record, resource, -14)
    assert (regular_balance(record, resource), cap_exempt_balance(record, resource)) == (3, 5)
    apply_resource_change(record, resource, -5)
    assert (regular_balance(record, resource), cap_exempt_balance(record, resource)) == (0, 3)
    for total, expected in ((8, (3, 5)), (2, (0, 2)), (0, (0, 0))):
        source = state(resource=resource)
        apply_effects(source, {"effects": [effect("set_resource", total, resource)]},
                      EvaluationContext("A", 1))
        record = source["countries"]["A"]
        assert (regular_balance(record, resource), cap_exempt_balance(record, resource)) == expected


def test_exempt_effects_are_typed_and_invalid_values_rejected():
    source = state()
    apply_effects(source, {"effects": [effect("add_cap_exempt", 4),
                                      effect("set_cap_exempt", 2, "ships")]},
                  EvaluationContext("A", 1))
    assert source["countries"]["A"]["cap_exempt"] == {"divisions": 9, "ships": 2}
    apply_effects(source, {"effects": [effect("add_resource", 7)]}, EvaluationContext("A", 1))
    assert (regular_balance(source["countries"]["A"], "divisions"),
            cap_exempt_balance(source["countries"]["A"], "divisions")) == (17, 9)
    for bad in (effect("add_cap_exempt", 1, "money"),
                effect("set_cap_exempt", -1),
                effect("add_resource", 1, "cap_exempt.divisions"),
                effect("add_cap_exempt", True)):
        with pytest.raises(EffectError):
            normalize_effects([bad])


def test_authoring_supports_explicit_exempt_operations():
    assignments = parse_assignments("set exempt divisions=3")
    additions = parse_branch_effects("add exempt ships:4")
    assert assignments == [effect("set_cap_exempt", 3)]
    assert additions == [effect("add_cap_exempt", 4, "ships")]
    assert "cap-exempt" in render_effects_text(assignments)
    with pytest.raises(EffectError):
        parse_branch_effects("add exempt money:2")


def test_military_strength_condition_queries_total():
    source = state(3, 20)
    predicate = {"compare": {
        "left": {"resource": {"country": "acting", "name": "divisions"}},
        "op": ">=", "right": {"number": 20},
    }}
    assert evaluate_tree(predicate, source, EvaluationContext("A", 1)) is True


def test_mixed_bundle_rolls_back_both_pools_and_other_countries():
    source = state()
    source["countries"]["A"]["resources"]["money"] = 20
    original = deepcopy(source)
    with pytest.raises(EffectError, match="negative resource"):
        apply_effects(source, {"effects": [
            effect("add_resource", -12), effect("add_resource", -50, "money"),
            effect("add_resource", 1, target={"fixed": "B"})]}, EvaluationContext("A", 1))
    assert source == original
    with pytest.raises(EffectError, match="negative resource"):
        apply_effects(source, {"effects": [effect("add_resource", -16)]}, EvaluationContext("A", 1))
    assert source == original
    with pytest.raises(EffectError, match="unknown resource"):
        apply_effects(source, {"effects": [
            effect("add_resource", -12), effect("add_resource", -5, "money"),
            effect("add_resource", 1, "missing", {"fixed": "B"}),
        ]}, EvaluationContext("A", 1))
    assert source == original


def test_legacy_load_and_new_pools_reload_and_reject_malformed(tmp_path):
    path = tmp_path / "db.json"
    payload = {"countries": {"A": {"name": "A", "resources": {"divisions": 10},
                                 "extension": {"keep": True}}}}
    path.write_text(json.dumps(payload))
    db = Database(path=path, remote_mirror=None)
    assert db.snapshot()["countries"]["A"]["cap_exempt"] == {"divisions": 0, "ships": 0}
    db.commit(lambda data: data["countries"]["A"]["cap_exempt"].update(divisions=5, ships=3))
    reloaded = Database(path=path, remote_mirror=None).snapshot()["countries"]["A"]
    assert reloaded["resources"]["divisions"] == 10
    assert reloaded["cap_exempt"] == {"divisions": 5, "ships": 3}
    assert reloaded["extension"] == {"keep": True}
    for bad in ({"divisions": True}, {"divisions": -1}, {"ships": 1.5},
                {"divisions": 1, "foo": 0}, None):
        corrupted = deepcopy(payload)
        corrupted["countries"]["A"]["cap_exempt"] = bad
        with pytest.raises(ValueError):
            db.replace_data(corrupted)
    with pytest.raises(ValueError):
        db.create_country("B", {**country(), "extra_resources": {"cap_exempt.divisions": 2}})
    with pytest.raises(ValueError):
        db.create_country("B", {**country(), "resources": {"cap_exempt.ships": 2}})


def test_save_failure_restores_both_pools(tmp_path, monkeypatch):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country())
    before = db.snapshot()
    def fail():
        raise OSError("disk failed")
    monkeypatch.setattr(db, "_write", fail)
    with pytest.raises(OSError):
        db.commit(lambda data: apply_effects(data, {"effects": [effect("add_resource", -12)]},
                                             EvaluationContext("A", 1)))
    assert db.snapshot() == before


def test_caps_change_only_regular_pool_and_production_is_regular():
    record = country(30, 20)
    enforce_caps(record, {"divisions": {"per_resource": {"steel": 1.0}}})
    assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (10, 20)
    record["resources"]["steel"] = 0
    enforce_caps(record, {"divisions": {"per_resource": {"steel": 1.0}}})
    assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (0, 20)
    record["resources"]["steel"] = 10
    record["resources"]["divisions"] = 30
    enforce_caps(record, {"divisions": {"per_resource": {"steel": 1.0}}},
                 {"division_cap_multiplier": 2.0})
    assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (20, 20)
    fleet = country(20, 8, resource="ships")
    fleet["resources"]["oil"] = 2
    enforce_caps(fleet, {"ships": {"per_resource": {"oil": 1.0}}},
                 {"ship_cap_multiplier": 2.0})
    assert (regular_balance(fleet, "ships"), cap_exempt_balance(fleet, "ships")) == (4, 8)
    fleet["resources"]["oil"] = 0
    enforce_caps(fleet, {"ships": {"per_resource": {"oil": 1.0}}})
    assert (regular_balance(fleet, "ships"), cap_exempt_balance(fleet, "ships")) == (0, 8)


def test_move_production_and_disabled_zero_pool():
    source = state(0, 0)
    source["countries"]["A"]["resources"].update(military_factories=1, shipyards=1)
    source["countries"]["A"]["disabled_resources"] = ["shipyards"]
    result = resolve_move(source, caps={})
    record = result.state["countries"]["A"]
    assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (10, 0)
    assert (regular_balance(record, "ships"), cap_exempt_balance(record, "ships")) == (0, 0)


def test_admin_ordinary_and_explicit_pool_adjustments(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country())
    db.create_country("B", {**country(), "name": "B"})
    db.register_player(11)
    db.add_player_country(11, "A")
    db.add_player_country(11, "B")
    config = BotConfig(bot_token="token", admins=[99], enable_i18n=True)
    translator = I18nManager(config).get_translator("en")
    message = SimpleNamespace(reply_text=AsyncMock(), from_user=SimpleNamespace(id=99))

    def adjust(country_name, resource, pool, mode, amount):
        context = SimpleNamespace(user_data={"admin_state": {
            "country": country_name, "resource": resource, "pool": pool,
            "mode": mode, "scope": "single", "translator": translator,
        }}, application=None, bot=None)
        asyncio.run(_apply_resource_adjustment(context, config, db, amount, message))

    for name in ("A", "B"):
        adjust(name, "divisions", "regular", "take", 12)
        record = db.snapshot()["countries"][name]
        assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (0, 3)
        adjust(name, "divisions", "regular", "give", 7)
        adjust(name, "divisions", "cap_exempt", "give", "=9")
        record = db.snapshot()["countries"][name]
        assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (7, 9)
        adjust(name, "divisions", "cap_exempt", "take", "2")
        assert cap_exempt_balance(db.snapshot()["countries"][name], "divisions") == 7
        adjust(name, "divisions", "cap_exempt", "give", "=0")
        assert (regular_balance(db.snapshot()["countries"][name], "divisions"),
                cap_exempt_balance(db.snapshot()["countries"][name], "divisions")) == (7, 0)
        adjust(name, "divisions", "regular", "take", 8)
        assert regular_balance(db.snapshot()["countries"][name], "divisions") == 7
        adjust(name, "ships", "cap_exempt", "give", "=4")
        assert cap_exempt_balance(db.snapshot()["countries"][name], "ships") == 4


def test_admin_pool_controls_are_reachable_and_show_current_balances(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country())
    config = BotConfig(bot_token="token", admins=[99], enable_i18n=True)
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(
        bot_data={"i18n": I18nManager(config)}), bot=SimpleNamespace(edit_message_text=AsyncMock()))

    def query():
        return SimpleNamespace(from_user=SimpleNamespace(id=99),
                               message=SimpleNamespace(chat_id=1, message_id=2),
                               edit_message_text=AsyncMock(), answer=AsyncMock())

    first = query()
    asyncio.run(handle_admin_actions(first, "give_resources", context, config, db))
    token = first.edit_message_text.call_args.kwargs["reply_markup"].inline_keyboard[0][0].callback_data.split(":")[-1]
    second = query()
    asyncio.run(handle_admin_actions(second, f"resource_adjust:country:select:{token}", context, config, db))
    buttons = [button for row in second.edit_message_text.call_args.kwargs["reply_markup"].inline_keyboard
               for button in row]
    assert any("Cap-exempt" in button.text and "Divisions" in button.text for button in buttons)
    assert any(button.callback_data == "admin:resource_adjust:help" for button in buttons)
    exempt_button = next(button for button in buttons if "Cap-exempt" in button.text and "Divisions" in button.text)
    third = query()
    asyncio.run(handle_admin_actions(third, exempt_button.callback_data[6:], context, config, db))
    prompt = third.edit_message_text.call_args.args[0]
    assert "5 exempt, 10 regular, 15 total" in prompt
    assert context.user_data["awaiting_input"]["input_type"] == "string"


def test_admin_pool_selector_has_ukrainian_label():
    config = BotConfig(bot_token="token", enable_i18n=True, default_language="uk")
    translator = I18nManager(config).get_translator("uk")
    context = SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={}))
    keyboard = _build_resource_keyboard(
        context, ["divisions"], "admin:resource_adjust:resource", "admin:panel:back",
        translate=translator, exempt_resources=["divisions"],
    )
    assert any("Поза лімітом" in button.text and "Дивізії" in button.text
               for row in keyboard.inline_keyboard for button in row)


@pytest.mark.parametrize("language,fragment", [
    ("en", "10 regular + 5 cap-exempt"),
    ("uk", "10 звичайних + 5 поза лімітом"),
])
def test_country_strength_presentation_is_localized(language, fragment):
    translator = I18nManager(BotConfig(bot_token="token", enable_i18n=True,
                                       default_language=language)).get_translator(language)
    text = describe_country(build_country(country()), {}, translator=translator)
    assert build_country(country()).all_resources()["divisions"] == 10
    assert "15 (" in text and fragment in text
    empty = country(exempt=0)
    text = describe_country(build_country(empty), {}, translator=translator)
    assert "10 (" not in text
    assert "cap_exempt" not in text


def test_trade_uses_regular_only_and_rejects_aliases():
    source = state(3, 20)
    trade = SimpleNamespace(from_country="A", to_country="B",
                            offer_from={"divisions": 5}, offer_to={})
    assert validate_trade(source, trade) == "insufficient_resources"
    trade.offer_from = {"divisions": 3}
    assert validate_trade(source, trade) is None
    apply_trade(source, trade)
    assert (regular_balance(source["countries"]["A"], "divisions"),
            cap_exempt_balance(source["countries"]["A"], "divisions")) == (0, 20)
    assert regular_balance(source["countries"]["B"], "divisions") == 3
    source["countries"]["A"]["extra_resources"] = {"cap_exempt.divisions": 100}
    trade.offer_from = {"cap_exempt.divisions": 5}
    assert validate_trade(source, trade) == "invalid_offers"


@pytest.mark.parametrize("language,fragment", [
    ("en", "3 regular 🪖 Divisions"),
    ("uk", "3 звичайних одиниць ресурсу 🪖 Дивізії"),
])
def test_trade_amount_prompt_shows_regular_balance(tmp_path, language, fragment):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country(3, 20))
    db.create_country("B", {**country(0, 0), "name": "B"})
    db.register_player(11)
    db.add_player_country(11, "A")
    config = BotConfig(bot_token="token", enable_i18n=True, default_language=language)
    context = SimpleNamespace(user_data={"trade_draft": {
        "actor": 11, "id": "draft", "origin": "A", "target": "B",
        "offer_from": {}, "offer_to": {},
    }}, application=SimpleNamespace(bot_data={
        "i18n": I18nManager(config), "tradable_resources": ["divisions"],
    }))
    query = SimpleNamespace(from_user=SimpleNamespace(id=11),
                            message=SimpleNamespace(chat_id=1, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    asyncio.run(handle_trade_actions(query, ["resource", "from", "divisions"],
                                     context, config, db))
    assert fragment in query.edit_message_text.call_args.args[0]
    context.user_data.pop("awaiting_amount", None)
    context.application.bot_data["tradable_resources"] = ["cap_exempt.divisions"]
    forged = SimpleNamespace(from_user=SimpleNamespace(id=11),
                             message=SimpleNamespace(chat_id=1, message_id=2),
                             edit_message_text=AsyncMock(), answer=AsyncMock())
    asyncio.run(handle_trade_actions(forged, ["resource", "from", "cap_exempt.divisions"],
                                     context, config, db))
    forged.answer.assert_awaited()
    forged.edit_message_text.assert_not_awaited()
    assert "awaiting_amount" not in context.user_data


def test_decision_and_deferred_trigger_share_pool_accounting(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country())
    db.commit(lambda data: data["admins"].append(99))
    decision = db.upsert_control_decision("A", {
        "number": 1, "name": "Military change", "max_uses": 1,
        "effects": [effect("add_cap_exempt", 2)],
    })
    TriggerService(db).save(actor_user_id=99, candidate={
        "name": "Later losses", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 2, "conditions": [],
        "action": {"kind": "effects", "effects": [effect("add_resource", -12)]},
    })
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["countries"]["A"]["cap_exempt"]["divisions"] == 7
    MoveService(db).progress(caps={}, expected_move=2)
    record = db.snapshot()["countries"]["A"]
    assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (0, 5)


def test_resolution_military_effect_uses_same_boundary(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country())
    db.register_player(11)
    db.add_player_country(11, "A")
    service = ResolutionService(db, config=BotConfig(bot_token="token"), clock=lambda: 100.0)
    created = service.create(
        source_kind="decision", source_id="decision-1", source_country="A",
        source_use_id="use-1", source_move=1, available_move=1,
        source_definition={"id": "decision-1", "description": "Military choice"},
        title={"en": "Loss", "uk": "Втрати"}, description={"en": "Loss", "uk": "Втрати"},
        stages=[{"id": "choice", "kind": "choice",
                 "scope": {"kind": "country", "country": "A"},
                 "options": [
                     {"id": "yes", "label": {"en": "Yes", "uk": "Так"},
                      "result": "success", "effects": [effect("add_resource", -12)]},
                     {"id": "no", "label": {"en": "No", "uk": "Ні"},
                      "result": "failure", "effects": []},
                 ]}],
    ).resolution
    result = service.respond(resolution_id=created["id"], expected_revision=created["revision"],
                             stage_id="choice", expected_stage_revision=created["stage_revision"],
                             option_id="yes", actor_user_id=11)
    assert result.status == "resolved"
    record = db.snapshot()["countries"]["A"]
    assert (regular_balance(record, "divisions"), cap_exempt_balance(record, "divisions")) == (0, 3)


def test_trade_and_unit_adjustment_observe_one_current_regular_balance(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country(3, 20))
    db.create_country("B", {**country(0, 0), "name": "B"})
    for player, name in ((11, "A"), (22, "B")):
        db.register_player(player)
        db.add_player_country(player, name)
    service = TradeService(db, clock=lambda: 1.0)
    with pytest.raises(ValueError, match="invalid_offers"):
        service.create(from_country="A", to_country="B",
                       offer_from={"cap_exempt.divisions": 3}, offer_to={},
                       trade_type="silent", timeout_seconds=100)
    trade = service.create(from_country="A", to_country="B", offer_from={"divisions": 3},
                           offer_to={}, trade_type="silent", timeout_seconds=100)
    assert service.set_signature(trade_id=trade.trade_id, user_id=11,
                                 signed=True, caps={}).status == "signed"
    start = Barrier(2)

    def take():
        start.wait()
        db.commit(lambda data: apply_resource_change(data["countries"]["A"], "divisions", -2))

    def sign():
        start.wait()
        return service.set_signature(trade_id=trade.trade_id, user_id=22,
                                     signed=True, caps={}).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        take_future = pool.submit(take)
        sign_future = pool.submit(sign)
        take_future.result()
        status = sign_future.result()
    snapshot = db.snapshot()
    a = snapshot["countries"]["A"]
    b = snapshot["countries"]["B"]
    if status == "success":
        assert (regular_balance(a, "divisions"), cap_exempt_balance(a, "divisions")) == (0, 18)
        assert regular_balance(b, "divisions") == 3
    else:
        assert status == "insufficient_resources"
        assert (regular_balance(a, "divisions"), cap_exempt_balance(a, "divisions")) == (1, 20)
        assert regular_balance(b, "divisions") == 0


def test_trade_cap_recalculation_keeps_exempt_pool(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country(3, 20))
    db.create_country("B", {**country(0, 4), "name": "B"})
    for player, name in ((11, "A"), (22, "B")):
        db.register_player(player)
        db.add_player_country(player, name)
    service = TradeService(db, clock=lambda: 1.0)
    trade = service.create(from_country="A", to_country="B", offer_from={"divisions": 3},
                           offer_to={}, trade_type="silent", timeout_seconds=100)
    assert service.set_signature(trade_id=trade.trade_id, user_id=11,
                                 signed=True, caps={}).status == "signed"
    assert service.set_signature(trade_id=trade.trade_id, user_id=22,
                                 signed=True, caps={"divisions": {"max": 2}}).status == "success"
    snapshot = db.snapshot()
    assert (regular_balance(snapshot["countries"]["A"], "divisions"),
            cap_exempt_balance(snapshot["countries"]["A"], "divisions")) == (0, 20)
    assert (regular_balance(snapshot["countries"]["B"], "divisions"),
            cap_exempt_balance(snapshot["countries"]["B"], "divisions")) == (2, 4)


def test_persisted_forged_trade_cannot_transfer_exempt_units(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", country(3, 20))
    db.create_country("B", {**country(0, 0), "name": "B"})
    for player, name in ((11, "A"), (22, "B")):
        db.register_player(player)
        db.add_player_country(player, name)
    service = TradeService(db, clock=lambda: 1.0)
    trade = service.create(from_country="A", to_country="B", offer_from={"divisions": 3},
                           offer_to={}, trade_type="silent", timeout_seconds=100)
    db.commit(lambda data: data["trades"][trade.trade_id]["offer_from"].update(divisions=5))
    assert service.set_signature(trade_id=trade.trade_id, user_id=11,
                                 signed=True, caps={}).status == "signed"
    assert service.set_signature(trade_id=trade.trade_id, user_id=22,
                                 signed=True, caps={}).status == "insufficient_resources"
    assert (regular_balance(db.snapshot()["countries"]["A"], "divisions"),
            cap_exempt_balance(db.snapshot()["countries"]["A"], "divisions")) == (3, 20)
    assert regular_balance(db.snapshot()["countries"]["B"], "divisions") == 0
