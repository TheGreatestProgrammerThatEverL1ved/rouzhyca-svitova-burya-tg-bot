"""G16c: displayed examples and real Help navigation, using isolated databases."""
from copy import deepcopy
from html import unescape
import json
import re

import pytest

from bot.domain.campaign_effects import ScheduledCampaignEffect
from bot.domain.campaign_modifiers import _multiplier
from bot.domain.target_slots import normalize_target_slots, validate_slot_effects
from bot.domain.triggers import normalize_source
from bot.telegram.admin_campaign_effects import _parse_changes
from bot.telegram.admin_decisions import _parse_resource_changes
from bot.telegram.admin_deals import _parse_bundle_text
from bot.telegram.admin_help import TOPICS, help_topics, topic_text, validation_text
from bot.telegram.admin_primitives import parse_assignments, parse_branch_effects, parse_conditions
from bot.telegram.admin_countries import (_split_adjustment_input, _evaluate_resource_expression,
    _normalize_expression_result, _parse_condition_expression, _evaluate_condition_expression)
from test_condition_editor import setup as editor_setup, route, text, open_decision, new_predicate, click
from test_campaign_previews import setup as runtime_setup, effect
from test_resource_adjustment_preview import setup as resource_setup, open_input, submit

pytestmark = pytest.mark.core

# Exhaustive inventory by displayed topic and code-span order. A new example
# requires an explicit target grammar instead of a permissive "looks like JSON" test.
GRAMMARS = {
    "decision_changes": ["decision_changes"],
    "conditions": ["conditions"] * 6,
    "global_conditions": ["global_conditions"] * 2,
    "trees": ["conditions"], "tree_or": ["conditions"], "tree_history": ["conditions"],
    "exact": ["assignments"] * 3, "typed": ["assignments"], "global_typed": ["global_typed"],
    "branch_effects": ["branch_effects"] * 2, "bindings": ["bound_effects", "integer"],
    "options": ["bilingual"], "bilingual": ["bilingual"],
    "schedule_start": ["positive"], "schedule_end": ["end", "end"], "schedule_every": ["positive"],
    "campaign_changes": ["campaign_changes", "assignments"], "global_changes": ["global_changes"],
    "multiplier": ["multiplier"] * 3, "ratios": ["ratio"],
    "resource_adjust_single": ["integer"] * 2,
    "resource_adjust_exempt": ["exempt_amount"] * 3,
    "bulk": ["bulk"] * 2, "bulk_conditions": ["bulk"],
    "deals": ["deal"], "deal_pools": ["deal"], "trade_effect": ["assignments"],
    "source": ["source"], "source_tick": ["source"] * 2, "source_war": ["source"] * 2,
    "source_gain": ["source"], "source_counters": ["source"] * 2,
    "trigger_example": ["decision_changes", "conditions", "branch_effects"],
    "trade_history": ["conditions"], "delay": ["positive"], "spirit_references": ["conditions", "assignments"],
}


def setup(tmp_path, language="en", mode="normal"):
    db, context, saved = editor_setup(tmp_path, language, mode)
    db.register_player(100)
    db.set_player_language(100, language)
    return db, context, saved


def spans(value):
    return [unescape(x) for x in re.findall(r"<code>(.*?)</code>", value, re.S)]


def help_token(context, value):
    return next(k for k, v in context.user_data["admin_state"]["keyboard_tokens"]["help_topics"]["values"].items() if v == value)


async def help_click(context, value):
    return await route(context, "help_topic:" + help_token(context, value))


def rendered(query):
    return query.edit_message_text.await_args.args[0]


def callbacks(query):
    return [b.callback_data for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for b in row]


