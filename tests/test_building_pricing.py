"""G3b: explicit free construction, safe invalid prices and positive underflow."""
from concurrent.futures import ThreadPoolExecutor
import json
from threading import Barrier
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application.countries import CountryService
from bot.application.triggers import TriggerService
from bot.config import BotConfig, CountryModifiers, PurchasePrices, PurchasePriceModifiers
from bot.database import Database, fresh_country_record
from bot.domain.campaign_modifiers import CampaignModifier, resolve_effective_modifiers
from bot.domain.building_purchase import assess_building_purchase
from bot.domain.economy import purchase_cost
from bot.domain.spirits import normalize_spirit
from bot.i18n import I18nManager
from bot.telegram import country as ui
from bot.telegram.admin_economy import _apply_modifier_update
from bot.telegram import admin_campaign_modifiers as campaign_ui
from bot.telegram.admin_spirits import apply_spirit_input
from bot.utils import build_country


RESOURCE = "military_factories"
KEY = "military_factory_cost_multiplier"
BUILDINGS = [("factories", "factory_cost_multiplier"), (RESOURCE, KEY),
             ("shipyards", "shipyard_cost_multiplier")]
INVALID = [-1, float("nan"), float("inf"), -float("inf"), "bad", None, True,
           "1e-999", 10 ** 400]


def campaign(ident="c", factor=.5, **changes):
    return {**dict(id=ident, name=ident, enabled=True, target_mode="one",
                target_countries=["A"], modifier_key=KEY, multiplier=factor,
                conditions=[]), **changes}


def spirit(ident="s", factor=.5):
    return dict(id=ident, revision=1, name=ident, description="", country="A",
                active=True, modifiers={KEY: factor})


def world(tmp_path, *, money=1000, static=1, wt=0, campaigns=None, spirits=None):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.replace_data({"countries": {"A": fresh_country_record({"name": "A",
        "resources": {"money": money, RESOURCE: 0, "factories": 0, "shipyards": 0},
        "modifiers": {KEY: static}})},
        "players": {"1": {"user_id": 1, "registered": True, "countries": ["A"]}},
        "global_variables": {"move_number": 1, "tension": wt},
        "campaign_modifiers": campaigns or [], "spirits": spirits or {},
        "campaign_state_seen": True})
    return db


def buy(db, *, base=250, global_factor=1, quantity=1, resource=RESOURCE, key=KEY):
    return CountryService(db).purchase_building_for_player(
        actor_user_id=1, country="A", resource=resource, quantity=quantity,
        base_prices={resource: base}, global_modifiers={resource: global_factor},
        modifier_key=key)


def displayed(db, *, base=250, global_factor=1):
    snapshot = db.snapshot()
    config = BotConfig(bot_token="fake", purchase_prices={RESOURCE: base},
                       purchase_price_modifiers={RESOURCE: global_factor})
    cost = ui._calculate_purchase_cost(config, build_country(snapshot["countries"]["A"]),
        RESOURCE, effective_modifiers=resolve_effective_modifiers(snapshot, "A"),
        snapshot=snapshot)
    assessment = assess_building_purchase(snapshot, "A", RESOURCE,
        {RESOURCE: base}, {RESOURCE: global_factor}, KEY)
    assert assessment.unit_price == cost
    return cost


def unchanged_rejection(db, call, status, monkeypatch):
    before, disk = db.snapshot(), db.path.read_bytes()
    write = Mock(side_effect=AssertionError("rejected purchase attempted a write"))
    with monkeypatch.context() as patch:
        patch.setattr(db, "_write", write)
        assert call().status == status
    assert db.snapshot() == before
    assert db.path.read_bytes() == disk
    write.assert_not_called()


