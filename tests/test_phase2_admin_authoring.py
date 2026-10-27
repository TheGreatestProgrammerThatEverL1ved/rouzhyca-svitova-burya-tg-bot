from __future__ import annotations

import re
from copy import deepcopy
from html import unescape
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.application import DecisionWarService
from bot.application.moves import MoveService
from bot.domain.campaign_effects import apply_scheduled_effects
from bot.domain.effects import apply_effects
from bot.domain.structured_conditions import EvaluationContext, evaluate_tree
from bot.i18n import I18nManager
from bot.keyboards import control_decision_changes_editor_keyboard
from bot.telegram.admin_campaign_effects import (_apply_campaign_effect_changes,
                                                 _apply_campaign_effect_conditions,
                                                 _apply_campaign_effect_name, _effect_text)
from bot.telegram.admin_campaign_modifiers import (_apply_campaign_modifier_conditions,
                                                   _apply_campaign_modifier_name, _modifier_text)
from bot.telegram.admin_decisions import (_apply_control_decision_conditions, _apply_control_decision_description,
                                          _apply_control_decision_exact, _apply_control_decision_name,
                                          _apply_control_decision_uses)
from bot.telegram.admin_help import admin_help_text, topic_text
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.text_router import handle_text_message
from bot.telegram.admin_primitives import (parse_assignments, parse_conditions,
                                           render_condition, render_conditions_html, render_effects_html)
from bot.telegram.common import _format_control_decision_condition


def _country(money: int = 10, happiness: int = 50) -> dict:
    return {"name": "A", "resources": {"money": money, "happiness": happiness, "divisions": 3},
            "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": []}


def _setup(tmp_path):
    config = BotConfig(bot_token="token", admins=[100], enable_i18n=True, default_language="en")
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.create_country("A", _country())
    db.create_country("B", _country(7))
    translate = I18nManager(config).get_translator("en")
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"config": config, "db": db, "i18n": I18nManager(config),
                                             "resource_emojis": {}, "resource_caps": {}}),
        user_data={"admin_state": {"flow": "control_decisions", "country": "A", "translator": translate,
                                   "pending_decision": {"number": 2, "name": "Ultimatum", "description": "<test>"}}},
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )
    message = SimpleNamespace(from_user=SimpleNamespace(id=100), reply_text=AsyncMock())
    return db, context, message, translate


def test_copyable_help_examples_parse_and_have_readable_output(tmp_path):
    db, _, _, translate = _setup(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "Earlier"})
    text = unescape("\n".join(topic_text(translate, key) for key in ("tree_or", "tree_history", "typed")))
    examples = re.findall(r"<code>(tree: \{.*?\})</code>", text)
    assert len(examples) == 2
    state = db.snapshot()
    state["countries"]["A"]["resources"]["happiness"] = 80
    for example in examples:
        parsed = parse_conditions(example)
        assert len(parsed) == 1
        assert evaluate_tree(parsed[0], state, EvaluationContext("A", 1)) is True
        rendered = render_condition(parsed[0], translate)
        assert "{" not in rendered and "OR" in rendered
    typed_example = re.search(r"<code>(effects: \[.*?\])</code>", text)
    assert typed_example and parse_assignments(typed_example.group(1))[0]["value"] == 5
    assert parse_assignments("set money=0\nset B.divisions=0")[0]["value"] == 0
    assert parse_assignments('effects: [{"type":"add_resource","target":"acting","resource":"money","value":2}]')[0]["type"] == "add_resource"
    with pytest.raises(ValueError):
        parse_assignments("money:100")


def test_structured_rendering_escapes_names_and_callbacks_fit_telegram(tmp_path):
    _, _, _, translate = _setup(tmp_path)
    tree = parse_conditions('tree: {"war":{"country":{"fixed":"<B>"}}}')
    assert "&lt;B&gt;" in render_conditions_html(tree, translate)
    assert "<B>" not in render_conditions_html(tree, translate)
    effects = parse_assignments("set <B>.money=0")
    assert "&lt;B&gt;" in render_effects_html(effects, translate)
    keyboard = control_decision_changes_editor_keyboard(has_selection=True, translate=translate)
    assert all(len(button.callback_data.encode()) <= 64 for row in keyboard.inline_keyboard for button in row)