@pytest.mark.parametrize("language", ["en", "uk"])
def test_every_displayed_example_has_and_passes_its_actual_target_grammar(tmp_path, language):
    _, context, _ = setup(tmp_path, language)
    translate = context.application.bot_data["i18n"].get_translator(language)
    other = context.application.bot_data["i18n"].get_translator("uk" if language == "en" else "en")
    topics = set().union(*TOPICS.values(), help_topics("campaign_effects", global_only=True),
                         {"name", "scope", "target_mode", "targets", "modifier"})
    seen = set()
    for topic in topics:
        body = topic_text(translate, topic)
        examples = spans(body)
        assert body != topic_text(other, topic)
        assert examples == spans(topic_text(other, topic))
        assert len(body.encode("utf-16-le")) // 2 <= 1400
        assert len(examples) == len(GRAMMARS.get(topic, [])), topic
        for example, grammar in zip(examples, GRAMMARS.get(topic, []), strict=True):
            seen.add(topic)
            if grammar in {"conditions", "global_conditions"}:
                parse_conditions(example, global_only=grammar == "global_conditions")
            elif grammar == "assignments":
                assert parse_assignments(example)
            elif grammar == "global_typed":
                ops = parse_assignments(example)
                ScheduledCampaignEffect.from_mapping(dict(effect(scope="global", target_mode=None,
                    target_countries=[], resource_changes={}, global_changes={}), effects=ops))
            elif grammar in {"branch_effects", "bound_effects"}:
                effects = parse_branch_effects(example, allow_country_bindings=grammar == "bound_effects")
                if grammar == "bound_effects":
                    slots = normalize_target_slots([{"kind": "country", "bindings": ["target1"], "min": 1, "max": 1, "allow_self": True}])
                    validate_slot_effects(slots, [effects])
            elif grammar == "decision_changes":
                assert _parse_resource_changes(example)
            elif grammar in {"campaign_changes", "global_changes"}:
                assert _parse_changes(example)
            elif grammar == "multiplier":
                assert _multiplier(example) > 0
            elif grammar == "source":
                assert normalize_source(json.loads(example))
            elif grammar == "deal":
                inputs, outputs, exempt = _parse_bundle_text(example)
                assert inputs and (outputs or exempt)
            elif grammar == "bilingual":
                # Routed tests below submit every displayed bilingual example
                # through both real field continuations.
                assert example
            elif grammar == "bulk":
                expression, condition = _split_adjustment_input(example)
                variables = {"factories": 2, "steel": 6, "tension": 0}
                assert _normalize_expression_result(_evaluate_resource_expression(expression, variables, set(variables))) > 0
                if condition:
                    assert _evaluate_condition_expression(_parse_condition_expression(condition, set(variables)), variables)
            elif grammar in {"integer", "positive", "end"}:
                if grammar == "end" and example == "none":
                    continue
                value = int(example)
                assert grammar == "integer" or value >= (2 if grammar == "end" else 1)
            elif grammar in {"exempt_amount", "ratio"}:
                # These have routed parser tests below (no substitute parser).
                assert example
            else:
                pytest.fail(f"Unknown example grammar {grammar}")
    assert seen == GRAMMARS.keys()


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_field_help_navigates_and_returns_to_exact_input_without_writes(tmp_path, language, mode):
    db, context, _ = setup(tmp_path, language, mode)
    await route(context, "control_decisions:edit:1")
    await route(context, "control_decisions:changes:exact")
    state = context.user_data["admin_state"]
    original, pending, awaiting = db.snapshot(), deepcopy(state["pending_decision"]), deepcopy(context.user_data["awaiting_input"])
    disk = db.path.read_bytes()
    token = next(iter(state["keyboard_tokens"]["field_help"]["values"]))
    result = await route(context, "field_help:" + token)
    assert state["help_session"]["topics"][0] == "exact"
    assert state["translator"]("admin_help_topics", "title_exact") in rendered(result)
    current_page = 0
    while True:
        assert len(rendered(result).encode("utf-16-le")) // 2 <= 1400
        assert all(len(c.encode()) <= 64 for c in callbacks(result))
        tokens = state["keyboard_tokens"]["help_topics"]["values"]
        pages = [v for v in tokens.values() if type(v) is int]
        if current_page + 1 not in pages:
            break
        current_page += 1
        result = await help_click(context, current_page)
    result = await help_click(context, "back")
    assert state["pending_decision"] == pending
    assert context.user_data["awaiting_input"] == awaiting
    assert db.snapshot() == original and db.path.read_bytes() == disk
    await text(context, "set money=0")
    assert state["pending_decision"]["effects"][0]["value"] == 0
    assert db.snapshot() == original and db.path.read_bytes() == disk


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("guided", ["conditions", "effects"])
async def test_topic_back_preserves_unfinished_guided_form_and_active_subfield(tmp_path, guided):
    _, context, _ = setup(tmp_path)
    if guided == "conditions":
        s = await open_decision(context, [])
        await new_predicate(context, "compare")
        await click(context, ("field", ("right",)))
        await click(context, ("operand", ("right",), "number"))
        await click(context, ("help",))
    else:
        from test_effect_editor import open_decision as open_effect, click as effect_click
        s = await open_effect(context)
        await effect_click(context, ("kinds",))
        await effect_click(context, ("new", "add_resource"))
        await effect_click(context, ("field", "value"))
        await effect_click(context, ("help",))
    form, input_, awaiting = deepcopy(s["form"]), deepcopy(s["input"]), deepcopy(context.user_data["awaiting_input"])
    await help_click(context, 1)
    await help_click(context, "back")
    assert s["form"] == form and s["input"] == input_
    assert context.user_data["awaiting_input"] == awaiting
    await text(context, "7")
    assert s["form"] != form


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("change", ["draft", "database", "permission", "exit", "input", "saved", "identity", "target"])
async def test_stale_topic_callbacks_cannot_resume_another_context(tmp_path, change):
    db, context, saved = setup(tmp_path)
    await route(context, "control_decisions:edit:1")
    await route(context, "control_decisions:help:edit_menu")
    state = context.user_data["admin_state"]
    token = help_token(context, "back")
    if change == "draft":
        state["pending_decision"]["description"] = "new draft"
    elif change == "target":
        state["decision_change_target"] = "another resource"
    elif change == "identity":
        state["pending_decision"] = deepcopy(state["pending_decision"])
    elif change == "database":
        from bot.database import Database
        context.application.bot_data["db"] = Database(path=tmp_path / "other.json", remote_mirror=None)
    elif change == "permission":
        context.application.bot_data["config"].admins = []
    elif change == "exit":
        await route(context, "panel")
    elif change == "input":
        context.user_data["awaiting_input"] = {"handler": "unrelated"}
    else:
        db.upsert_control_decision("A", dict(saved, name="Changed"), expected_revision=saved["revision"])
    before = db.snapshot()
    result = await route(context, "help_topic:" + token)
    assert result.answer.await_count or "not an administrator" in rendered(result)
    assert db.snapshot() == before


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("field,value", [("conditions", 'tree: {"secret-private":{"country":"FOREIGN_SECRET","value":987654321}}'),
    ("effects", 'effects: [{"type":"SECRET_INTERNAL","value":987654321}]'),
    ("source", '{"kind":"FOREIGN_SECRET"}'), ("delay", "987654321-private"),
    ("title", "FOREIGN_SECRET"), ("option_conditions", 'tree: {"SECRET_INTERNAL":1}')])