@pytest.mark.core
@pytest.mark.parametrize("base,global_factor,static,status,cost", [
    (0, 1, 1, "success", 0), (-250, 1, 1, "unavailable", 0),
    (250, 0, 1, "success", 0), (250, -1, 1, "unavailable", 0),
    (250, 1, 0, "success", 0), (250, 1, -1, "unavailable", 0),
    (250, 1e-200, 1e-200, "insufficient", 1),
])
def test_seven_g3_probes(tmp_path, monkeypatch, base, global_factor, static, status, cost):
    db = world(tmp_path, money=0, static=static)
    if status != "success":
        unchanged_rejection(db, lambda: buy(db, base=base, global_factor=global_factor),
                            status, monkeypatch)
    else:
        result = buy(db, base=base, global_factor=global_factor)
        assert (result.status, result.cost, result.after) == (
            status, cost, {"money": 0, RESOURCE: 1})
        facts = list(db.snapshot()["event_facts"].values())
        assert [f["kind"] for f in facts] == ["resource_changed", "construction_completed"]
        assert facts[0]["payload"]["applied_delta"] == 1
        assert facts[0]["payload"]["resource"] == RESOURCE
        assert facts[1]["payload"] == {"resource": RESOURCE, "quantity": 1}
        assert len({f["cause_id"] for f in facts}) == 1
        assert all(f["source"]["kind"] == "building_purchase" for f in facts)
        assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize("resource,key", BUILDINGS)
@pytest.mark.parametrize("base,global_factor,static,wt,cost", [
    (0, 1, 1, 0, 0), (250, 0, 1, 68, 0), (250, 1, 0, 68, 0),
    (0, 1, 1, 68, 50), (0, .5, .5, 68, 13), (0, 0, 1, 68, 0),
    (250, 1e-6, 1, 0, 1), (250, 1.2, .5, 68, 180),
])
def test_zero_wt_and_ordinary_rounding(tmp_path, resource, key, base, global_factor, static, wt, cost):
    db = world(tmp_path, wt=wt)
    db.commit(lambda s: s["countries"]["A"]["modifiers"].update({key: static}))
    result = buy(db, resource=resource, key=key, base=base, global_factor=global_factor, quantity=3)
    assert (result.status, result.cost) == ("success", cost * 3)
    assert result.after == {"money": 1000 - cost * 3, resource: 3}
    assert len(db.snapshot()["event_facts"]) == (2 if cost == 0 else 3)


@pytest.mark.parametrize("value", INVALID)
@pytest.mark.parametrize("location", ["base", "global", "static", "campaign", "spirit"])
def test_invalid_prices_reject_without_writes_even_with_free_base(tmp_path, monkeypatch, value, location):
    db = world(tmp_path)
    args = {"base": 0}
    if location == "base":
        args["base"] = value
    elif location == "global":
        args["global_factor"] = value
    elif location == "static":
        db.commit(lambda s: s["countries"]["A"]["modifiers"].update({KEY: value}))
    elif location == "campaign":
        db.commit(lambda s: s.update(campaign_modifiers=[campaign(factor=value)]))
    else:
        db.commit(lambda s: s.update(spirits={"s": spirit(factor=value)}))
    unchanged_rejection(db, lambda: buy(db, **args), "unavailable", monkeypatch)


@pytest.mark.parametrize("value", INVALID)
@pytest.mark.parametrize("model,field", [(PurchasePrices, RESOURCE), (PurchasePriceModifiers, RESOURCE),
                                        (CountryModifiers, KEY)])
def test_configuration_rejects_invalid_pricing(model, field, value):
    with pytest.raises(ValueError):
        model(**{field: value})


@pytest.mark.parametrize("model,field", [(PurchasePrices, RESOURCE), (PurchasePriceModifiers, RESOURCE),
                                        (CountryModifiers, KEY)])
def test_configuration_accepts_explicit_zero(model, field):
    assert getattr(model(**{field: 0}), field) == 0


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), -float("inf"), "bad"])
def test_campaign_and_spirit_authoring_reject_invalid_prices(value):
    with pytest.raises(ValueError):
        CampaignModifier.from_mapping(campaign(factor=value))
    with pytest.raises(ValueError):
        normalize_spirit(spirit(factor=value))


@pytest.mark.parametrize("kind", ["campaign", "spirit"])
def test_zero_dynamic_price_factors_are_intentional_free_construction(tmp_path, kind):
    db = world(tmp_path, money=0, wt=68,
               campaigns=[campaign(factor=0)] if kind == "campaign" else [],
               spirits={"s": spirit(factor=0)} if kind == "spirit" else {})
    assert displayed(db) == 0
    result = buy(db, quantity=2)
    assert (result.status, result.cost, result.after) == ("success", 0, {"money": 0, RESOURCE: 2})
    assert len(db.snapshot()["event_facts"]) == 2
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