@pytest.mark.parametrize(("language", "label"), [("en", "stops at zero"), ("uk", "не нижче нуля")])
def test_mandatory_losses_are_authorable_and_explicit_in_rendering(tmp_path, language, label):
    from bot.telegram.admin_primitives import parse_branch_effects
    db, context, _, _ = _setup(tmp_path)
    translate = context.application.bot_data["i18n"].get_translator(language)
    text = 'effects: [{"type":"add_resource","target":"acting","resource":"factories","value":-2,"clamp_at_zero":true}]'
    effects = parse_assignments(text)
    assert parse_branch_effects(text) == effects
    assert effects[0]["clamp_at_zero"] is True
    assert label in render_effects_html(effects, translate)
    db.upsert_control_decision("A", {"number": 2, "name": "Loss", "effects": effects})
    assert Database(path=db.path, remote_mirror=None).list_control_decisions("A")[0]["effects"] == effects


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("value", ["money:not-a-number", "global.tension:nope"])
async def test_invalid_control_decision_change_text_keeps_editor(tmp_path, value):
    db, context, _, translate = _setup(tmp_path)
    state = context.user_data["admin_state"]
    state["stage"] = "changes"
    state["input_header"] = "Enter changes"
    state["message_context"] = {"chat_id": 100, "message_id": 5}
    before = deepcopy(state["pending_decision"])
    context.user_data["awaiting_input"] = {
        "flow": "admin", "handler": "control_decision_changes", "input_type": "string",
    }
    message = SimpleNamespace(
        text=value, entities=None, caption_entities=None,
        from_user=SimpleNamespace(id=100), reply_text=AsyncMock(),
    )

    await handle_text_message(SimpleNamespace(effective_user=message.from_user, message=message), context)

    assert message.reply_text.await_args.args[0] == translate("control_decisions", "changes_invalid")
    assert state["pending_decision"] == before
    assert state["stage"] == "changes"
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_changes"
    context.bot.edit_message_text.assert_awaited_once()


