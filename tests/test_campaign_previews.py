"""G15a: real evaluator parity, read-only estimates and routed draft navigation."""
from copy import deepcopy
from html import unescape
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.domain.campaign_effects import ScheduledCampaignEffect, apply_scheduled_effects
from bot.domain.campaign_modifiers import CampaignModifier, resolve_effective_modifiers
from bot.domain.campaign_preview import assess_campaign_modifier, assess_scheduled_effect, schedule_samples
from bot.domain.effects import EffectError, project_direct_effects
from bot.domain.structured_conditions import EvaluationContext
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.campaign_preview import assessment_text

pytestmark = pytest.mark.core
ADMIN = 10


def country(money=10):
    return {"name": "A", "resources": {"money": money, "happiness": 40, "oil": 987654321},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": []}


def effect(**overrides):
    return dict({"id": "sample", "name": "Example & <draft>", "enabled": True, "scope": "country",
                 "target_mode": "all", "target_countries": [], "start_move": 2,
                 "end_move": 8, "every_moves": 3, "conditions": [],
                 "resource_changes": {"money": 5}, "global_changes": {}}, **overrides)


def modifier(**overrides):
    return dict({"id": "factor", "name": "Factor", "enabled": True, "target_mode": "all",
                 "target_countries": [], "conditions": ["money >= 5"],
                 "modifier_key": "factory_production", "multiplier": 1.5}, **overrides)


def world(move=2):
    return {"countries": {"A": country(), "B": country(1)},
            "global_variables": {"move_number": move, "tension": 20},
            "event_facts": {}, "sequence": {}, "wt_threshold_receipts": {}, "spirits": {}}


@pytest.mark.parametrize("move", [1, 2, 3, 5, 7, 8, 9, 11])
@pytest.mark.parametrize("end", [None, 2, 7, 8])
@pytest.mark.parametrize("enabled", [True, False])
def test_schedule_samples_and_current_eligibility_match_execution(move, end, enabled):
    raw = effect(end_move=end, enabled=enabled, conditions=["money >= 5"])
    model = ScheduledCampaignEffect.from_mapping(raw)
    samples, more = schedule_samples(model)
    configured = ScheduledCampaignEffect.from_mapping(dict(raw, enabled=True))
    assert all(configured.is_due(value) for value in samples)
    assert samples[0] == 2
    assert (8 in samples) == (end is None or end == 8)
    assert more == (end is None)
    state = world(move)
    original = deepcopy(state)
    assessment = assess_scheduled_effect(state, model)
    assert [item.country for item in assessment if item.matches] == ["A"]
    result = apply_scheduled_effects(deepcopy(state), move, [raw])
    assert [item.country for item in assessment if item.status == "eligible"] == [
        item["country"] for item in result.applied]
    assert state == original


def test_samples_bound_huge_and_no_end_schedules():
    for end in (None, 10**50):
        assert schedule_samples(ScheduledCampaignEffect.from_mapping(effect(end_move=end))) == (
            [2, 5, 8, 11, 14, 17], True)


@pytest.mark.parametrize("targets", [["a", "Missing", "B"], ["A", "a"]])
@pytest.mark.parametrize("typed", [False, True])
def test_target_resolution_missing_countries_and_typed_execution_failure(targets, typed):
    raw = effect(target_mode="selected", target_countries=targets, resource_changes={"money": -5})
    if typed:
        raw.update(resource_changes={}, effects=[{"type": "add_resource", "target": "acting",
                                                "resource": "money", "value": -5}])
    state = world()
    assessment = assess_scheduled_effect(state, ScheduledCampaignEffect.from_mapping(raw))
    if typed and "Missing" in targets:
        assert not any(item.status == "eligible" for item in assessment)
        with pytest.raises(EffectError):
            apply_scheduled_effects(deepcopy(state), 2, [raw])
    else:
        changed = deepcopy(state)
        executed = apply_scheduled_effects(changed, 2, [raw])
        assert [item.country for item in assessment if item.status == "eligible"] == [
            item["country"] for item in executed.applied]
        for item in assessment:
            if item.outcomes:
                assert item.outcomes[-1]["after"] == changed["countries"][item.country]["resources"]["money"]
    assert len([item for item in assessment if item.country == "A"]) == 1


@pytest.mark.parametrize("enabled", [True, False])
@pytest.mark.parametrize("mode,targets", [("all", []), ("one", ["a"]), ("selected", ["a", "B", "Missing"])])
def test_modifier_matching_matches_authoritative_composition(enabled, mode, targets):
    raw = modifier(enabled=enabled, target_mode=mode, target_countries=targets)
    state = world()
    before = deepcopy(state)
    assessed = assess_campaign_modifier(state, CampaignModifier.from_mapping(raw))
    eligible = {item.country for item in assessed if item.status == "eligible"}
    for name in state["countries"]:
        expected = resolve_effective_modifiers(state, name, definitions=[raw])["factory_production"]
        assert (name in eligible) == (expected == 1.5)
    assert state == before


def test_direct_typed_results_order_pools_clamps_spirits_flags_and_invalid_resources(monkeypatch):
    state = world()
    state["countries"]["A"]["resources"].update(divisions=4)
    state["countries"]["A"]["cap_exempt"] = {"divisions": 2}
    state["spirits"] = {"spirit": {"id": "spirit", "country": "A", "name": "Spirit",
        "description": "", "active": False, "revision": 1, "modifiers": {}}}
    operations = [
        {"type": "set_resource", "target": "acting", "resource": "money", "value": 2},
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 3},
        {"type": "add_resource", "target": "acting", "resource": "happiness", "value": -100,
         "clamp_at_zero": True},
        {"type": "add_cap_exempt", "target": "acting", "resource": "divisions", "value": 1},
        {"type": "set_country_flag", "target": "acting", "flag": "can_trade", "value": False},
        {"type": "activate_spirit", "spirit_id": "spirit"},
    ]
    original = deepcopy(state)
    monkeypatch.setattr("bot.domain.effects.append_fact", Mock(side_effect=AssertionError("facts")))
    monkeypatch.setattr("bot.domain.effects.apply_wt_transition", Mock(side_effect=AssertionError("WT")))
    outcomes = project_direct_effects(state, {"effects": operations}, EvaluationContext("A", 2)).outcomes
    assert [entry["after"] for entry in outcomes] == [2, 5, 0, 3, False, True]
    assert state == original
    state["countries"]["A"]["disabled_resources"] = ["money"]
    assessment = assess_scheduled_effect(state, ScheduledCampaignEffect.from_mapping(
        effect(resource_changes={}, effects=operations)))
    assert assessment[0].status == "invalid"


