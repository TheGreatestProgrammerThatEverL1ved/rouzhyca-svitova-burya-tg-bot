"""Fixed Deal bundles, compatibility, and atomic purchase boundaries."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application import CountryService
from bot.config import CountryConfig, CountryModifiers
from bot.database import Database, country_record_from_template
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.deals import normalize_deal
from bot.i18n import I18nManager
from bot.telegram import admin_deals, deal_editor, country as country_ui, text_router
from bot.telegram.admin_help import admin_help_text
from bot.utils import build_country
from bot.config import BotConfig


LEGACY = {"id": "old", "label": "Old oil", "resource": "oil",
          "price_per_unit": "20", "max_per_move": 3}
BUNDLE = {"id": "fixed", "label": "Influence", "inputs": {"money": 75, "steel": 2,
          "factories": 1}, "outputs": {"influence": 1, "oil": 3}, "max_per_move": 3}


def _db(tmp_path, *, deal=None):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", {
        "name": "A", "flag": "🏳️", "resources": {
            "money": 300, "steel": 8, "factories": 3, "oil": 0,
            "divisions": 1, "ships": 0,
        }, "cap_exempt": {"divisions": 10, "ships": 5},
        "extra_resources": {"influence": 0}, "disabled_resources": [],
        "modifiers": {}, "players": [], "deals": [deepcopy(deal or BUNDLE)],
    })
    db.register_player(1, name="Player")
    db.add_player_country(1, "A")
    return db


def test_legacy_normalizes_in_config_builder_and_reload(tmp_path):
    assert normalize_deal(LEGACY)["inputs"] == {"money": 20}
    assert normalize_deal(LEGACY)["outputs"] == {"oil": 1}
    config = CountryConfig(name="A", flag="🏳️", resources={}, deals=[LEGACY])
    assert country_record_from_template(config, CountryModifiers())["deals"][0]["outputs"] == {"oil": 1}
    db = _db(tmp_path, deal=LEGACY)
    assert build_country(db.snapshot()["countries"]["A"]).deals[0].inputs == {"money": 20}
    reloaded = Database(path=db.path, remote_mirror=None)
    saved = reloaded.snapshot()["countries"]["A"]["deals"][0]
    assert saved == normalize_deal(LEGACY)
    assert CountryService(reloaded).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="old", quantity=2
    ).status == "success"
    assert reloaded.snapshot()["countries"]["A"]["resources"]["money"] == 260


@pytest.mark.parametrize("change", [
    {"inputs": {"money": 0}}, {"inputs": {"money": True}},
    {"inputs": {"money": "75"}},
    {"inputs": {"cap_exempt.divisions": 1}}, {"outputs": {}},
    {"outputs": {"oil": -1}}, {"max_per_move": -1},
    {"resource": "oil"},
])
def test_invalid_bundle_is_rejected_before_purchase(tmp_path, change):
    deal = {**BUNDLE, **change}
    with pytest.raises(ValueError):
        normalize_deal(deal)
    db = _db(tmp_path, deal=deal)
    before = db.snapshot()
    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="fixed", quantity=1)
    assert result.status == "unavailable"
    assert db.snapshot() == before


def test_bundle_scales_and_keeps_trade_ledger_separate(tmp_path):
    db = _db(tmp_path)
    before_ledger = db.snapshot()["completed_trades"]
    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="fixed", quantity=2)
    assert result.status == "success"
    assert result.inputs == {"money": 150, "steel": 4, "factories": 2}
    assert result.outputs == {"influence": 2, "oil": 6}
    state = db.snapshot()
    record = state["countries"]["A"]
    assert {key: record["resources"][key] for key in ("money", "steel", "factories", "oil")} == {
        "money": 150, "steel": 4, "factories": 1, "oil": 6,
    }
    assert record["extra_resources"]["influence"] == 2
    assert state["deal_purchases"]["A"]["1"]["fixed"] == 2
    assert state["completed_trades"] == before_ledger
    assert record["cap_exempt"] == {"divisions": 10, "ships": 5}


def test_failure_paths_are_all_or_nothing_and_reloaded(tmp_path):
    db = _db(tmp_path)
    service = CountryService(db)
    original = db.snapshot()
    for quantity, expected in ((0, "invalid"), (-1, "invalid"), (True, "invalid"),
                               (4, "limit")):
        assert service.purchase_deal_for_player(
            actor_user_id=1, country="A", deal_id="fixed", quantity=quantity
        ).status == expected
        assert db.snapshot() == original
    db.commit(lambda state: state["countries"]["A"]["resources"].update(steel=1))
    insufficient = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="fixed", quantity=1
    ).status == "insufficient"
    assert db.snapshot() == insufficient
    db.commit(lambda state: state["countries"]["A"].update(disabled_resources=["influence"]))
    disabled = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="fixed", quantity=1
    ).status == "disabled"
    assert db.snapshot() == disabled
    reloaded = Database(path=db.path, remote_mirror=None).snapshot()
    disabled["countries"]["A"]["deals"][0] = normalize_deal(BUNDLE)
    assert reloaded == disabled


def test_cap_and_regular_only_military_inputs(tmp_path):
    db = _db(tmp_path, deal={"id": "units", "label": "Units",
        "inputs": {"divisions": 2}, "outputs": {"influence": 1}, "max_per_move": 0})
    service = CountryService(db)
    before = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="units", quantity=1
    ).status == "insufficient"
    assert db.snapshot() == before
    db.commit(lambda state: state["countries"]["A"]["resources"].update(divisions=3))
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="units", quantity=1
    ).status == "success"
    assert db.snapshot()["countries"]["A"]["cap_exempt"]["divisions"] == 10

    db.commit(lambda state: state["countries"]["A"].update(
        deals=[{"id": "capped", "label": "Capped", "inputs": {"money": 1},
                "outputs": {"oil": 2}, "max_per_move": 0}]))
    db.commit(lambda state: state["resource_caps"].update(oil={"max": 1}))
    capped = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="capped", quantity=1
    ).status == "capped"
    assert db.snapshot() == capped


def test_spent_steel_recalculates_regular_cap_without_consuming_exempt(tmp_path):
    db = _db(tmp_path, deal={"id": "steel", "label": "Steel",
        "inputs": {"steel": 2}, "outputs": {"influence": 1}, "max_per_move": 0})
    db.commit(lambda state: state["countries"]["A"]["resources"].update(divisions=6))
    db.commit(lambda state: state["resource_caps"].update(
        divisions={"per_resource": {"steel": 1}}))
    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="steel", quantity=2)
    assert result.status == "success"
    record = db.snapshot()["countries"]["A"]
    assert record["resources"]["steel"] == 4
    assert record["resources"]["divisions"] == 4
    assert record["cap_exempt"]["divisions"] == 10


def test_deal_input_disables_conditional_cap_modifier_before_enforcement(tmp_path):
    db = _db(tmp_path, deal={"id": "steel", "label": "Steel",
        "inputs": {"steel": 2}, "outputs": {"influence": 1}, "max_per_move": 1})
    db.commit(lambda state: state["countries"]["A"].update(
        modifiers={"division_cap_multiplier": 1.5}))
    db.commit(lambda state: state["countries"]["A"]["resources"].update(divisions=14))
    db.commit(lambda state: state["resource_caps"].update(
        divisions={"per_resource": {"steel": 1}}))
    db.create_campaign_modifier({
        "name": "Steel reserve", "enabled": True, "target_mode": "one",
        "target_countries": ["A"], "modifier_key": "division_cap_multiplier",
        "multiplier": 2, "conditions": ["steel >= 8"],
    })
    assert resolve_effective_modifiers(db.snapshot(), "A")["division_cap_multiplier"] == 3

    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="steel", quantity=1)

    assert result.status == "success"
    reloaded = Database(path=db.path, remote_mirror=None).snapshot()
    record = reloaded["countries"]["A"]
    assert record["resources"]["steel"] == 6
    assert record["resources"]["divisions"] == 9
    assert record["extra_resources"]["influence"] == 1
    assert record["cap_exempt"]["divisions"] == 10
    assert reloaded["deal_purchases"]["A"]["1"]["steel"] == 1
    assert resolve_effective_modifiers(reloaded, "A")["division_cap_multiplier"] == 1.5


def test_deal_output_enables_conditional_cap_modifier_before_enforcement(tmp_path):
    db = _db(tmp_path, deal={"id": "influence", "label": "Influence",
        "inputs": {"money": 1}, "outputs": {"influence": 1}, "max_per_move": 1})
    db.commit(lambda state: state["countries"]["A"]["resources"].update(divisions=12))
    db.commit(lambda state: state["resource_caps"].update(
        divisions={"per_resource": {"steel": 1}}))
    db.create_campaign_modifier({
        "name": "Influence bonus", "enabled": True, "target_mode": "one",
        "target_countries": ["A"], "modifier_key": "division_cap_multiplier",
        "multiplier": 2, "conditions": ["influence >= 1"],
    })
    assert resolve_effective_modifiers(db.snapshot(), "A")["division_cap_multiplier"] == 1

    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="influence", quantity=1)

    assert result.status == "success"
    state = db.snapshot()
    record = state["countries"]["A"]
    assert record["resources"]["money"] == 299
    assert record["resources"]["divisions"] == 12
    assert record["extra_resources"]["influence"] == 1
    assert record["cap_exempt"]["divisions"] == 10
    assert state["deal_purchases"]["A"]["1"]["influence"] == 1
    assert resolve_effective_modifiers(state, "A")["division_cap_multiplier"] == 2


def test_conditional_post_deal_cap_rejects_direct_output_without_charge(tmp_path):
    db = _db(tmp_path, deal={"id": "units", "label": "Units",
        "inputs": {"steel": 2}, "outputs": {"divisions": 1}, "max_per_move": 1})
    db.commit(lambda state: state["countries"]["A"]["resources"].update(divisions=6))
    db.commit(lambda state: state["resource_caps"].update(
        divisions={"per_resource": {"steel": 1}}))
    db.create_campaign_modifier({
        "name": "Steel reserve", "enabled": True, "target_mode": "one",
        "target_countries": ["A"], "modifier_key": "division_cap_multiplier",
        "multiplier": 2, "conditions": ["steel >= 8"],
    })
    before = db.snapshot()

    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="units", quantity=1)

    assert result.status == "capped"
    assert db.snapshot() == before
    reloaded = Database(path=db.path, remote_mirror=None).snapshot()
    assert reloaded["countries"]["A"]["resources"] == before["countries"]["A"]["resources"]
    assert reloaded["countries"]["A"]["cap_exempt"] == before["countries"]["A"]["cap_exempt"]
    assert reloaded.get("deal_purchases", {}) == before.get("deal_purchases", {})


def test_ownership_revision_and_save_failure(tmp_path):
    db = _db(tmp_path)
    service = CountryService(db)
    before = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=2, country="A", deal_id="fixed", quantity=1
    ).status == "unauthorized"
    assert db.snapshot() == before
    db.commit(lambda state: state["countries"]["A"]["deals"][0].update(revision=2))
    changed = db.snapshot()
    assert service.purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="fixed", quantity=1,
        expected_revision=1,
    ).status == "stale"
    assert db.snapshot() == changed
    db._store.save = Mock(side_effect=OSError("save failed"))
    with pytest.raises(OSError, match="save failed"):
        service.purchase_deal_for_player(
            actor_user_id=1, country="A", deal_id="fixed", quantity=1,
            expected_revision=2,
        )
    assert db.snapshot() == changed


def test_competing_purchases_cannot_overspend_or_exceed_move_limit(tmp_path):
    db = _db(tmp_path, deal={"id": "limited", "label": "Limited",
        "inputs": {"money": 200}, "outputs": {"influence": 1}, "max_per_move": 1})
    service = CountryService(db)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(service.purchase_deal_for_player,
                               actor_user_id=1, country="A", deal_id="limited", quantity=1)
                   for _ in range(2)]
        statuses = [future.result().status for future in futures]
    assert sorted(statuses) == ["limit", "success"]
    state = db.snapshot()
    assert state["countries"]["A"]["resources"]["money"] == 100
    assert state["countries"]["A"]["extra_resources"]["influence"] == 1
    assert state["deal_purchases"]["A"]["1"]["limited"] == 1

    db.commit(lambda state: state["countries"]["A"].update(
        deals=[{"id": "expensive", "label": "Expensive", "inputs": {"money": 60},
                "outputs": {"influence": 1}, "max_per_move": 0}]))
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(service.purchase_deal_for_player,
                               actor_user_id=1, country="A", deal_id="expensive", quantity=1)
                   for _ in range(2)]
        statuses = [future.result().status for future in futures]
    assert sorted(statuses) == ["insufficient", "success"]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 40
    assert db.snapshot()["deal_purchases"]["A"]["1"]["expensive"] == 1


def _prepare_editor(context, db, *, edit=False, actor_id=9):
    config = BotConfig(bot_token="123:test", admins=[actor_id], enable_i18n=True)
    context.application = SimpleNamespace(bot_data={"config": config, "db": db, "i18n": I18nManager(config)})
    context.bot = SimpleNamespace(edit_message_text=AsyncMock())
    context.user_data["admin_state"].update(
        translator=I18nManager(config).get_translator("en"),
        message_context={"chat_id": actor_id, "message_id": 10})
    deal_editor.begin(context, db, actor_id, expected=db.snapshot()["countries"][context.user_data["admin_state"]["country"]]["deals"][0] if edit else None)
    return config


async def _editor_action(context, db, action):
    editor = context.user_data["admin_state"]["deal_editor"]
    index = next(key for key, value in editor["actions"].items() if value == action)
    query = SimpleNamespace(from_user=SimpleNamespace(id=editor["binding"]["actor"]),
                            message=SimpleNamespace(chat_id=editor["binding"]["actor"], message_id=10),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    await admin_deals._admin_deals(query, ["guided", editor["token"], index], context,
                                    context.application.bot_data["config"], db)
    return query


def test_admin_bundle_editor_and_accounting(tmp_path, monkeypatch):
    db = _db(tmp_path)
    translate = lambda context, key, default="", **values: default.format(**values)
    context = SimpleNamespace(user_data={"admin_state": {
        "country": "A", "deal_action": "add_bundle", "deal_pending": {"id": "new", "label": "Elite"},
        "translator": translate,
    }})
    monkeypatch.setattr(admin_deals, "_display_input_prompt", AsyncMock())
    monkeypatch.setattr(admin_deals, "_render_deals_menu", AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=9), reply_text=AsyncMock())
    import asyncio
    _prepare_editor(context, db)
    asyncio.run(admin_deals._apply_deal_bundle(
        context, db, "money:75, steel:2 -> elite_support:1", message))
    asyncio.run(admin_deals._apply_deal_max(context, db, 2, message))
    asyncio.run(_editor_action(context, db, ("save",)))
    saved = db.snapshot()["countries"]["A"]["deals"][-1]
    assert saved["inputs"] == {"money": 75, "steel": 2}
    assert saved["outputs"] == {"elite_support": 1}
    assert saved["max_per_move"] == 2
    assert "75" in admin_deals._deal_menu_text("A", db.snapshot())[0]
    result = CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="new", quantity=2)
    assert result.status == "success"
    assert result.inputs == {"money": 150, "steel": 4}
    assert result.outputs == {"elite_support": 2}


def test_admin_edit_increments_revision_and_stales_player_purchase(tmp_path, monkeypatch):
    db = _db(tmp_path)
    translate = lambda context, key, default="", **values: default.format(**values)
    context = SimpleNamespace(user_data={"admin_state": {
        "country": "A", "deal_action": "edit", "deal_id": "fixed",
        "deal_pending": normalize_deal(BUNDLE), "deal_expected_revision": 1,
        "translator": translate,
    }})
    monkeypatch.setattr(admin_deals, "_display_input_prompt", AsyncMock())
    monkeypatch.setattr(admin_deals, "_render_deals_menu", AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=9), reply_text=AsyncMock())
    import asyncio
    _prepare_editor(context, db, edit=True)
    asyncio.run(admin_deals._apply_deal_bundle(
        context, db, "money:100 -> influence:2", message))
    asyncio.run(admin_deals._apply_deal_max(context, db, 3, message))
    asyncio.run(_editor_action(context, db, ("save",)))
    live = db.snapshot()["countries"]["A"]["deals"][0]
    assert live["revision"] == 2
    assert live["inputs"] == {"money": 100}
    before = db.snapshot()
    assert CountryService(db).purchase_deal_for_player(
        actor_user_id=1, country="A", deal_id="fixed", quantity=1,
        expected_revision=1,
    ).status == "stale"
    assert db.snapshot() == before
    context.user_data["admin_state"].update(
        deal_pending={**normalize_deal(BUNDLE), "inputs": {"money": 1}},
        deal_expected_revision=1,
    )
    asyncio.run(admin_deals._apply_deal_max(context, db, 3, message))
    assert db.snapshot() == before


@pytest.mark.anyio
async def test_fixed_deal_prompt_shows_bundle_and_rejects_edited_revision(tmp_path):
    db = _db(tmp_path)
    config = BotConfig(bot_token="123:test", enable_i18n=True)
    actor = SimpleNamespace(id=1, full_name="Player", username=None)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {},
    }), user_data={})
    query = SimpleNamespace(from_user=actor,
        message=SimpleNamespace(message_id=10, reply_text=AsyncMock()),
        edit_message_text=AsyncMock(), answer=AsyncMock())
    await country_ui.show_country_view(query, context, config, db, country_name="A")
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    callback = next(button.callback_data for row in markup.inline_keyboard for button in row
                    if ":deal:" in button.callback_data)
    await country_ui.handle_country_actions(
        query, callback.split(":")[1:], context, config, db,
        menu_handler=AsyncMock(),
    )
    prompt = query.message.reply_text.await_args.args[0]
    assert "75" in prompt and "steel" in prompt.lower() and "Influence" in prompt
    assert context.user_data["deal_purchase"]["revision"] == 1
    db.commit(lambda state: state["countries"]["A"]["deals"][0].update(revision=2))
    before = db.snapshot()
    message = SimpleNamespace(text="2", from_user=actor, reply_text=AsyncMock())
    update = SimpleNamespace(message=message, effective_user=actor)
    assert await country_ui.handle_deal_quantity_input(update, context)
    assert "changed" in message.reply_text.await_args.args[0].lower()
    assert db.snapshot() == before


@pytest.mark.anyio
async def test_non_admin_cannot_submit_forged_bundle_prompt(tmp_path, monkeypatch):
    db = _db(tmp_path)
    config = BotConfig(bot_token="123:test", admins=[])
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config),
    }), user_data={"admin_state": {"country": "A", "deal_action": "add_bundle",
                                 "deal_pending": {"id": "forged", "label": "Forged"}},
                  "awaiting_input": {"flow": "admin", "handler": "deal_bundle", "input_type": "string"}})
    actor = SimpleNamespace(id=99, full_name="Other", username=None)
    message = SimpleNamespace(text="money:1 -> influence:999", from_user=actor,
                              reply_text=AsyncMock())
    update = SimpleNamespace(effective_user=actor, message=message)
    monkeypatch.setattr(text_router.player_router, "handle_text", AsyncMock(return_value=False))
    before = db.snapshot()
    await text_router.handle_text_message(update, context)
    assert db.snapshot() == before
    assert "admin_state" not in context.user_data


def test_admin_help_is_localized_and_player_button_shows_bundle(tmp_path):
    db = _db(tmp_path)
    for language, heading in (("en", "Fixed Deals"), ("uk", "Фіксовані пропозиції")):
        config = BotConfig(bot_token="123:test", enable_i18n=True, default_language=language)
        translate = I18nManager(config).get_translator(language)
        assert heading in admin_help_text(translate, "deals")
        admin_markup = admin_deals._deals_menu_keyboard(translate, has_deals=True)
        assert any(button.callback_data == "admin:deals:help"
                   for row in admin_markup.inline_keyboard for button in row)
        markup = country_ui._build_country_view_keyboard(
            config, build_country(db.snapshot()["countries"]["A"]),
            translate, resource_emojis={}, flow_token="t",
        )
        labels = [button.text for row in markup.inline_keyboard for button in row]
        assert any("75" in label and "2" in label and "Influence" in label
                   for label in labels)


@pytest.mark.anyio
async def test_admin_bundle_callback_and_text_route_save_definition(tmp_path, monkeypatch):
    db = _db(tmp_path)
    db.add_admin(9)
    config = BotConfig(bot_token="123:test", admins=[9], enable_i18n=True)
    actor = SimpleNamespace(id=9, full_name="Admin", username=None)
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {},
    }), user_data={"admin_state": {"country": "A"}},
        bot=SimpleNamespace(edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=actor,
        message=SimpleNamespace(chat_id=9, message_id=10),
        edit_message_text=AsyncMock(), answer=AsyncMock())
    await admin_deals._admin_deals(query, ["add_bundle"], context, config, db)
    assert context.user_data["admin_state"]["deal_action"] == "add_bundle"
    assert context.user_data["awaiting_input"]["handler"] == "deal_label"
    monkeypatch.setattr(text_router.player_router, "handle_text", AsyncMock(return_value=False))

    async def send(value):
        message = SimpleNamespace(text=value, entities=None, caption_entities=None,
                                  from_user=actor, reply_text=AsyncMock())
        await text_router.handle_text_message(
            SimpleNamespace(effective_user=actor, message=message), context)

    await send("Church approval")
    await _editor_action(context, db, ("field", "advanced"))
    assert context.user_data["awaiting_input"]["handler"] == "deal_guided"
    await send("money:40, steel:1 -> church_approval:2")
    await _editor_action(context, db, ("field", "max_per_move"))
    await send("2")
    await _editor_action(context, db, ("preview",))
    before = db.snapshot()
    assert len(before["countries"]["A"]["deals"]) == 1
    await _editor_action(context, db, ("save",))
    saved = db.snapshot()["countries"]["A"]["deals"][-1]
    assert saved["inputs"] == {"money": 40, "steel": 1}
    assert saved["outputs"] == {"church_approval": 2}
    assert saved["max_per_move"] == 2
    assert context.bot.edit_message_text.await_count >= 1