def test_other_dynamic_modifier_keys_still_require_positive_factors():
    with pytest.raises(ValueError):
        CampaignModifier.from_mapping(campaign(factor=0, modifier_key="factory_production"))
    raw = spirit()
    raw["modifiers"] = {"division_cap_multiplier": 0}
    with pytest.raises(ValueError):
        normalize_spirit(raw)


@pytest.mark.parametrize("base", [.1, -.1, "0.1"])
def test_base_config_cannot_truncate_fractional_price_to_free(base):
    with pytest.raises(ValueError):
        PurchasePrices(**{RESOURCE: base})


def test_large_integer_base_configuration_is_preserved():
    base = 2 ** 53 + 1
    assert PurchasePrices(**{RESOURCE: base}).military_factories == base


@pytest.mark.parametrize("kind", ["static", "campaign", "spirit"])
def test_malformed_pricing_containers_reject_safely(tmp_path, monkeypatch, kind):
    db = world(tmp_path)
    def corrupt(state):
        if kind == "static":
            state["countries"]["A"]["modifiers"] = None
        elif kind == "campaign":
            state["campaign_modifiers"] = None
        else:
            state["spirits"] = None
    db.commit(corrupt)
    assert displayed(db) is None
    unchanged_rejection(db, lambda: buy(db), "unavailable", monkeypatch)


@pytest.mark.parametrize("base,global_factor,static,expected", [
    (0, 1, 1, 0), (250, 0, 1, 0), (250, 1, 0, 0),
    (250, 1e-200, 1e-200, 1), (250, 5e-324, 1, 1),
    (250, 1e308, 2, None), (-1, 0, 1, None),
    (250, 0, float("nan"), None), (250, float("inf"), 0, None),
])
def test_pure_purchase_cost_policy(base, global_factor, static, expected):
    assert purchase_cost({RESOURCE: base}, {RESOURCE: global_factor}, {KEY: static},
                         RESOURCE, KEY) == expected


def test_inapplicable_dynamic_factors_do_not_change_price(tmp_path):
    db = world(tmp_path, campaigns=[campaign(factor="bad", conditions=["money < 0"]),
        campaign("other", "bad", target_countries=["Missing"]), campaign("off", "bad", enabled=False)],
        spirits={"s": {**spirit(factor="bad"), "active": False}})
    assert displayed(db) == 250
    assert buy(db).cost == 250


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("kind", ["campaign", "spirit"])
@pytest.mark.parametrize("value", ["0", "1e-999"])
@pytest.mark.anyio
async def test_dynamic_authoring_distinguishes_zero_from_text_underflow(tmp_path, monkeypatch, language, kind, value):
    db = world(tmp_path)
    config = BotConfig(bot_token="fake", enable_i18n=True, default_language=language)
    translate = I18nManager(config).get_translator(language)
    state = {"translator": translate, "flow": "campaign_modifiers", "draft": campaign(),
             "spirit_draft": spirit(), "spirit_input": "modifier", "spirit_modifier": KEY}
    context = NS(user_data={"admin_state": state}, application=NS(bot_data={"config": config}))
    message = NS(reply_text=AsyncMock())
    before, disk = db.snapshot(), db.path.read_bytes()
    if kind == "campaign":
        monkeypatch.setattr(campaign_ui, "_prompt_conditions", AsyncMock())
        monkeypatch.setattr(campaign_ui, "_invalid_input", AsyncMock())
        await campaign_ui._apply_campaign_modifier_multiplier(context, db, value, message)
        actual = state["draft"]["multiplier"]
        if value != "0":
            campaign_ui._invalid_input.assert_awaited_once()
    else:
        await apply_spirit_input(context, db, value, message)
        actual = state["spirit_draft"]["modifiers"][KEY]
    assert actual == (0 if value == "0" else .5)
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.core
@pytest.mark.parametrize("kind", ["static_global", "campaign", "spirit", "mixed", "recovery"])
def test_positive_underflow_display_execution_and_reload(tmp_path, monkeypatch, kind):
    db = world(tmp_path, money=3)
    global_factor = 1
    if kind == "static_global":
        global_factor = 1e-200
        db.commit(lambda s: s["countries"]["A"]["modifiers"].update({KEY: 1e-200}))
    else:
        factors = [1e-200, 1e-200]
        if kind == "recovery":
            # An underflowed intermediate can recover to a price much larger than 1.
            factors += [1e200, 1e200]
        if kind in {"campaign", "recovery"}:
            db.commit(lambda s: s.update(campaign_modifiers=[campaign(str(i), v) for i, v in enumerate(factors)]))
        elif kind == "spirit":
            db.commit(lambda s: s.update(spirits={str(i): spirit(str(i), v) for i, v in enumerate(factors)}))
        else:
            db.commit(lambda s: s.update(campaign_modifiers=[campaign(factor=1e-200)],
                                         spirits={"s": spirit(factor=1e-200)}))
    expected = 250 if kind == "recovery" else 1
    assert displayed(db, global_factor=global_factor) == expected
    if kind == "recovery":
        unchanged_rejection(db, lambda: buy(db), "insufficient", monkeypatch)
    else:
        result = buy(db, global_factor=global_factor, quantity=2)
        assert (result.status, result.cost, result.after) == ("success", 2, {"money": 1, RESOURCE: 2})
        facts = list(db.snapshot()["event_facts"].values())
        assert [f["kind"] for f in facts] == ["resource_changed", "resource_changed", "construction_completed"]
        assert [f["payload"]["applied_delta"] for f in facts[:2]] == [-2, 2]
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.snapshot() == db.snapshot()
    assert displayed(loaded, global_factor=global_factor) == expected