@pytest.mark.anyio("asyncio")
async def test_exact_editor_back_keeps_draft(tmp_path):
    db, context, _, _ = _setup(tmp_path)
    config = context.application.bot_data["config"]
    query = SimpleNamespace(from_user=SimpleNamespace(id=100),
                            message=SimpleNamespace(chat_id=1, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    before = deepcopy(context.user_data["admin_state"]["pending_decision"])
    await handle_admin_actions(query, "control_decisions:changes:exact", context, config, db)
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_exact"
    await handle_admin_actions(query, "control_decisions:changes:editor", context, config, db)
    assert "awaiting_input" not in context.user_data
    assert all(context.user_data["admin_state"]["pending_decision"][key] == value
               for key, value in before.items())
    denied = SimpleNamespace(from_user=SimpleNamespace(id=999),
                             message=query.message, edit_message_text=AsyncMock(),
                             answer=AsyncMock())
    await handle_admin_actions(denied, "control_decisions:changes:exact", context, config, db)
    assert "awaiting_input" not in context.user_data
    assert all(context.user_data["admin_state"]["pending_decision"][key] == value
               for key, value in before.items())


@pytest.mark.anyio("asyncio")
async def test_decision_authoring_save_reload_render_and_exact_execution(tmp_path):
    db, context, message, translate = _setup(tmp_path)
    tree = 'tree: {"any":[{"war":{"country":"acting"}},{"compare":{"left":{"resource":{"country":"acting","name":"happiness"}},"op":">=","right":{"number":50}}}]}'
    await _apply_control_decision_conditions(context, db, tree, message)
    await _apply_control_decision_exact(context, db, "set money=0\nset B.divisions=0", message)
    assert context.user_data["admin_state"]["pending_decision"]["effects"][0]["value"] == 0
    await _apply_control_decision_uses(context, db, 1, message)
    loaded = Database(path=tmp_path / "game.json", remote_mirror=None)
    saved = loaded.list_control_decisions("A")[0]
    assert saved["conditions"][0]["any"]
    assert saved["effects"][0]["value"] == 0
    assert "OR" in _format_control_decision_condition(saved["conditions"][0], translate)
    assert "{" not in _format_control_decision_condition(saved["conditions"][0], translate)
    loaded.commit(lambda state: apply_effects(state, saved, EvaluationContext("A", 1)))
    assert loaded.snapshot()["countries"]["A"]["resources"]["money"] == 0
    assert loaded.snapshot()["countries"]["B"]["resources"]["divisions"] == 0


@pytest.mark.anyio("asyncio")
async def test_editing_name_preserves_structured_conditions_and_typed_effects(tmp_path):
    db, context, message, _ = _setup(tmp_path)
    conditions = parse_conditions('tree: {"not":{"war":{"country":"acting"}}}')
    effects = parse_assignments("set money=0")
    saved = db.upsert_control_decision("A", {"number": 1, "name": "Original",
                                               "conditions": conditions, "effects": effects})
    context.user_data["admin_state"]["pending_decision"] = deepcopy(saved)
    await _apply_control_decision_name(context, db, "Renamed", message)
    await _apply_control_decision_description(context, db, "Still applies", message)
    await _apply_control_decision_uses(context, db, 1, message)
    loaded = Database(path=tmp_path / "game.json", remote_mirror=None).list_control_decisions("A")[0]
    assert loaded["name"] == "Renamed"
    assert loaded["conditions"] == conditions
    assert loaded["effects"] == effects
    assert loaded["revision"] == 2


@pytest.mark.anyio("asyncio")
async def test_stale_decision_draft_is_reported_without_overwriting(tmp_path):
    db, context, message, _ = _setup(tmp_path)
    saved = db.upsert_control_decision("A", {"number": 1, "name": "First"})
    context.user_data["admin_state"]["pending_decision"] = deepcopy(saved)
    db.upsert_control_decision("A", dict(saved, name="Newer"), expected_revision=1)
    await _apply_control_decision_uses(context, db, 1, message)
    assert db.list_control_decisions("A")[0]["name"] == "Newer"
    assert context.user_data["admin_state"]["pending_decision"]["revision"] == 1
    assert "changed by another Admin" in message.reply_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_invalid_tree_keeps_drafts_and_global_restriction(tmp_path):
    db, context, message, translate = _setup(tmp_path)
    previous = deepcopy(context.user_data["admin_state"]["pending_decision"])
    await _apply_control_decision_conditions(context, db, 'tree: {"any":[]}', message)
    assert context.user_data["admin_state"]["pending_decision"] == previous
    message.reply_text.assert_awaited()
    await _apply_control_decision_exact(context, db, "set money=oops", message)
    assert context.user_data["admin_state"]["pending_decision"] == previous
    context.user_data["admin_state"].pop("pending_decision")
    await _apply_control_decision_conditions(context, db, "money >= 0", message)
    await _apply_control_decision_exact(context, db, "set money=0", message)
    assert "pending_decision" not in context.user_data["admin_state"]

    draft = {"id": "g", "name": "Global", "scope": "global", "start_move": 1, "every_moves": 1,
             "target_countries": [], "global_changes": {"tension": 1}, "resource_changes": {}, "conditions": []}
    context.user_data["admin_state"] = {"flow": "campaign_effects", "translator": translate, "draft": draft,
                                        "input_header": "Condition"}
    await _apply_campaign_effect_conditions(context, db, 'tree: {"war":{"country":"acting"}}', message)
    assert draft["conditions"] == []
    await _apply_campaign_effect_changes(context, db, "set money=0", message)
    assert draft["global_changes"] == {"tension": 1}
    await _apply_campaign_effect_changes(context, db, 'effects: [{"type":"set_resource","target":"acting","resource":"money","value":0}]', message)
    assert draft.get("effects") is None


@pytest.mark.anyio("asyncio")
async def test_scheduled_and_modifier_structured_drafts_round_trip(tmp_path):
    db, context, message, translate = _setup(tmp_path)
    tree = 'tree: {"not":{"compare":{"left":{"move":"current"},"op":"<","right":{"number":2}}}}'
    effect = {"id": "effect", "name": "Pulse", "scope": "country", "target_mode": "one",
              "target_countries": ["A"], "start_move": 2, "every_moves": 1,
              "resource_changes": {"money": 2}, "global_changes": {}, "conditions": []}
    context.user_data["admin_state"] = {"flow": "campaign_effects", "translator": translate, "draft": effect}
    await _apply_campaign_effect_conditions(context, db, tree, message)
    await _apply_campaign_effect_changes(context, db, "money:2\nset money=0", message)
    assert effect["effects"][0]["value"] == 0
    saved = db.create_scheduled_effect(effect)
    loaded = Database(path=tmp_path / "game.json", remote_mirror=None).get_scheduled_effect(saved["id"])
    assert "NOT" in _effect_text(loaded, translate)
    state = db.snapshot()
    result = apply_scheduled_effects(state, 2, [loaded])
    assert len(result.applied) == 1
    assert state["countries"]["A"]["resources"]["money"] == 0

    modifier = {"id": "modifier", "name": "Happy", "target_mode": "all", "target_countries": [],
                "modifier_key": "factory_production", "multiplier": 2, "conditions": []}
    context.user_data["admin_state"] = {"flow": "campaign_modifiers", "translator": translate, "draft": modifier}
    await _apply_campaign_modifier_conditions(context, db, tree, message)
    stored = db.create_campaign_modifier(modifier)
    loaded_modifier = Database(path=tmp_path / "game.json", remote_mirror=None).get_campaign_modifier(stored["id"])
    assert loaded_modifier["conditions"] == modifier["conditions"]
    assert "NOT" in _modifier_text(loaded_modifier, translate)

    context.user_data["admin_state"] = {"flow": "campaign_effects", "translator": translate,
                                        "draft": deepcopy(loaded)}
    await _apply_campaign_effect_name(context, db, "Renamed pulse", message)
    edited_effect = db.upsert_scheduled_effect(
        context.user_data["admin_state"]["draft"], expected_revision=loaded["revision"]
    )
    assert edited_effect["conditions"] == loaded["conditions"]
    assert edited_effect["effects"] == loaded["effects"]

    context.user_data["admin_state"] = {"flow": "campaign_modifiers", "translator": translate,
                                        "draft": deepcopy(loaded_modifier)}
    await _apply_campaign_modifier_name(context, db, "Renamed modifier", message)
    edited_modifier = db.upsert_campaign_modifier(
        context.user_data["admin_state"]["draft"],
        expected_revision=loaded_modifier["revision"],
    )
    assert edited_modifier["conditions"] == loaded_modifier["conditions"]


@pytest.mark.anyio("asyncio")
async def test_typed_global_add_and_fixed_foreign_scheduled_set(tmp_path):
    db, context, message, translate = _setup(tmp_path)
    global_draft = {"id": "g", "name": "Tension", "scope": "global", "start_move": 1,
                    "every_moves": 1, "target_countries": [], "global_changes": {},
                    "resource_changes": {}, "conditions": []}
    context.user_data["admin_state"] = {"flow": "campaign_effects", "translator": translate,
                                        "draft": global_draft}
    await _apply_campaign_effect_changes(context, db, 'effects: [{"type":"add_global","name":"tension","value":2}]', message)
    assert global_draft["effects"][0]["type"] == "add_global"
    global_saved = db.create_scheduled_effect(global_draft)
    country_draft = {"name": "B zero", "scope": "country", "target_mode": "one",
                     "target_countries": ["A"], "start_move": 1, "every_moves": 1,
                     "resource_changes": {}, "global_changes": {}, "conditions": []}
    context.user_data["admin_state"] = {"flow": "campaign_effects", "translator": translate,
                                        "draft": country_draft}
    await _apply_campaign_effect_changes(context, db, "set B.money=0", message)
    country_saved = db.create_scheduled_effect(country_draft)
    loaded = Database(path=tmp_path / "game.json", remote_mirror=None)
    definitions = [loaded.get_scheduled_effect(global_saved["id"]), loaded.get_scheduled_effect(country_saved["id"])]
    state = loaded.snapshot()
    apply_scheduled_effects(state, 1, definitions)
    assert state["global_variables"]["tension"] == 2
    assert state["countries"]["B"]["resources"]["money"] == 0


def test_concurrent_definition_saves_reject_stale_revisions(tmp_path):
    db, _, _, _ = _setup(tmp_path)
    decision = db.upsert_control_decision("A", {"number": 1, "name": "One"}, expected_revision=0)
    db.upsert_control_decision("A", dict(decision, name="Two"), expected_revision=1)
    with pytest.raises(ValueError, match="changed"):
        db.upsert_control_decision("A", dict(decision, name="Old"), expected_revision=1)
    assert db.list_control_decisions("A")[0]["name"] == "Two"

    effect = db.create_scheduled_effect({"name": "E", "scope": "global", "start_move": 1,
                                         "every_moves": 1, "global_changes": {"tension": 1}})
    db.upsert_scheduled_effect(dict(effect, name="E2"), expected_revision=1)
    with pytest.raises(ValueError, match="changed"):
        db.upsert_scheduled_effect(dict(effect, name="Old"), expected_revision=1)
    modifier = db.create_campaign_modifier({"name": "M", "target_mode": "all", "modifier_key": "factory_production",
                                           "multiplier": 2, "conditions": []})
    db.upsert_campaign_modifier(dict(modifier, name="M2"), expected_revision=1)
    with pytest.raises(ValueError, match="changed"):
        db.upsert_campaign_modifier(dict(modifier, name="Old"), expected_revision=1)


def test_authored_history_or_condition_executes_after_consumption(tmp_path):
    db, _, _, translate = _setup(tmp_path)
    db.upsert_control_decision("A", {"number": 1, "name": "First", "max_uses": 1})
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    relative = parse_conditions('tree: {"all":[{"compare":{"left":{"move":"since_source"},"op":"<=","right":{"number":4}}},{"decision":{"country":"acting","number":1,"test":"used_in_move","move":{"move":"source"}}}]}')
    assert evaluate_tree(relative[0], db.snapshot(), EvaluationContext("A", 2, source_move=1))
    assert "source" in render_condition(relative[0], translate)
    tree = parse_conditions('tree: {"any":[{"decision":{"country":"acting","number":1,"test":"used"}},{"compare":{"left":{"resource":{"country":"acting","name":"happiness"}},"op":">=","right":{"number":70}}}]}')
    saved = db.upsert_control_decision("A", {"number": 2, "name": "Follow-up", "conditions": tree,
                                                 "effects": parse_assignments("set money=0")})
    loaded = Database(path=tmp_path / "game.json", remote_mirror=None)
    assert loaded.list_control_decisions("A")[1]["conditions"] == tree
    assert "OR" in _format_control_decision_condition(saved["conditions"][0], translate)
    assert DecisionWarService(loaded).select_decision(country="A", number=2).status == "saved"
    result = MoveService(loaded).progress(caps={}, expected_move=2)
    assert "A" in result.applied_decisions
    assert loaded.snapshot()["countries"]["A"]["resources"]["money"] == 0


@pytest.mark.anyio("asyncio")
async def test_manual_action_routed_edit_invalid_back_save_clear_and_permission(tmp_path):
    db, context, message, _ = _setup(tmp_path)
    config = context.application.bot_data["config"]
    saved = db.upsert_control_decision("A", {"number":1, "name":"Manual", "effects":parse_assignments("set money=5")})
    query = SimpleNamespace(from_user=SimpleNamespace(id=100),
        message=SimpleNamespace(chat_id=100,message_id=1), edit_message_text=AsyncMock(), answer=AsyncMock())
    await handle_admin_actions(query, "control_decisions:edit:1", context, config, db)
    await handle_admin_actions(query, "control_decisions:field:manual_action", context, config, db)
    assert context.user_data["awaiting_input"]["handler"]=="control_decision_manual_action"
    message.entities=None
    message.caption_entities=None
    message.text="uk: неповне"
    update=SimpleNamespace(effective_user=SimpleNamespace(id=100),effective_message=message,message=message)
    await handle_text_message(update, context)
    assert context.user_data["admin_state"]["pending_decision"]==saved
    assert "awaiting_input" in context.user_data
    message.text="uk: Повідомте Адміну <вибір>.\nen: Tell the Admin <choice>."
    await handle_text_message(update, context)
    manual=context.user_data["admin_state"]["pending_decision"]["manual_action"].copy()
    await handle_admin_actions(query,"control_decisions:edit_menu",context,config,db)
    assert "&lt;choice&gt;" in query.edit_message_text.await_args.args[0]
    assert db.list_control_decisions("A")[0]==saved
    await handle_admin_actions(query,"control_decisions:save",context,config,db)
    persisted=Database(path=db.path,remote_mirror=None).list_control_decisions("A")[0]
    assert persisted["manual_action"]==manual and persisted["effects"]==saved["effects"]
    await handle_admin_actions(query,"control_decisions:edit:1",context,config,db)
    await handle_admin_actions(query,"control_decisions:field:manual_action",context,config,db)
    message.text="clear"
    await handle_text_message(update,context)
    await handle_admin_actions(query,"control_decisions:save",context,config,db)
    assert "manual_action" not in db.list_control_decisions("A")[0]
    await handle_admin_actions(query,"control_decisions:edit:1",context,config,db)
    await handle_admin_actions(query,"control_decisions:field:manual_action",context,config,db)
    config.admins=[]
    message.text="uk: Обхід\nen: Bypass"
    before=db.snapshot()
    await handle_text_message(update,context)
    assert db.snapshot()==before and "awaiting_input" not in context.user_data
