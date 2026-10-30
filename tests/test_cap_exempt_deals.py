"""Generic fixed exchanges into disjoint military output pools."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
from pathlib import Path
from threading import Barrier
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from pydantic import ValidationError

from bot.application.countries import CountryService
from bot.application.triggers import TriggerService
from bot.config import BotConfig, CountryConfig, CountryModifiers, load_config
from bot.database import Database, country_record_from_template, initialise_from_config
from bot.domain.deals import normalize_deal
from bot.domain.resources import total_military_strength
from bot.i18n import I18nManager
from bot.telegram import admin_deals, country as country_ui
from bot.telegram.admin_help import admin_help_text, topic_text
from bot.utils import build_country


DEAL = {"id": "exchange", "label": "Military exchange", "inputs": {"happiness": 20, "money": 100},
        "outputs": {}, "cap_exempt_outputs": {"divisions": 20}, "max_per_move": 0}


def world(tmp_path, deal=None, **balances):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.create_country("Alpha", {"name": "Alpha", "flag": "🏳️",
        "resources": {"happiness": 100, "money": 1000, "divisions": 3, "ships": 2,
                      "steel": 3, "oil": 2, **balances},
        "cap_exempt": {"divisions": 4, "ships": 5}, "modifiers": {}, "players": [],
        "disabled_resources": [], "extra_resources": {"influence": 0}, "deals": [normalize_deal(deal or DEAL)]})
    db.register_player(1)
    db.add_player_country(1, "Alpha")
    db.set_resource_cap("divisions", {"max": 3, "per_resource": {"steel": 1}})
    db.set_resource_cap("ships", {"max": 2, "per_resource": {"oil": 1}})
    return db


def buy(db, quantity=1, **kwargs):
    return CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="Alpha", deal_id="exchange", quantity=quantity, **kwargs)


def assert_unchanged(db, before, disk):
    assert db.snapshot() == before
    assert db.path.read_bytes() == disk
    assert Database(path=db.path, remote_mirror=None).snapshot() == before


@pytest.mark.parametrize("resource,initial", [("divisions", 4), ("ships", 5)])
def test_scaled_exempt_output_bypasses_caps_and_persists(tmp_path, resource, initial):
    deal = {**DEAL, "cap_exempt_outputs": {resource: 20}}
    db = world(tmp_path, deal)
    before = db.snapshot()["countries"]["Alpha"]
    result = buy(db, 2)
    assert result.status == "success"
    assert result.inputs == {"happiness": 40, "money": 200}
    assert result.outputs == {} and result.cap_exempt_outputs == {resource: 40}
    state = db.snapshot()
    record = state["countries"]["Alpha"]
    assert record["resources"] == {**before["resources"], "happiness": 60, "money": 800}
    assert record["cap_exempt"][resource] == initial + 40
    assert total_military_strength(record, resource) == before["resources"][resource] + initial + 40
    assert state["deal_purchases"]["Alpha"]["1"]["exchange"] == 2
    facts = list(state["event_facts"].values())
    assert len(facts) == 3
    assert {fact["source"]["kind"] for fact in facts} == {"deal_purchase"}
    assert len({fact["cause_id"] for fact in facts}) == 1
    gain = next(fact for fact in facts if fact["payload"]["pool"] == "cap_exempt")
    assert gain["payload"] == {"resource": resource, "pool": "cap_exempt", "before": initial,
                               "after": initial + 40, "requested_delta": 40, "applied_delta": 40}
    assert {(fact["payload"]["resource"], fact["payload"]["requested_delta"],
             fact["payload"]["applied_delta"], fact["payload"]["pool"])
            for fact in facts if fact is not gain} == {
                ("money", -200, -200, "regular"), ("happiness", -40, -40, "regular")}
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
    assert build_country(record).deals[0].cap_exempt_outputs == {resource: 20}


def test_unlimited_repeated_purchases_after_reload(tmp_path):
    db = world(tmp_path)
    for _ in range(3):
        assert buy(db).status == "success"
    db = Database(path=db.path, remote_mirror=None)
    assert buy(db, 2).status == "success"
    state = db.snapshot()
    assert state["deal_purchases"]["Alpha"]["1"]["exchange"] == 5
    assert state["countries"]["Alpha"]["cap_exempt"]["divisions"] == 104
    assert state["countries"]["Alpha"]["resources"]["happiness"] == 0


def test_finite_limit_rejects_whole_purchase_and_resets_by_move(tmp_path):
    db = world(tmp_path, {**DEAL, "max_per_move": 2})
    assert buy(db).remaining == 1
    before, disk = db.snapshot(), db.path.read_bytes()
    assert buy(db, 2).status == "limit"
    assert_unchanged(db, before, disk)
    assert buy(db).remaining == 0
    db = Database(path=db.path, remote_mirror=None)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert buy(db).status == "limit"
    assert_unchanged(db, before, disk)
    db.commit(lambda state: state["global_variables"].update(move_number=2))
    assert buy(db).status == "success"
    assert db.snapshot()["deal_purchases"]["Alpha"] == {"1": {"exchange": 2}, "2": {"exchange": 1}}


@pytest.mark.parametrize("balances", [
    {"happiness": 19}, {"money": 99}, {"happiness": 19, "money": 99},
])
def test_insufficient_inputs_have_no_mutation_facts_or_count(tmp_path, balances):
    db = world(tmp_path, **balances)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert buy(db).status == "insufficient"
    assert_unchanged(db, before, disk)


@pytest.mark.parametrize("resource", ["divisions", "ships"])
@pytest.mark.parametrize("mixed", [False, True])
def test_regular_military_cap_failure_rejects_exempt_output_too(tmp_path, resource, mixed):
    deal = {**DEAL, "outputs": {resource: 1}}
    if not mixed:
        deal.pop("cap_exempt_outputs")
    db = world(tmp_path, deal)
    before, disk = db.snapshot(), db.path.read_bytes()
    assert buy(db).status == "capped"
    assert_unchanged(db, before, disk)


def test_regular_and_exempt_outputs_succeed_together(tmp_path):
    db = world(tmp_path, {**DEAL, "outputs": {"divisions": 1, "oil": 2},
                         "cap_exempt_outputs": {"divisions": 20, "ships": 5}}, divisions=0)
    result = buy(db, 2)
    assert result.status == "success"
    assert result.outputs == {"divisions": 2, "oil": 4}
    assert result.cap_exempt_outputs == {"divisions": 40, "ships": 10}
    record = db.snapshot()["countries"]["Alpha"]
    assert record["resources"]["divisions"] == 2
    assert record["cap_exempt"] == {"divisions": 44, "ships": 15}
    facts = [fact for fact in db.snapshot()["event_facts"].values()
             if fact["payload"]["resource"] == "divisions"]
    assert {(f["payload"]["pool"], f["payload"]["requested_delta"], f["payload"]["applied_delta"])
            for f in facts} == {("regular", 2, 2), ("cap_exempt", 40, 40)}


@pytest.mark.parametrize("maximum,balances,loser", [
    (1, {}, "limit"), (0, {"money": 100}, "insufficient"),
    (0, {"happiness": 20}, "insufficient"),
])
def test_concurrent_purchases_serialize_limits_and_affordability(tmp_path, maximum, balances, loser):
    db = world(tmp_path, {**DEAL, "max_per_move": maximum}, **balances)
    barrier = Barrier(2)

    def purchase():
        barrier.wait()
        return buy(db).status

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: purchase(), range(2)))
    assert sorted(results) == sorted(["success", loser])
    state = db.snapshot()
    assert state["countries"]["Alpha"]["cap_exempt"]["divisions"] == 24
    assert state["deal_purchases"]["Alpha"]["1"]["exchange"] == 1
    assert len(state["event_facts"]) == 3
    assert Database(path=db.path, remote_mirror=None).snapshot() == state


INVALID_OUTPUTS = [
    {"division": 20}, {"happiness": 1}, {"money": 1}, {"steel": 1}, {"oil": 1},
    {"factories": 1}, {"military_factories": 1}, {"shipyards": 1}, {"influence": 1}, {"cap_exempt.divisions": 1}, {"exempt_divisions": 1},
    {"divisions": -1}, {"divisions": 0}, {"ships": 0}, {"divisions": True},
    {"divisions": 1.5}, {"divisions": "20"}, {"divisions": 20, "oil": 1},
    {}, None, [], [20], 20, "divisions:20", {"divisions": {"value": 20}},
]


@pytest.mark.parametrize("output", INVALID_OUTPUTS)
def test_invalid_exempt_outputs_fail_validation_and_runtime_without_mutation(tmp_path, output):
    invalid = {**DEAL, "cap_exempt_outputs": output}
    with pytest.raises(ValueError):
        normalize_deal(invalid)
    db = world(tmp_path)
    db.commit(lambda state: state["countries"]["Alpha"].update(deals=[invalid]))
    before, disk = db.snapshot(), db.path.read_bytes()
    assert buy(db).status == "unavailable"
    assert_unchanged(db, before, disk)


@pytest.mark.parametrize("resource", ["divisions", "ships"])
def test_exempt_units_cannot_pay_regular_deal_inputs(tmp_path, resource):
    db = world(tmp_path, {**DEAL, "inputs": {resource: 4}})
    before, disk = db.snapshot(), db.path.read_bytes()
    assert buy(db).status == "insufficient"
    assert_unchanged(db, before, disk)


def test_save_failure_rolls_back_resources_count_and_facts(tmp_path):
    db = world(tmp_path)
    before, disk = db.snapshot(), db.path.read_bytes()
    db._store.save = Mock(side_effect=OSError("save failed"))
    with pytest.raises(OSError, match="save failed"):
        buy(db)
    assert_unchanged(db, before, disk)


@pytest.mark.parametrize("case", ["disabled", "stale", "invalid", "unauthorized"])
def test_existing_purchase_guards_apply_to_exempt_deals(tmp_path, case):
    db = world(tmp_path)
    if case == "disabled":
        db.commit(lambda state: state["countries"]["Alpha"].update(disabled_resources=["divisions"]))
    before, disk = db.snapshot(), db.path.read_bytes()
    if case == "unauthorized":
        result = CountryService(db).purchase_deal_for_player(
            actor_user_id=2, country="Alpha", deal_id="exchange", quantity=1)
    else:
        result = buy(db, 0 if case == "invalid" else 1,
                     **({"expected_revision": 2} if case == "stale" else {}))
    assert result.status == case
    assert_unchanged(db, before, disk)


@pytest.mark.parametrize("resource", ["divisions", "ships"])
@pytest.mark.parametrize("accumulation", ["positive_applied_per_move", "positive_requested_per_move"])
def test_generic_trigger_counter_observes_exempt_deal_once(tmp_path, resource, accumulation):
    db = world(tmp_path, {**DEAL, "cap_exempt_outputs": {resource: 20}})
    db.add_admin(10)
    definitions = {}
    for pool in ("regular", "aggregate", "cap_exempt"):
        definitions[pool] = TriggerService(db).save(actor_user_id=10, candidate={
            "name": f"{pool} counter", "enabled": True,
            "source": {"kind": "resource_gain", "country": "Alpha", "resource": resource,
                       "pool": pool, "source_kinds": ["deal_purchase"], "threshold": 10,
                       "accumulation": accumulation, "repeat": "each_threshold"},
            "conditions": [], "action": {"kind": "effects", "effects": [
                {"type": "add_resource", "target": "acting", "resource": "influence", "value": 1}]},
        }).definition
    assert buy(db, 2).status == "success"
    state = db.snapshot()
    assert state["countries"]["Alpha"]["extra_resources"]["influence"] == 4
    assert state["trigger_counter_progress"][definitions["cap_exempt"]["id"]]["total"] == 4
    assert len(state["trigger_occurrences"]) == 4
    assert all(o["status"] == "applied" for o in state["trigger_occurrences"].values())
    assert {o["trigger"]["id"] for o in state["trigger_occurrences"].values()} == {
        definitions["cap_exempt"]["id"]}
    db = Database(path=db.path, remote_mirror=None)
    db.commit(lambda state: None)
    assert db.snapshot() == state
    assert buy(db).status == "success"
    assert len(db.snapshot()["trigger_occurrences"]) == 6


def bootstrap_payload(deal):
    payload = json.loads((Path(__file__).parent / "fixtures" / "campaign_bootstrap.json").read_text())
    payload["campaign_bootstrap"]["countries"][0]["deals"] = [deepcopy(deal)]
    return payload


@pytest.mark.parametrize("omit_regular", [False, True])
def test_config_bootstrap_db_reload_preserve_exempt_definition(tmp_path, monkeypatch, omit_regular):
    monkeypatch.setenv("BOT_TOKEN", "offline-test")
    deal = deepcopy(DEAL)
    if omit_regular:
        deal.pop("outputs")
    payload = bootstrap_payload(deal)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload))
    config = load_config(path)
    db = Database(path=tmp_path / "bootstrap.json", remote_mirror=None)
    assert initialise_from_config(config, db) == "applied"
    assert db.snapshot()["countries"]["Alpha"]["deals"] == [normalize_deal(DEAL)]
    result = CountryService(db).purchase_deal(country="Alpha", deal_id="exchange", quantity=1, move=1)
    assert result.status == "success"
    state = db.snapshot()
    assert state["countries"]["Alpha"]["cap_exempt"]["divisions"] == 23
    assert state["deal_purchases"]["Alpha"]["1"]["exchange"] == 1
    db = Database(path=db.path, remote_mirror=None)
    assert initialise_from_config(config, db) == "already_applied"
    assert db.snapshot() == state


@pytest.mark.parametrize("change", [
    {"cap_exempt_output": {"divisions": 20}}, {"cap_exempt_ouputs": {"divisions": 20}},
    {"cap_exempt_inputs": {"divisions": 1}},
    *[{"cap_exempt_outputs": output} for output in INVALID_OUTPUTS],
])
def test_bootstrap_invalid_exempt_fields_fail_closed_direct_and_file(tmp_path, monkeypatch, change):
    monkeypatch.setenv("BOT_TOKEN", "offline-test")
    payload = bootstrap_payload({**DEAL, **change})
    with pytest.raises(ValidationError):
        BotConfig(**payload)
    path = tmp_path / "config.json"
    path.write_text(json.dumps(payload))
    before, inode = path.read_bytes(), path.stat().st_ino
    with pytest.raises(ValidationError):
        load_config(path)
    assert path.read_bytes() == before and path.stat().st_ino == inode


@pytest.mark.parametrize("deal,expected", [
    ({"id": "fixed", "inputs": {"money": 5}, "outputs": {"oil": 2}},
     {"id": "fixed", "label": "", "inputs": {"money": 5}, "outputs": {"oil": 2},
      "max_per_move": 0, "revision": 1}),
    ({"id": "legacy", "resource": "oil", "price_per_unit": "5"},
     {"id": "legacy", "label": "", "inputs": {"money": 5}, "outputs": {"oil": 1},
      "max_per_move": 0, "revision": 1}),
])
def test_ordinary_deal_persisted_format_stays_identical(tmp_path, deal, expected):
    assert normalize_deal(deal) == expected
    config = CountryConfig(name="Alpha", flag="🏳️", resources={}, deals=[deal])
    assert country_record_from_template(config, CountryModifiers())["deals"] == [expected]
    bootstrap = BotConfig(**bootstrap_payload(deal))
    db = Database(path=tmp_path / "bootstrap.json", remote_mirror=None)
    assert initialise_from_config(bootstrap, db) == "applied"
    assert Database(path=db.path, remote_mirror=None).snapshot()["countries"]["Alpha"]["deals"] == [expected]


@pytest.mark.parametrize("text,outputs,exempt", [
    ("money:100, happiness:20 -> cap-exempt: divisions:20", {}, {"divisions": 20}),
    ("money:100 -> oil:1 ; cap-exempt: divisions:20, ships:5", {"oil": 1}, {"divisions": 20, "ships": 5}),
    ("money:100 -> oil:1", {"oil": 1}, {}),
])
def test_admin_authoring_saves_and_edits_output_pools(tmp_path, monkeypatch, text, outputs, exempt):
    db = world(tmp_path)
    translate = I18nManager(BotConfig(bot_token="test")).get_translator("en")
    context = SimpleNamespace(user_data={"admin_state": {"country": "Alpha", "deal_action": "edit",
        "deal_id": "exchange", "deal_pending": deepcopy(DEAL), "deal_expected_revision": 1,
        "translator": translate}})
    monkeypatch.setattr(admin_deals, "_display_input_prompt", AsyncMock())
    monkeypatch.setattr(admin_deals, "_render_deals_menu", AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=10), reply_text=AsyncMock())
    from test_fixed_deals import _prepare_editor, _editor_action
    _prepare_editor(context, db, edit=True, actor_id=10)
    asyncio.run(admin_deals._apply_deal_bundle(context, db, text, message))
    asyncio.run(admin_deals._apply_deal_max(context, db, 0, message))
    asyncio.run(_editor_action(context, db, ("save",)))
    saved = db.snapshot()["countries"]["Alpha"]["deals"][0]
    assert saved["outputs"] == outputs
    assert saved.get("cap_exempt_outputs", {}) == exempt
    assert saved["revision"] == 2
    assert Database(path=db.path, remote_mirror=None).snapshot()["countries"]["Alpha"]["deals"][0] == saved


@pytest.mark.parametrize("text", [
    "cap-exempt: divisions:20 -> oil:1", "money:100 -> cap-exempt: money:20",
    "money:100 -> cap-exempt: divisions:0", "money:100 -> cap-exempt: divisions:-1",
    "money:100 -> cap-exempt: divisions:20, divisions:1", "money:100 -> cap-exempt:",
    "money:100 -> oil:1 cap-exempt: ships:5", "money:100 -> cap-exempt: ships:5 cap-exempt: ships:1",
    "money:100 -> cap_exempt.divisions:20", "money:100 ->",
])
def test_admin_rejects_invalid_pool_syntax(text):
    with pytest.raises(ValueError):
        admin_deals._parse_bundle_text(text)


@pytest.mark.anyio
@pytest.mark.parametrize("language,label", [("en", "cap-exempt"), ("uk", "поза лімітом")])
@pytest.mark.parametrize("mixed", [False, True])
async def test_localized_deal_button_prompt_and_confirmation(tmp_path, language, label, mixed):
    deal = {**DEAL, "inputs": {"money": 200}, **({"outputs": {"steel": 1}} if mixed else {})}
    db = world(tmp_path, deal)
    config = BotConfig(bot_token="test", enable_i18n=True, default_language=language)
    db.set_player_language(1, language)
    translate = I18nManager(config).get_translator(language)
    assert label in topic_text(translate, "deal_pools")
    assert label in admin_deals._deal_menu_text("Alpha", db.snapshot(), translate=translate)[0]
    actor = SimpleNamespace(id=1, full_name="Player", username=None)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {},
    }), user_data={})
    query = SimpleNamespace(from_user=actor,
        message=SimpleNamespace(message_id=10, reply_text=AsyncMock()),
        edit_message_text=AsyncMock(), answer=AsyncMock())
    await country_ui.show_country_view(query, context, config, db, country_name="Alpha")
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    button = next(button for row in markup.inline_keyboard for button in row if ":deal:" in button.callback_data)
    assert label in button.text and "20" in button.text
    await country_ui.handle_country_actions(query, button.callback_data.split(":")[1:],
        context, config, db, menu_handler=AsyncMock())
    assert label in query.message.reply_text.await_args.args[0]
    assert context.user_data["deal_purchase"]["revision"] == 1
    message = SimpleNamespace(text="2", from_user=actor, reply_text=AsyncMock())
    assert await country_ui.handle_deal_quantity_input(SimpleNamespace(message=message, effective_user=actor), context)
    confirmation = message.reply_text.await_args_list[0].args[0]
    assert label in confirmation and "40" in confirmation and "400" in confirmation
    assert "cap_exempt_outputs" not in confirmation
    assert db.snapshot()["countries"]["Alpha"]["cap_exempt"]["divisions"] == 44