@pytest.mark.parametrize("conditions,enabled,status", [([], True, "eligible"), (["global.tension > 40"], True, "conditions"),
                                                     ([], False, "disabled")])
def test_global_direct_estimates_never_fire_thresholds_or_create_facts(monkeypatch, conditions, enabled, status):
    state = world()
    original = deepcopy(state)
    raw = effect(scope="global", target_mode=None, target_countries=[], resource_changes={},
                 global_changes={"tension": 10}, enabled=enabled, conditions=conditions)
    monkeypatch.setattr("bot.domain.effects.apply_wt_transition", Mock(side_effect=AssertionError("WT")))
    monkeypatch.setattr("bot.domain.effects.append_fact", Mock(side_effect=AssertionError("facts")))
    assessed = assess_scheduled_effect(state, ScheduledCampaignEffect.from_mapping(raw))
    assert assessed[0].status == status
    if status == "eligible":
        assert assessed[0].outcomes == ({"type": "add_global", "name": "tension", "before": 20, "after": 30},)
    assert state == original


def setup(tmp_path, language, mode):
    config = BotConfig(bot_token="offline", enable_i18n=True, default_language=language)
    normal = Database(path=tmp_path / "normal.json", remote_mirror=None)
    normal.add_admin(ADMIN)
    normal.add_sysadmin(20)
    runtime = RuntimeConfig(config, normal, I18nManager(config))
    runtime.initialise()
    application = SimpleNamespace(user_data={}, bot_data={"config": config, "db": normal,
        "i18n": runtime.i18n, "runtime_config": runtime})
    manager = RuntimeDatabaseManager(normal, config, runtime)
    application.bot_data["database_manager"] = manager
    context = SimpleNamespace(application=application, user_data={}, bot=SimpleNamespace(
        edit_message_text=AsyncMock(), send_message=AsyncMock()))
    application.user_data[ADMIN] = context.user_data
    if mode != "normal":
        manager.switch(application, actor_user_id=20, mode=mode)
    context.user_data["_database_generation"] = manager.generation
    db = manager.active
    data = db.snapshot()
    data.update(world())
    data["admins"] = [ADMIN]
    db.replace_data(data)
    db.set_enable_i18n(True)
    db.set_default_language(language)
    runtime.refresh_i18n()
    query = SimpleNamespace(from_user=SimpleNamespace(id=ADMIN),
        message=SimpleNamespace(chat_id=1, message_id=2), edit_message_text=AsyncMock(), answer=AsyncMock())
    return config, db, context, query, manager