async def test_invalid_trigger_fields_keep_drafts_and_hide_diagnostics(tmp_path, language, field, value):
    db, context, _ = setup(tmp_path, language)
    await route(context, "triggers:new")
    if field == "option_conditions":
        await route(context, "triggers:action:resolution")
        await route(context, "triggers:stage:add:choice")
        await route(context, "triggers:option:0:yes")
    await route(context, f"triggers:input:{field}")
    state = context.user_data["admin_state"]
    before, draft, awaiting = db.snapshot(), deepcopy(state["trigger_draft"]), deepcopy(context.user_data["awaiting_input"])
    reply = await text(context, value)
    message = reply.reply_text.await_args.args[0]
    assert message == validation_text(state["translator"], field)
    assert not any(secret in message for secret in ("987654321", "FOREIGN_SECRET", "SECRET_INTERNAL", "Traceback", "line 1"))
    assert state["trigger_draft"] == draft and context.user_data["awaiting_input"] == awaiting
    assert db.snapshot() == before


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("example", ["5", "=10", "=0"])
async def test_exempt_examples_through_actual_amount_handler(tmp_path, example):
    env = resource_setup(tmp_path)
    await open_input(env, "divisions", "single", pool="cap_exempt")
    assert example in spans(topic_text(env[2].user_data["admin_state"]["translator"], "resource_adjust_exempt"))
    await submit(env, example)
    assert "awaiting_input" not in env[2].user_data
    balance = env[1].snapshot()["countries"]["A & B"]["cap_exempt"]["divisions"]
    assert balance == {"5": 10, "=10": 10, "=0": 0}[example]