@pytest.mark.parametrize("kind", ["global_static", "base", "campaign", "spirit", "mixed"])
def test_finite_inputs_with_nonfinite_composition_are_rejected(tmp_path, monkeypatch, kind):
    db = world(tmp_path)
    args = {}
    if kind == "global_static":
        db.commit(lambda s: s["countries"]["A"]["modifiers"].update({KEY: 1e200}))
        args["global_factor"] = 1e200
    elif kind == "base":
        args.update(base=1e308, global_factor=2)
    elif kind == "campaign":
        db.commit(lambda s: s.update(campaign_modifiers=[campaign("a", 1e200), campaign("b", 1e200)]))
    elif kind == "spirit":
        db.commit(lambda s: s.update(spirits={"a": spirit("a", 1e200), "b": spirit("b", 1e200)}))
    else:
        db.commit(lambda s: s.update(campaign_modifiers=[campaign(factor=1e200)],
                                     spirits={"s": spirit(factor=1e200)}))
    unchanged_rejection(db, lambda: buy(db, **args), "unavailable", monkeypatch)


@pytest.mark.parametrize("kind", ["static", "campaign", "spirit"])
@pytest.mark.parametrize("value", ["bad", -1, "NaN", "Infinity", "-Infinity"])
def test_malformed_legacy_pricing_survives_reload_and_rejects(tmp_path, monkeypatch, kind, value):
    db = world(tmp_path)
    state = db.snapshot()
    if kind == "static":
        state["countries"]["A"]["modifiers"][KEY] = value
    elif kind == "campaign":
        state["campaign_modifiers"] = [campaign(factor=value)]
    else:
        state["spirits"] = {"s": spirit(factor=value)}
    db.path.write_text(json.dumps(state), encoding="utf-8")
    disk = db.path.read_bytes()
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.path.read_bytes() == disk
    assert loaded.snapshot() == state
    assert displayed(loaded) is None
    unchanged_rejection(loaded, lambda: buy(loaded), "unavailable", monkeypatch)


@pytest.mark.core
def test_free_construction_triggers_and_atomic_rollback(tmp_path, monkeypatch):
    db = world(tmp_path, money=0)
    db.add_admin(10)
    definition = TriggerService(db).save(actor_user_id=10, candidate={
        "name": "Construction", "enabled": True,
        "source": {"kind": "construction_count", "country": "A", "types": [RESOURCE],
                   "threshold": 2, "repeat": "each_threshold"},
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "oil", "value": 3}]},
    }).definition
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(db._store, "save", Mock(side_effect=OSError("synthetic write failure")))
        with pytest.raises(OSError):
            buy(db, base=0, quantity=2)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert buy(db, base=0, quantity=2).status == "success"
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == 0
    assert state["countries"]["A"]["resources"][RESOURCE] == 2
    assert state["countries"]["A"]["resources"]["oil"] == 3
    facts = list(state["event_facts"].values())
    assert len(facts) == 3
    assert not any(f["payload"].get("resource") == "money" for f in facts)
    assert len(state["trigger_occurrences"]) == 1
    assert state["trigger_counter_progress"][definition["id"]]["total"] == 1
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.snapshot() == state