def callbacks(query):
    return [button.callback_data for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
@pytest.mark.parametrize("kind", ["effects", "modifiers"])
async def test_routed_preview_is_readonly_localized_and_permission_checked(tmp_path, language, mode, kind, monkeypatch):
    config, db, context, query, manager = setup(tmp_path, language, mode)
    raw = effect(conditions=["B.oil > 10"]) if kind == "effects" else modifier(conditions=["B.oil > 10"])
    context.user_data["admin_state"] = {"flow": f"campaign_{kind}", "draft": deepcopy(raw)}
    before, disk = db.snapshot(), db.path.read_bytes()
    normal_disk = manager.normal.path.read_bytes()
    monkeypatch.setattr(db._store, "save", Mock(side_effect=AssertionError("write")))
    await handle_admin_actions(query, f"campaign_{kind}:preview", context, config, db)
    text = unescape(query.edit_message_text.await_args.args[0])
    assert "987654321" not in text
    assert ("Current-state assessment" if language == "en" else "Оцінка поточного стану") in text
    assert context.user_data["admin_state"]["draft"] == raw
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert manager.normal.path.read_bytes() == normal_disk
    context.bot.send_message.assert_not_awaited()
    query.from_user.id = 999
    await handle_admin_actions(query, f"campaign_{kind}:preview", context, config, db)
    assert "reply_markup" not in query.edit_message_text.await_args.kwargs
    assert db.snapshot() == before


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("kind,fields", [
    ("effects", ["name", "scope", "target_mode", "targets", "schedule_start", "schedule_end",
                 "schedule_every", "conditions", "changes", "preview"]),
    ("modifiers", ["name", "target_mode", "targets", "modifier", "multiplier", "conditions", "preview"]),
])
async def test_help_back_and_cancel_preserve_each_named_field_and_unsaved_draft(tmp_path, language, kind, fields):
    config, db, context, query, _ = setup(tmp_path, language, "normal")
    raw = effect(target_mode="selected", target_countries=["A"]) if kind == "effects" else modifier(
        target_mode="selected", target_countries=["A"])
    prefix = f"campaign_{kind}"
    context.user_data["admin_state"] = {"flow": prefix, "draft": deepcopy(raw)}
    for field in fields:
        await handle_admin_actions(query, f"{prefix}:{field}", context, config, db)
        assert f"admin:{prefix}:help:{field}" in callbacks(query)
        expected_input = deepcopy(context.user_data.get("awaiting_input"))
        await handle_admin_actions(query, f"{prefix}:help:{field}", context, config, db)
        assert context.user_data.get("awaiting_input") == expected_input
        tokens = context.user_data["admin_state"]["keyboard_tokens"]["help_topics"]["values"]
        routes = [value for value in callbacks(query) if tokens.get(value.rsplit(":", 1)[-1]) == "back"]
        assert routes
        assert context.user_data["admin_state"]["help_session"]["back"] == (f"admin:{prefix}:preview:page:0" if field == "preview" else f"admin:{prefix}:{field}")
        for index in range(len(routes)):
            if index:
                await handle_admin_actions(query, f"{prefix}:help:{field}", context, config, db)
            tokens = context.user_data["admin_state"]["keyboard_tokens"]["help_topics"]["values"]
            value = [value for value in callbacks(query) if tokens.get(value.rsplit(":", 1)[-1]) == "back"][index]
            await handle_admin_actions(query, value.removeprefix("admin:"), context, config, db)
            assert context.user_data.get("awaiting_input") == expected_input
            assert context.user_data["admin_state"]["draft"] == raw
    assert db.list_scheduled_effects() == [] and db.list_campaign_modifiers() == []


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("kind", ["effects", "modifiers"])
async def test_long_previews_have_bounded_balanced_pages_and_help_returns_to_page(tmp_path, language, kind):
    config, db, context, query, _ = setup(tmp_path, language, "normal")
    data = db.snapshot()
    data["countries"] = {f"Country {index} 🏳️ & <long>": country() for index in range(80)}
    db.replace_data(data)
    raw = effect() if kind == "effects" else modifier()
    prefix = f"campaign_{kind}"
    context.user_data["admin_state"] = {"flow": prefix, "draft": deepcopy(raw)}
    seen, texts = set(), []
    action = f"{prefix}:preview"
    while action not in seen:
        seen.add(action)
        await handle_admin_actions(query, action, context, config, db)
        text = query.edit_message_text.await_args.args[0]
        assert len(text.encode("utf-16-le")) // 2 <= 4096
        for tag in ("b", "code"):
            assert text.count(f"<{tag}>") == text.count(f"</{tag}>")
        texts.append(text)
        routes = callbacks(query)
        assert all(len(value.encode()) <= 64 for value in routes)
        page = context.user_data["admin_state"]["preview_page"]
        next_action = f"admin:{prefix}:preview:page:{page + 1}"
        if next_action not in routes:
            break
        action = next_action.removeprefix("admin:")
    assert len(texts) > 2 and "Country 79" in unescape("".join(texts))
    await handle_admin_actions(query, f"{prefix}:help:preview", context, config, db)
    state = context.user_data["admin_state"]
    assert state["help_session"]["back"] == f"admin:{prefix}:preview:page:{page}"
    tokens = state["keyboard_tokens"]["help_topics"]["values"]
    returns = [value for value in callbacks(query) if tokens.get(value.rsplit(":", 1)[-1]) == "back"]
    assert len(returns) == 2
    await handle_admin_actions(query, returns[0].removeprefix("admin:"), context, config, db)
    assert context.user_data["admin_state"]["preview_page"] == page
    await handle_admin_actions(query, f"{prefix}:list", context, config, db)
    assert "draft" not in context.user_data["admin_state"]
    assert db.list_scheduled_effects() == [] and db.list_campaign_modifiers() == []


@pytest.mark.parametrize("language", ["en", "uk"])
def test_foreign_direct_results_never_print_predicate_balances(language):
    config = BotConfig(bot_token="offline", default_language=language, enable_i18n=True)
    translate = I18nManager(config).get_translator(language)
    raw = effect(target_mode="one", target_countries=["A"], conditions=["B.oil > 10"],
                 resource_changes={}, effects=[{"type": "add_resource", "target": {"fixed": "B"},
                    "resource": "oil", "value": -1000000000, "clamp_at_zero": True}])
    text = assessment_text(world(), raw, translate, scheduled=True)
    assert "987654321" not in text
    assert "1000000000" in text
    assert "foreign balances are hidden" in text if language == "en" else "баланси приховано" in text


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("kind", ["effects", "modifiers"])
async def test_state_and_language_refresh_and_mode_switch_invalidate_old_drafts(tmp_path, kind):
    config, db, context, query, manager = setup(tmp_path, "en", "normal")
    raw = effect() if kind == "effects" else modifier()
    prefix = f"campaign_{kind}"
    context.user_data["admin_state"] = {"flow": prefix, "draft": raw}
    await handle_admin_actions(query, f"{prefix}:preview", context, config, db)
    if kind == "effects":
        assert "eligible at this move" in query.edit_message_text.await_args.args[0]
    data = db.snapshot()
    data["global_variables"]["move_number"] = 3
    db.replace_data(data)
    db.register_player(ADMIN)
    db.set_player_language(ADMIN, "uk")
    await handle_admin_actions(query, f"{prefix}:preview:page:0", context, config, db)
    text = query.edit_message_text.await_args.args[0]
    assert "Оцінка поточного стану — хід 3" in text
    if kind == "effects":
        assert "неактивно на цьому ході" in text
    manager.switch(context.application, actor_user_id=20, mode="testing")
    active = manager.active
    before, normal_before = active.snapshot(), manager.normal.path.read_bytes()
    assert "admin_state" not in context.user_data
    await handle_admin_actions(query, f"{prefix}:help:preview", context, config, active)
    assert "draft" not in context.user_data.get("admin_state", {})
    assert active.snapshot() == before and manager.normal.path.read_bytes() == normal_before


@pytest.mark.parametrize("language", ["en", "uk"])
def test_foreign_spirit_results_hide_prior_activation(language):
    state = world()
    state["spirits"] = {"foreign": {"id": "foreign", "country": "B", "name": "Other Spirit",
        "description": "", "active": False, "revision": 1, "modifiers": {}}}
    raw = effect(target_mode="one", target_countries=["A"], resource_changes={},
                 effects=[{"type": "activate_spirit", "spirit_id": "foreign"}])
    translate = I18nManager(BotConfig(bot_token="offline", enable_i18n=True)).get_translator(language)
    text = assessment_text(state, raw, translate, scheduled=True)
    assert "→ No → Yes" not in text and "→ Ні → Так" not in text
    assert "Other Spirit" in text
    assert ("foreign balances are hidden" if language == "en" else "баланси приховано") in text


def test_overlapping_typed_targets_accumulate_but_conditions_use_pre_effect_snapshot():
    state = world()
    state["countries"]["A"]["resources"]["money"] = 5
    state["countries"]["B"]["resources"]["money"] = 5
    original = deepcopy(state)
    raw = effect(conditions=["A.money == B.money"], resource_changes={}, effects=[
        {"type": "add_resource", "target": {"fixed": "B"}, "resource": "money", "value": 1},
        {"type": "add_resource", "target": "acting", "resource": "money", "value": 2},
    ])
    assessed = assess_scheduled_effect(state, ScheduledCampaignEffect.from_mapping(raw))
    executed = deepcopy(state)
    result = apply_scheduled_effects(executed, 2, [raw])
    assert [item.country for item in assessed if item.status == "eligible"] == [
        item["country"] for item in result.applied] == ["A", "B"]
    assert assessed[1].outcomes[-1]["before"] == 7
    for item in assessed:
        assert item.outcomes[-1]["after"] == executed["countries"][item.country]["resources"]["money"]
    assert state == original


def test_later_bundle_failure_does_not_promise_earlier_targets_results():
    state = world()
    raw = effect(resource_changes={}, effects=[
        {"type": "add_resource", "target": {"fixed": "A"}, "resource": "money", "value": -6},
    ])
    assessed = assess_scheduled_effect(state, ScheduledCampaignEffect.from_mapping(raw))
    assert all(item.status == "invalid" and not item.outcomes for item in assessed)
    with pytest.raises(EffectError):
        apply_scheduled_effects(deepcopy(state), 2, [raw])


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("scheduled", [True, False])
def test_missing_predicate_country_uses_generic_invalid_preview(language, scheduled):
    condition = {"compare": {"left": {"resource": {"country": {"fixed": "Missing"}, "name": "oil"}},
                             "op": ">", "right": {"number": 10}}}
    raw = effect(conditions=[condition]) if scheduled else modifier(conditions=[condition])
    translate = I18nManager(BotConfig(bot_token="offline", enable_i18n=True)).get_translator(language)
    state = world()
    before = deepcopy(state)
    text = assessment_text(state, raw, translate, scheduled=scheduled)
    assert ("Invalid target" if language == "en" else "Некоректна ціль") in text
    assert "unknown country" not in text and "987654321" not in text
    assert state == before