@pytest.mark.anyio("asyncio")
async def test_ratio_example_uses_complete_actual_add_ratio_grammar(tmp_path):
    from bot.telegram.admin_economy import _apply_resource_cap_ratio_add
    db, context, _ = setup(tmp_path)
    state = context.user_data["admin_state"]
    state.update(resource="divisions", translator=context.application.bot_data["i18n"].get_translator("en"))
    example, = spans(topic_text(state["translator"], "ratios"))
    await _apply_resource_cap_ratio_add(context, context.application.bot_data["config"], db, example)
    assert db.get_resource_caps()["divisions"]["per_resource"]["steel"] == 1.5


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("start,end", [(a,b) for a in ("normal","testing","showcase")
                                       for b in ("normal","testing","showcase") if a != b])
async def test_runtime_switch_invalidates_help_returns_and_keeps_normal_untouched(tmp_path, start, end):
    from types import SimpleNamespace
    import importlib
    main = importlib.import_module("bot.main")
    config, db, context, query, manager = runtime_setup(tmp_path, "en", start)
    state = context.user_data.setdefault("admin_state", {})
    state.update(flow="campaign_effects", draft=effect())
    from bot.telegram.admin_router import handle_admin_actions
    await handle_admin_actions(query, "campaign_effects:conditions", context, config, db)
    await handle_admin_actions(query, "campaign_effects:help:conditions", context, config, db)
    token = help_token(context, "back")
    normal = manager.normal
    normal_bytes, normal_state = normal.path.read_bytes(), normal.snapshot()
    manager.switch(context.application, actor_user_id=20, mode=end)
    manager.switch(context.application, actor_user_id=20, mode=start)
    query.data = "admin:help_topic:" + token
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    assert "draft" not in context.user_data.get("admin_state", {})
    assert query.answer.await_count
    assert normal.snapshot() == normal_state and normal.path.read_bytes() == normal_bytes


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_oversized_localized_help_override_has_balanced_pages_and_bounded_alert(tmp_path, language):
    db, context, _ = setup(tmp_path, language)
    db.set_text_override(language, "admin_help_topics", "conditions", "<b>" + "🌻&amp; " * 1500 + "</b>")
    db.set_text_override(language, "admin_validation", "definition", "🌻" * 500)
    context.application.bot_data["locale_overrides"] = db.get_locale_overrides()
    await route(context, "control_decisions:edit:1")
    await route(context, "control_decisions:changes:conditions")
    token = next(iter(context.user_data["admin_state"]["keyboard_tokens"]["field_help"]["values"]))
    result = await route(context, "field_help:" + token)
    combined, index = "", 0
    while True:
        body = rendered(result)
        assert len(body.encode("utf-16-le")) // 2 <= 1400
        for tag in ("b", "code"):
            assert body.count("<" + tag + ">") == body.count("</" + tag + ">")
        if "🌻" not in body:
            break
        combined += unescape(re.sub(r"<[^>]*>", "", body))
        index += 1
        result = await help_click(context, index)
    assert combined.count("🌻") == 1500
    assert len(validation_text(context.user_data["admin_state"]["translator"]).encode("utf-16-le")) // 2 <= 200


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_saved_legacy_help_override_remains_available_with_bounded_navigation(tmp_path, language):
    db, context, _ = setup(tmp_path, language)
    db.set_text_override(language, "admin_help", "control_decisions", "<b>Custom Help</b>\n" + "🌻 " * 2000)
    context.application.bot_data["locale_overrides"] = db.get_locale_overrides()
    await route(context, "control_decisions:edit:1")
    result = await route(context, "control_decisions:help:edit_menu")
    seen, page = "", 0
    while "🌻" in rendered(result):
        body = rendered(result)
        assert len(body.encode("utf-16-le")) // 2 <= 1400
        seen += body
        page += 1
        result = await help_click(context, page)
    assert seen.count("🌻") == 2000
    await help_click(context, "back")
    assert context.user_data["admin_state"]["pending_decision"]["name"] == "Source"


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("workflow,field,summary", [
    ("decision", "changes:conditions", "conditions"),
    ("decision", "changes:exact", "exact"),
    ("decision", "branch:conditions:one", "conditions"),
    ("decision", "branch:effects:one", "effects"),
    ("campaign_effects", "conditions", "conditions"),
    ("campaign_effects", "changes", "changes"),
    ("campaign_modifiers", "conditions", "conditions"),
])
async def test_invalid_authoring_fields_keep_input_and_use_safe_localized_summaries(tmp_path, language, workflow, field, summary):
    from test_campaign_previews import modifier
    db, context, _ = setup(tmp_path, language)
    if workflow == "decision":
        await route(context, "control_decisions:edit:1")
        owner_key, prefix = "pending_decision", "control_decisions"
    else:
        context.user_data["admin_state"] = {"flow": workflow, "draft": effect() if workflow == "campaign_effects" else modifier()}
        owner_key, prefix = "draft", workflow
    await route(context, f"{prefix}:{field}")
    state = context.user_data["admin_state"]
    owner, awaiting, snapshot = deepcopy(state[owner_key]), deepcopy(context.user_data["awaiting_input"]), db.snapshot()
    bad = 'tree: {"FOREIGN_SECRET":987654321}' if summary == "conditions" else 'effects: [{"type":"FOREIGN_SECRET","value":987654321}]'
    reply = await text(context, bad)
    message = unescape(reply.reply_text.await_args.args[0])
    assert message == validation_text(state["translator"], summary)
    assert "FOREIGN_SECRET" not in message and "987654321" not in message
    assert state[owner_key] == owner and context.user_data["awaiting_input"] == awaiting
    assert db.snapshot() == snapshot


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_bilingual_examples_use_actual_option_and_trigger_field_handlers(tmp_path, language):
    db, context, _ = setup(tmp_path, language)
    await route(context, "control_decisions:edit:1")
    state = context.user_data["admin_state"]
    examples = {example for topic in ("options", "bilingual")
                for example in spans(topic_text(state["translator"], topic))}
    snapshot = db.snapshot()
    for example in examples:
        await route(context, "control_decisions:branch:add")
        await text(context, example)
        assert state["pending_decision"]["player_branch"]["options"][-1]["label"] == {"en": "Build", "uk": "Будувати"}
        await route(context, "triggers:new")
        await route(context, "triggers:action:resolution")
        await route(context, "triggers:stage:add:choice")
        await route(context, "triggers:option:0:yes")
        for field in ("title", "description", "option_label"):
            await route(context, "triggers:input:" + field)
            await text(context, example)
            action = state["trigger_draft"]["action"]
            localized = action["stages"][0]["options"][0]["label"] if field == "option_label" else action[field]
            assert localized == {"en": "Build", "uk": "Будувати"}
    assert db.snapshot() == snapshot