@pytest.mark.parametrize("free", [False, True])
@pytest.mark.parametrize("gate", ["global_cap", "country_cap", "disabled", "ownership", "quantity", "funds"])
def test_price_policy_preserves_live_purchase_gates(tmp_path, monkeypatch, free, gate):
    db = world(tmp_path, money=0 if gate == "funds" else 1000)
    args = {"base": 0 if free else 250}
    status = "capped"
    if gate == "global_cap":
        db.commit(lambda s: s.update(resource_caps={RESOURCE: {"max": 0}}))
    elif gate == "country_cap":
        db.commit(lambda s: s["countries"]["A"].update(resource_caps={RESOURCE: {"max": 0}}))
    elif gate == "disabled":
        db.commit(lambda s: s["countries"]["A"].update(disabled_resources=[RESOURCE]))
        status = "disabled"
    elif gate == "ownership":
        db.commit(lambda s: s["players"]["1"].update(countries=[]))
        status = "unauthorized"
    elif gate == "quantity":
        args["quantity"] = 0
        status = "invalid"
    elif free:
        assert buy(db, **args).status == "success"
        return
    else:
        status = "insufficient"
    unchanged_rejection(db, lambda: buy(db, **args), status, monkeypatch)


@pytest.mark.parametrize("free", [False, True])
def test_concurrent_and_duplicate_sequential_purchases(tmp_path, free):
    db = world(tmp_path, money=0 if free else 250)
    # For free construction a cap supplies the competing limit.
    if free:
        db.commit(lambda s: s.update(resource_caps={RESOURCE: {"max": 1}}))
    barrier = Barrier(2)
    def race(_):
        barrier.wait()
        return buy(db, base=0 if free else 250).status
    with ThreadPoolExecutor(2) as pool:
        assert sorted(pool.map(race, range(2))) == sorted(["success", "capped" if free else "insufficient"])
    assert db.snapshot()["countries"]["A"]["resources"][RESOURCE] == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0
    assert len(db.snapshot()["event_facts"]) == (2 if free else 3)
    db.commit(lambda s: s.update(resource_caps={}))
    db.commit(lambda s: s["countries"]["A"]["resources"].update(money=500))
    for _ in range(2):
        assert buy(db, base=0 if free else 250).cost == (0 if free else 250)
    state = db.snapshot()
    assert state["countries"]["A"]["resources"][RESOURCE] == 3
    assert state["countries"]["A"]["resources"]["money"] == (500 if free else 0)
    assert len(state["event_facts"]) == (6 if free else 9)
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


@pytest.mark.core
def test_display_and_execution_recheck_live_conditions_spirits_and_wt(tmp_path):
    db = world(tmp_path, campaigns=[campaign(conditions=["money >= 900"])], spirits={"s": spirit()})
    assert displayed(db) == 63
    db.commit(lambda s: s["countries"]["A"]["resources"].update(money=800))
    assert displayed(db) == 125
    assert buy(db).cost == 125
    db.commit(lambda s: s["spirits"]["s"].update(active=False))
    assert displayed(db) == 250
    db.commit(lambda s: s["global_variables"].update(tension=68))
    assert displayed(db) == 300
    assert buy(db).cost == 300


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("static", [0, "bad", 1e-200])
@pytest.mark.anyio
async def test_purchase_ui_free_invalid_and_underflow(tmp_path, monkeypatch, language, static):
    db = world(tmp_path, static=static)
    config = BotConfig(bot_token="fake", enable_i18n=True, default_language=language,
                       purchase_price_modifiers={RESOURCE: 1e-200})
    context = NS(application=NS(bot_data={"db": db, "config": config, "i18n": I18nManager(config)}), user_data={})
    query = NS(from_user=NS(id=1, full_name="Synthetic", username=None),
               message=NS(reply_text=AsyncMock()), answer=AsyncMock(), edit_message_text=AsyncMock())
    monkeypatch.setattr(ui, "show_country_view", AsyncMock())
    snapshot = db.snapshot()
    translate = context.application.bot_data["i18n"].get_translator(language)
    keyboard = ui._build_country_view_keyboard(config, build_country(snapshot["countries"]["A"]),
        translate, resource_emojis={}, snapshot=snapshot)
    buttons = [b for row in keyboard.inline_keyboard for b in row if b.callback_data.endswith(f"buy:{RESOURCE}")]
    if static == "bad":
        assert not buttons
        unchanged = db.path.read_bytes()
    else:
        assert len(buttons) == 1
        assert str(0 if static == 0 else 1) in buttons[0].text
    await ui._handle_country_purchase(query, RESOURCE, context, config, db, country_name="A")
    if static == "bad":
        assert db.snapshot() == snapshot and db.path.read_bytes() == unchanged
        assert query.answer.await_args.kwargs["show_alert"] is True
    else:
        cost = 0 if static == 0 else 1
        assert db.snapshot()["countries"]["A"]["resources"]["money"] == 1000 - cost
        assert db.snapshot()["countries"]["A"]["resources"][RESOURCE] == 1
        assert str(cost) in query.answer.await_args.args[0]


@pytest.mark.parametrize("change,expected_cost", [
    ("condition", 125), ("spirit", 125), ("wt", 75),
    ("ownership", None), ("funds", None), ("invalid_price", None),
])
@pytest.mark.anyio
async def test_ui_precheck_does_not_freeze_transactional_price(tmp_path, monkeypatch, change, expected_cost):
    db = world(tmp_path, campaigns=[campaign(conditions=["money >= 900"])], spirits={"s": spirit()})
    config = BotConfig(bot_token="fake", enable_i18n=True, default_language="en")
    context = NS(application=NS(bot_data={"db": db, "config": config, "i18n": I18nManager(config)}), user_data={})
    query = NS(from_user=NS(id=1, full_name="Synthetic", username=None),
               message=NS(reply_text=AsyncMock()), answer=AsyncMock(), edit_message_text=AsyncMock())
    assert displayed(db) == 63
    original = db.commit
    boundary = []
    def update(state):
        record = state["countries"]["A"]
        if change == "condition":
            record["resources"]["money"] = 800
        elif change == "spirit":
            state["spirits"]["s"]["active"] = False
        elif change == "wt":
            state["global_variables"]["tension"] = 68
        elif change == "ownership":
            state["players"]["1"]["countries"] = []
        elif change == "funds":
            record["resources"]["money"] = 0
        else:
            record["modifiers"][KEY] = "bad"
    def interleaved(mutator, **kwargs):
        original(update)
        boundary.append(db.snapshot())
        return original(mutator, **kwargs)
    monkeypatch.setattr(db, "commit", interleaved)
    monkeypatch.setattr(ui, "show_country_view", AsyncMock())
    await ui._handle_country_purchase(query, RESOURCE, context, config, db, country_name="A")
    state, before = db.snapshot(), boundary[0]
    if expected_cost is None:
        assert state == before
        assert query.answer.await_args.kwargs["show_alert"] is True
    else:
        assert state["countries"]["A"]["resources"]["money"] == before["countries"]["A"]["resources"]["money"] - expected_cost
        assert state["countries"]["A"]["resources"][RESOURCE] == 1
        assert len(state["event_facts"]) - len(before["event_facts"]) == 3
        assert str(expected_cost) in query.answer.await_args.args[0]


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("value", [-1, "nan", "inf", "-inf", "1e-999", 0])
@pytest.mark.anyio
async def test_admin_static_price_validation(tmp_path, language, value):
    db = world(tmp_path)
    config = BotConfig(bot_token="fake", enable_i18n=True, default_language=language)
    context = NS(application=NS(bot_data={"db": db, "config": config, "i18n": I18nManager(config)}),
                 user_data={"admin_state": {"country": "A", "modifier": KEY}})
    message = NS(reply_text=AsyncMock())
    before, disk = db.snapshot(), db.path.read_bytes()
    await _apply_modifier_update(context, config, db, value, message)
    if value == 0:
        assert db.snapshot()["countries"]["A"]["modifiers"][KEY] == 0
    else:
        assert db.snapshot() == before and db.path.read_bytes() == disk
        assert context.user_data["admin_state"]["modifier"] == KEY
    message.reply_text.assert_awaited_once()
