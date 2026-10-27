from copy import deepcopy
import json
import re
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import DecisionWarService, MoveService, ResolutionService, TriggerService
from bot.application.wt_rules import WtRuleService
from bot.application.moves import StaleMoveError
from bot.config import BotConfig
from bot.database import Database
from bot.domain.triggers import normalize_source
from bot.i18n import I18nManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.admin_triggers import _new_stage, apply_trigger_input
from bot.telegram.resolutions import handle_actions as handle_resolution_actions
from bot.telegram.target_selectors import token as selector_token
from bot.telegram.admin_help import admin_help_text, help_topics, topic_text, validation_text
from bot.telegram.admin_primitives import parse_branch_effects, parse_conditions
from bot.telegram.admin_decisions import _parse_resource_changes


def _country(money=0):
    return {"resources": {"money": money, "happiness": 100, "factories": 0,
                          "military_factories": 0, "shipyards": 0, "divisions": 0,
                          "ships": 0}, "extra_resources": {}, "disabled_resources": [],
            "modifiers": {}, "players": [], "deals": []}


def _setup(tmp_path, *, repeat=False, long=False, language="en"):
    config = BotConfig(bot_token="token", admins=[10], default_language=language, enable_i18n=True)
    db = Database(path=tmp_path / "game.json", default_language=language, remote_mirror=None)
    country = "France " + "L" * 100 if long else "France"
    db.create_country(country, _country(30))
    db.create_country("Germany", _country())
    decision = db.upsert_control_decision(country, {"number": 1, "name": "Source " + "N" * 100 if long else "Source",
                                                   "max_uses": 0 if repeat else 1,
                                                   "resource_changes": {"money": 20}})
    context = SimpleNamespace(application=SimpleNamespace(bot_data={"config": config, "db": db,
                                            "i18n": I18nManager(config), "resource_caps": {},
                                            "resource_emojis": {}}), user_data={},
                              bot=SimpleNamespace(edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=10),
                            message=SimpleNamespace(chat_id=1, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=10), reply_text=AsyncMock())
    return config, db, context, query, message, country, decision


def _callbacks(query):
    return [button.callback_data for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row]


async def _route(env, action):
    config, db, context, query, *_ = env
    await handle_admin_actions(query, action, context, config, db)


async def _type(env, field, value):
    _, db, context, _, message, *_ = env
    await _route(env, f"triggers:input:{field}")
    assert context.user_data["awaiting_input"]["handler"] == "trigger_input"
    await apply_trigger_input(context, db, value, message)


async def _choose(env, kind, key):
    _, _, context, query, *_ = env
    prefix = f"admin:triggers:select:{kind}"
    callbacks = [item for item in _callbacks(query) if item.startswith(prefix + ":select:")]
    token_store = context.user_data["admin_state"]["keyboard_tokens"][prefix]["values"]
    token = next(token for token, value in token_store.items() if value == key)
    callback = next(item for item in callbacks if item.endswith(":" + token))
    assert len(callback.encode()) <= 64
    await _route(env, callback.split("admin:", 1)[1])


async def _author_effect(env, *, delay=3, condition="at war with Germany", name="Follow-up"):
    _, db, _, _, _, country, decision = env
    await _route(env, "triggers:new")
    await _type(env, "name", name)
    await _route(env, "triggers:source")
    await _choose(env, "source_country", country)
    await _choose(env, "source_decision", decision["id"])
    await _type(env, "delay", str(delay))
    await _type(env, "conditions", condition)
    await _type(env, "effects", "add money:-30")
    await _route(env, "triggers:save")
    definitions = db.snapshot()["trigger_definitions"]
    assert len(definitions) == 1
    return next(iter(definitions.values()))


@pytest.mark.anyio("asyncio")
async def test_recent_fact_diagnostic_shows_source_and_move(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, *_ = env
    from bot.application.admin_resources import AdminResourceService
    AdminResourceService(db).adjust_single(country="France", resource="happiness", delta=-2,
                                            actor_id=10)
    await _route(env, "triggers:facts")
    text = query.edit_message_text.await_args.args[0]
    assert "Move 1" in text
    assert "admin_resource" in text
    assert "event:1" in text
    assert "requested -2, applied -2" in text
    assert _callbacks(query) == ["admin:triggers:home"]


@pytest.mark.anyio("asyncio")
async def test_routed_create_reload_edit_toggle_stale_and_help(tmp_path):
    env = _setup(tmp_path, long=True)
    config, db, context, query, _, country, decision = env
    denied = deepcopy(query)
    denied.from_user.id = 999
    await handle_admin_actions(denied, "triggers", context, config, db)
    assert "not an administrator" in denied.edit_message_text.await_args.args[0]

    definition = await _author_effect(env, name="T" * 200)
    assert definition["source"] == {"kind": "decision_used", "country": country, "decision_id": decision["id"]}
    assert definition["revision"] == 1
    assert Database(path=db.path, remote_mirror=None).snapshot()["trigger_definitions"][definition["id"]] == definition
    await _route(env, "triggers:definitions")
    assert all(len(callback.encode()) <= 64 for callback in _callbacks(query))
    selected = next(item for item in _callbacks(query) if ":definitions:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    await _route(env, "triggers:edit")
    draft = deepcopy(context.user_data["admin_state"]["trigger_draft"])
    await _route(env, "triggers:help:editor")
    assert context.user_data["admin_state"]["trigger_draft"] == draft
    assert context.user_data["admin_state"]["help_session"]["back"] == "admin:triggers:editor"
    token = next(k for k, value in context.user_data["admin_state"]["keyboard_tokens"]["help_topics"]["values"].items() if value == "back")
    assert f"admin:help_topic:{token}" in _callbacks(query)
    await _route(env, f"help_topic:{token}")
    await _route(env, "triggers:editor")
    await _type(env, "name", "Edited follow-up")
    await _route(env, "triggers:save")
    assert db.snapshot()["trigger_definitions"][definition["id"]]["revision"] == 2
    await _route(env, "triggers:toggle")
    assert db.snapshot()["trigger_definitions"][definition["id"]]["enabled"] is False
    await _route(env, "triggers:toggle")
    assert db.snapshot()["trigger_definitions"][definition["id"]]["enabled"] is True
    await _route(env, "triggers:edit")
    TriggerService(db, config=config).save(actor_user_id=10, candidate={**db.snapshot()["trigger_definitions"][definition["id"]], "name": "Other"}, expected_revision=4)
    await _type(env, "name", "Stale")
    await _route(env, "triggers:save")
    assert "stale" in query.answer.await_args.args[0]
    assert db.snapshot()["trigger_definitions"][definition["id"]]["name"] == "Other"


@pytest.mark.anyio("asyncio")
async def test_routed_effect_due_and_occurrence_snapshot(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, country, _ = env
    definition = await _author_effect(env, delay=1, condition="money >= 20")
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    occurrence = next(iter(db.snapshot()["trigger_occurrences"].values()))
    assert occurrence["status"] == "applied"
    assert db.snapshot()["countries"][country]["resources"]["money"] == 20
    await _route(env, "triggers:occurrences")
    callbacks = _callbacks(query)
    selected = next(item for item in callbacks if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    detail = query.edit_message_text.await_args.args[0]
    assert "immediate result" in detail and occurrence["source"]["use_id"] in detail
    assert "Due move: 2" in detail and "Status: <b>applied</b>" in detail
    await _route(env, "triggers:detail")
    await _route(env, "triggers:toggle")
    assert db.snapshot()["trigger_occurrences"][occurrence["id"]] == occurrence
    await _route(env, "triggers:delete")
    assert "referenced" in query.answer.await_args.args[0]
    with pytest.raises(StaleMoveError):
        MoveService(Database(path=db.path, remote_mirror=None)).progress(caps={}, expected_move=1)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_routed_resolution_action_uses_phase_three_stages(tmp_path, language):
    env = _setup(tmp_path, language=language)
    _, db, context, query, _, country, decision = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Later approval")
    await _route(env, "triggers:source")
    await _choose(env, "source_country", country)
    await _choose(env, "source_decision", decision["id"])
    await _route(env, "triggers:action:resolution")
    await _type(env, "title", "Request | Запит")
    await _type(env, "description", "Choose | Оберіть")
    await _route(env, "triggers:stages")
    await _route(env, "triggers:stage:add:choice")
    await _route(env, "triggers:option:0:yes")
    await _type(env, "option_effects", "add money:5")
    await _route(env, "triggers:stages")
    await _route(env, "triggers:stage:add:admin_approval")
    await _route(env, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    assert [stage["kind"] for stage in definition["action"]["stages"]] == ["choice", "admin_approval"]
    assert definition["action"]["stages"][0]["options"][0]["result"] == "continue"
    assert definition["action"]["stages"][0]["options"][0]["effects"][0]["value"] == 5
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    occurrence = next(iter(db.snapshot()["trigger_occurrences"].values()))
    assert occurrence["status"] == "dispatched"
    assert occurrence["resolution_id"] in db.snapshot()["resolutions"]
    db.register_player(11)
    db.add_player_country(11, country)
    player_query = SimpleNamespace(from_user=SimpleNamespace(id=11),
                                   message=SimpleNamespace(chat_id=11, message_id=1),
                                   edit_message_text=AsyncMock(), answer=AsyncMock())
    await handle_resolution_actions(player_query, ["i"], context, env[0], db)
    assert f"r:v:{occurrence['resolution_id']}" in _callbacks(player_query)
    await handle_resolution_actions(player_query, ["v", occurrence["resolution_id"]], context, env[0], db)
    choice = next(item for item in _callbacks(player_query) if item.startswith("r:p:") and ":yes:" in item)
    await handle_resolution_actions(player_query, choice.split(":")[1:], context, env[0], db)
    persisted = Database(path=db.path, remote_mirror=None)
    intermediate = persisted.snapshot()["resolutions"][occurrence["resolution_id"]]
    assert intermediate["current_stage"] == 1
    admin_config = BotConfig(bot_token="token", admins=[10], sysadmins=[10], default_language=language, enable_i18n=True)
    context.application.bot_data["config"] = admin_config
    await handle_resolution_actions(query, ["v", occurrence["resolution_id"]], context, admin_config, db)
    approval = next(item for item in _callbacks(query) if item.startswith("r:p:") and ":accept:" in item)
    await handle_resolution_actions(query, approval.split(":")[1:], context, admin_config, db)
    assert Database(path=db.path, remote_mirror=None).snapshot()["resolutions"][occurrence["resolution_id"]]["status"] == "resolved"
    assert db.snapshot()["countries"][country]["resources"]["money"] == 55


@pytest.mark.anyio("asyncio")
async def test_custom_choice_options_remain_savable_after_reorder_and_remove(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, country, decision = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Many outcomes")
    await _route(env, "triggers:source")
    await _choose(env, "source_country", country)
    await _choose(env, "source_decision", decision["id"])
    await _route(env, "triggers:action:resolution")
    await _type(env, "title", "Choice | Вибір")
    await _type(env, "description", "Choose | Оберіть")
    await _route(env, "triggers:stage:add:choice")
    context.application.bot_data["i18n"] = I18nManager(BotConfig(bot_token="token", enable_i18n=False))
    await _route(env, "triggers:option_add:0")
    stages = context.user_data["admin_state"]["trigger_draft"]["action"]["stages"]
    assert stages[0]["options"][-1]["label"] == {"en": "New option", "uk": "Новий варіант"}
    custom_id = stages[0]["options"][-1]["id"]
    await _route(env, f"triggers:option:0:{custom_id}")
    await _type(env, "option_label", "Later | Пізніше")
    await _type(env, "option_effects", "add money:3")
    await _route(env, "triggers:stage:add:admin_approval")
    await _route(env, f"triggers:option:0:{custom_id}")
    await _route(env, "triggers:result:continue")
    await _route(env, "triggers:stage:up:1")
    assert stages[-1]["options"][-1]["result"] == "success"
    await _route(env, "triggers:stage:up:1")
    await _route(env, f"triggers:option:0:{custom_id}")
    await _route(env, "triggers:result:continue")
    assert stages[0]["options"][-1]["result"] == "continue"
    await _route(env, "triggers:stage:remove:1")
    assert stages[-1]["options"][-1]["result"] == "success"
    assert stages[-1]["options"][-1]["label"] == {"en": "Later", "uk": "Пізніше"}
    assert stages[-1]["options"][-1]["effects"][0]["value"] == 3
    await _route(env, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    assert definition["action"]["stages"][0]["options"][-1]["result"] == "success"


def test_default_stage_labels_remain_bilingual_when_i18n_is_disabled():
    manager = I18nManager(BotConfig(bot_token="token", enable_i18n=False))
    assert [option["label"] for option in _new_stage("choice", "France", manager)["options"]] == [
        {"en": "Yes", "uk": "Так"}, {"en": "No", "uk": "Ні"}]
    assert [option["label"] for option in _new_stage("admin_approval", "", manager)["options"]] == [
        {"en": "Accept", "uk": "Прийняти"}, {"en": "Decline", "uk": "Відхилити"}]


@pytest.mark.anyio("asyncio")
async def test_routed_ukrainian_trigger_screens_and_alerts(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, message, country, decision = env
    db.register_player(10)
    db.set_player_language(10, "uk")
    await _route(env, "triggers")
    assert "Тригери контрольних рішень" in query.edit_message_text.await_args.args[0]
    assert any(button.text == "❓ Довідка" for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard for button in row)
    await _route(env, "triggers:new")
    assert "Редактор тригера" in query.edit_message_text.await_args.args[0]
    await _type(env, "name", "")
    assert message.reply_text.await_args.args[0] == validation_text(context.user_data["admin_state"]["translator"], "name")
    await _type(env, "name", "Пізній наслідок")
    await _route(env, "triggers:source")
    assert "Оберіть країну джерела" in query.edit_message_text.await_args.args[0]
    await _choose(env, "source_country", country)
    await _choose(env, "source_decision", decision["id"])
    await _route(env, "triggers:action:resolution")
    await _route(env, "triggers:stage:add:choice")
    options = context.user_data["admin_state"]["trigger_draft"]["action"]["stages"][0]["options"]
    assert options[0]["label"] == {"en": "Yes", "uk": "Так"}
    await _route(env, "triggers:stages")
    assert "Етапи запиту" in query.edit_message_text.await_args.args[0]
    assert "yes: Так" in query.edit_message_text.await_args.args[0]
    await _route(env, "triggers:slots")
    assert "Цільові слоти країн" in query.edit_message_text.await_args.args[0]
    await _route(env, "triggers:option:0:yes")
    await _route(env, "triggers:result:continue")
    assert "Останній етап" in query.answer.await_args.args[0]
    await _route(env, "triggers:input:delay")
    assert "Додатна затримка в ходах" in query.edit_message_text.await_args.args[0]
    assert any(button.text == "⬅️ Назад" for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
               for button in row)
    await _author_effect(env, delay=1, condition="none")
    assert "Стан:" in query.edit_message_text.await_args.args[0]
    await _route(env, "triggers:edit")
    await _type(env, "name", "Змінений наслідок")
    await _route(env, "triggers:save")
    assert "Змінений наслідок" in query.edit_message_text.await_args.args[0]
    await _route(env, "triggers:toggle")
    assert "вимкнено" in query.edit_message_text.await_args.args[0]
    await _route(env, "triggers:toggle")
    await _route(env, "triggers:delete")
    assert db.snapshot()["trigger_definitions"] == {}
    await _author_effect(env, delay=1, condition="none")
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    await _route(env, "triggers:occurrences")
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    detail = query.edit_message_text.await_args.args[0]
    assert "Хід джерела:" in detail and "Стан: <b>застосовано</b>" in detail
    db.commit(lambda snapshot: snapshot.__setitem__("trigger_occurrences", ["malformed evidence"]))
    await _route(env, "triggers:occurrences")
    buttons = [button.text for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
               for button in row]
    assert "⚠️ Пошкоджена колекція" in buttons
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    assert "Пошкоджений випадок тригера" in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_pending_occurrence_keeps_snapshot_after_admin_edit_and_disable(tmp_path):
    env = _setup(tmp_path, repeat=True)
    _, db, context, query, _, country, _ = env
    created = await _author_effect(env, delay=3, condition="money >= 0")
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    before = deepcopy(next(iter(db.snapshot()["trigger_occurrences"].values())))
    assert before["status"] == "pending"
    await _route(env, "triggers:edit")
    await _type(env, "name", "Changed for future")
    await _type(env, "delay", "8")
    await _route(env, "triggers:save")
    await _route(env, "triggers:toggle")
    assert db.snapshot()["trigger_occurrences"][before["id"]] == before
    await _route(env, "triggers:occurrences")
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    shown = query.edit_message_text.await_args.args[0]
    assert created["name"] in shown and "r1" in shown and "Due move: 4" in shown
    restored = Database(path=db.path, remote_mirror=None)
    assert DecisionWarService(restored).select_decision(country=country, number=1).status == "saved"
    MoveService(restored).progress(caps={}, expected_move=2)
    assert len(restored.snapshot()["trigger_occurrences"]) == 1
    MoveService(restored).progress(caps={}, expected_move=3)
    assert restored.snapshot()["trigger_occurrences"][before["id"]]["status"] == "applied"
    assert restored.snapshot()["countries"][country]["resources"]["money"] == 40


@pytest.mark.anyio("asyncio")
async def test_admin_authored_repeatable_uses_and_permanent_skip(tmp_path):
    env = _setup(tmp_path, repeat=True)
    _, db, _, query, _, country, _ = env
    await _author_effect(env, delay=1, condition="at war with Germany")
    for move in (1, 2):
        assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
        MoveService(db).progress(caps={}, expected_move=move)
    records = list(Database(path=db.path, remote_mirror=None).snapshot()["trigger_occurrences"].values())
    assert len(records) == 2
    assert len({item["source"]["use_id"] for item in records}) == 2
    assert all(item["status"] == "skipped" and item["result"]["reason"] == "conditions_false" for item in records)
    assert {item["due_move"] for item in records} == {2, 3}
    await _route(env, "triggers:occurrences")
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    assert "conditions false" in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("war_active", [True, False])
async def test_admin_authored_three_move_fixed_opponent_recheck(tmp_path, war_active):
    env = _setup(tmp_path)
    _, db, _, _, _, country, _ = env
    db.start_war(country, "Germany")
    await _author_effect(env)
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    MoveService(db).progress(caps={}, expected_move=2)
    if not war_active:
        db.end_war(country, "Germany")
    restored = Database(path=db.path, remote_mirror=None)
    MoveService(restored).progress(caps={}, expected_move=3)
    occurrence = next(iter(restored.snapshot()["trigger_occurrences"].values()))
    assert occurrence["due_move"] == 4
    assert occurrence["status"] == ("applied" if war_active else "skipped")
    assert restored.snapshot()["countries"][country]["resources"]["money"] == (20 if war_active else 50)
    with pytest.raises(StaleMoveError):
        MoveService(restored).progress(caps={}, expected_move=3)


@pytest.mark.anyio("asyncio")
async def test_missing_source_and_malformed_diagnostics_are_routed(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, country, _ = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Draft")
    await _route(env, "triggers:source")
    await _choose(env, "source_country", country)
    decision_id = env[-1]["id"]
    await _choose(env, "source_decision", decision_id)
    await _type(env, "effects", "add money:1")
    db.delete_control_decision(country, 1)
    await _route(env, "triggers:save")
    assert "source Decision" in query.answer.await_args.args[0]
    assert context.user_data["admin_state"]["trigger_draft"]["source"]["decision_id"] == decision_id
    db.commit(lambda state: state["trigger_definitions"].update({"broken": "bad definition"}))
    db.commit(lambda state: state["trigger_occurrences"].update({"broken": "bad occurrence"}))
    for kind, expected in (("definitions", "Malformed Trigger definition"),
                           ("occurrences", "Malformed Trigger occurrence")):
        await _route(env, f"triggers:{kind}")
        selected = next(item for item in _callbacks(query) if f":{kind}:select:" in item)
        await _route(env, selected.split("admin:", 1)[1])
        assert expected in query.edit_message_text.await_args.args[0]
    db.commit(lambda state: state.__setitem__("trigger_occurrences", ["bad collection"]))
    await _route(env, "triggers:occurrences")
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    assert "bad collection" in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_safe_delete_and_invalid_effect_input_preserves_draft(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, message, _, _ = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Transient")
    await _route(env, "triggers:source")
    await _choose(env, "source_country", env[-2])
    await _choose(env, "source_decision", env[-1]["id"])
    before = deepcopy(context.user_data["admin_state"]["trigger_draft"])
    await _type(env, "effects", "import os")
    assert context.user_data["admin_state"]["trigger_draft"] == before
    assert message.reply_text.await_args.args[0] == validation_text(context.user_data["admin_state"]["translator"], context.user_data["awaiting_input"]["field"])
    await _type(env, "effects", "add money:1")
    await _route(env, "triggers:save")
    key = next(iter(db.snapshot()["trigger_definitions"]))
    await _route(env, "triggers:delete")
    assert db.snapshot()["trigger_definitions"] == {}
    assert "admin:triggers:new" in _callbacks(query)


@pytest.mark.anyio("asyncio")
async def test_country_approval_stage_uses_bounded_country_selector(tmp_path):
    env = _setup(tmp_path, long=True)
    _, db, _, query, _, country, decision = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Approval")
    await _route(env, "triggers:source")
    await _choose(env, "source_country", country)
    await _choose(env, "source_decision", decision["id"])
    await _route(env, "triggers:action:resolution")
    await _type(env, "title", "Approval | Схвалення")
    await _type(env, "description", "Review | Розгляньте")
    await _route(env, "triggers:stage:add:country_approval")
    await _choose(env, "stage_country", "Germany")
    await _route(env, "triggers:save")
    stage = next(iter(db.snapshot()["trigger_definitions"].values()))["action"]["stages"][0]
    assert stage["kind"] == "country_approval"
    assert stage["scope"] == {"kind": "country", "country": "Germany"}
    assert all(len(item.encode()) <= 64 for item in _callbacks(query))


@pytest.mark.anyio("asyncio")
async def test_valid_routed_crud_survives_malformed_neighbors(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, _, _ = env
    valid = await _author_effect(env, condition="none")
    db.commit(lambda state: state["trigger_definitions"].update({"bad": {"id": "bad", "revision": "x"}}))
    db.commit(lambda state: state["trigger_occurrences"].update({"bad": {"trigger": ["bad"]}}))
    await _route(env, "triggers:definitions")
    tokens = context.user_data["admin_state"]["keyboard_tokens"]["admin:triggers:definitions"]["values"]
    token = next(token for token, key in tokens.items() if key == valid["id"])
    await _route(env, f"triggers:definitions:select:{token}")
    await _route(env, "triggers:edit")
    await _type(env, "name", "Still editable")
    await _route(env, "triggers:save")
    assert db.snapshot()["trigger_definitions"][valid["id"]]["name"] == "Still editable"
    await _route(env, "triggers:toggle")
    assert db.snapshot()["trigger_definitions"][valid["id"]]["enabled"] is False
    await _route(env, "triggers:delete")
    assert valid["id"] not in db.snapshot()["trigger_definitions"]
    assert "bad" in db.snapshot()["trigger_definitions"]
    assert "bad" in db.snapshot()["trigger_occurrences"]
    db.commit(lambda state: state.__setitem__("trigger_occurrences", ["top-level evidence"]))
    await _route(env, "triggers:occurrences")
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    assert "top-level evidence" in query.edit_message_text.await_args.args[0]


@pytest.mark.anyio("asyncio")
async def test_runtime_target_slot_and_bound_effect_are_authored_in_bot(tmp_path):
    env = _setup(tmp_path)
    config, db, context, query, _, country, decision = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Select target")
    await _route(env, "triggers:source")
    await _choose(env, "source_country", country)
    await _choose(env, "source_decision", decision["id"])
    await _route(env, "triggers:action:resolution")
    await _type(env, "title", "Target | Ціль")
    await _type(env, "description", "Choose a country | Оберіть країну")
    await _route(env, "triggers:stage:add:choice")
    await _route(env, "triggers:slots:add:1")
    await _route(env, "triggers:option:0:yes")
    await _route(env, "triggers:bound:start")
    await _route(env, f"triggers:bound:binding:s:{selector_token('t1')}")
    await _route(env, f"triggers:bound:resource:s:{selector_token('money')}")
    await _route(env, "triggers:bound:op:add")
    await apply_trigger_input(context, db, "7", env[4])
    await _route(env, "triggers:save")
    action = next(iter(db.snapshot()["trigger_definitions"].values()))["action"]
    assert action["target_slots"][0]["bindings"] == ["t1"]
    assert action["stages"][0]["options"][0]["effects"] == [
        {"type": "add_resource", "target": {"binding": "t1"}, "resource": "money", "value": 7}]
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    occurrence = next(iter(db.snapshot()["trigger_occurrences"].values()))
    assert occurrence["status"] == "dispatched"
    db.register_player(11)
    db.add_player_country(11, country)
    player_query = SimpleNamespace(from_user=SimpleNamespace(id=11),
                                   message=SimpleNamespace(chat_id=11, message_id=1),
                                   edit_message_text=AsyncMock(), answer=AsyncMock())
    resolution_id = occurrence["resolution_id"]
    await handle_resolution_actions(player_query, ["v", resolution_id], context, config, db)
    target_button = next(item for item in _callbacks(player_query) if item.startswith("r:x:"))
    await handle_resolution_actions(player_query, target_button.split(":")[1:], context, config, db)
    chosen_target = next(item for item in _callbacks(player_query) if item.endswith(":" + selector_token("Germany")))
    await handle_resolution_actions(player_query, chosen_target.split(":")[1:], context, config, db)
    proposal = next(item for item in _callbacks(player_query) if item.startswith("r:o:") and ":yes:" in item)
    await handle_resolution_actions(player_query, proposal.split(":")[1:], context, config, db)
    confirm = next(item for item in _callbacks(player_query) if item.startswith("r:p:") and ":yes:" in item)
    await handle_resolution_actions(player_query, confirm.split(":")[1:], context, config, db)
    assert db.snapshot()["resolutions"][resolution_id]["status"] == "resolved"
    assert db.snapshot()["countries"]["Germany"]["resources"]["money"] == 7


def test_malformed_evidence_keeps_valid_crud_safe(tmp_path):
    config, db, _, _, _, country, decision = _setup(tmp_path)
    service = TriggerService(db, config=config)
    candidate = {"name": "Valid", "enabled": True,
                 "source": {"kind": "decision_used", "country": country, "decision_id": decision["id"]},
                 "delay_moves": 1, "conditions": [],
                 "action": {"kind": "effects", "effects": [{"type": "add_resource", "target": "acting", "resource": "money", "value": 1}]}}
    valid = service.save(actor_user_id=10, candidate=candidate).definition
    db.commit(lambda state: state["trigger_occurrences"].update({"broken": "evidence"}))
    assert service.save(actor_user_id=10, candidate={**valid, "name": "Edited"}, expected_revision=1).status == "updated"
    assert service.delete(actor_user_id=10, trigger_id=valid["id"], expected_revision=2).status == "deleted"
    assert db.snapshot()["trigger_occurrences"]["broken"] == "evidence"
    db.commit(lambda state: state.__setitem__("trigger_occurrences", ["broken collection"]))
    valid = service.save(actor_user_id=10, candidate=candidate).definition
    assert service.save(actor_user_id=10, candidate={**valid, "enabled": False}, expected_revision=1).status == "updated"
    assert service.delete(actor_user_id=10, trigger_id=valid["id"], expected_revision=2).status == "occurrences_unavailable"
    assert db.snapshot()["trigger_occurrences"] == ["broken collection"]


@pytest.mark.anyio("asyncio")
async def test_all_occurrence_statuses_have_separate_readable_views(tmp_path):
    env = _setup(tmp_path)
    _, db, _, query, _, country, _ = env
    await _author_effect(env, delay=3, condition="none")
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    MoveService(db).progress(caps={}, expected_move=1)
    original = next(iter(db.snapshot()["trigger_occurrences"].values()))
    statuses = {
        "pending": None,
        "applied": {"move": 4, "effects": [{"country": country, "resource": "money", "before": 50, "after": 20}]},
        "skipped": {"move": 4, "reason": "conditions_false"},
        "failed": {"move": 4, "reason": "invalid_effects", "detail": "missing target: B"},
        "dispatched": {"move": 4, "resolution_id": "a" * 32},
    }
    records = {}
    for index, (status, result) in enumerate(statuses.items(), 1):
        occurrence = deepcopy(original)
        occurrence["id"] = f"{index:032x}"
        occurrence["context"]["source_occurrence_id"] = occurrence["id"]
        occurrence["status"] = status
        occurrence["result"] = result
        occurrence["resolution_id"] = result["resolution_id"] if status == "dispatched" else None
        records[occurrence["id"]] = occurrence
    db.commit(lambda state: state.__setitem__("trigger_occurrences", records))
    await _route(env, "triggers:occurrences")
    token_store = env[2].user_data["admin_state"]["keyboard_tokens"]["admin:triggers:occurrences"]["values"]
    for status, key in zip(statuses, records):
        token = next(token for token, value in token_store.items() if value == key)
        await _route(env, f"triggers:occurrences:select:{token}")
        shown = query.edit_message_text.await_args.args[0]
        assert f"Status: <b>{status}</b>" in shown
        assert original["source"]["use_id"] in shown
        if status == "applied":
            assert "immediate result" in shown and "50 → 20" in shown
        if status == "failed":
            assert "missing target: B" in shown
        if status == "dispatched":
            assert "Resolution" in shown and "a" * 32 in shown
    assert db.snapshot()["trigger_occurrences"] == records


def test_bilingual_help_examples_use_actual_parsers(tmp_path):
    config, db, context, *_ = _setup(tmp_path)
    manager = I18nManager(config)
    for language in ("en", "uk"):
        text = "\n".join(topic_text(manager.get_translator(language), topic) for topic in help_topics("triggers"))
        assert "N + delay" in text or "N + затримка" in text
        assert "at war with Germany" in text
        assert "add money:-30" in text and "money:20" in text
        assert all(len(topic_text(manager.get_translator(language), topic)) < 1400 for topic in help_topics("triggers"))
        assert parse_conditions("at war with Germany") == ["at war with Germany"]
        assert parse_branch_effects("add money:-30")[0]["value"] == -30
        assert _parse_resource_changes("money:20")["resources"]["money"] == 20
        sources = [normalize_source(json.loads(example)) for example in re.findall(
            r'<code>(\{"kind":.*?\})</code>', text)]
        assert {item["kind"] for item in sources} >= {
            "spirit_tick", "world_war_war_active", "world_war_changed", "opening_move",
            "resource_gain", "construction_count", "completed_trade_count"}
        assert next(item for item in sources if item["kind"] == "world_war_changed")["repeat"] == "once"
        resource_example = next(item for item in sources if item["kind"] == "resource_gain")
        assert normalize_source({**resource_example, "accumulation": "positive_requested_per_move"})[
            "accumulation"] == "positive_requested_per_move"
        assert "positive_requested_per_move" in text and "positive_applied_per_move" in text
        assert parse_conditions('tree: {"war_duration":{"country":"acting","op":">=","moves":4}}')
        assert parse_branch_effects(
            'effects: [{"type":"set_country_flag","target":"acting",'
            '"flag":"can_trade","value":true}]')[0]["value"] is True


@pytest.mark.anyio("asyncio")
async def test_admin_authors_once_transition_and_edits_without_resetting_receipt(tmp_path):
    env = _setup(tmp_path)
    config, db, context, query, _, country, _ = env
    await _route(env, "triggers:new")
    await _type(env, "name", "First World War")
    source = {"kind": "world_war_changed", "country": country, "to": 1, "repeat": "once"}
    await _type(env, "source", json.dumps(source))
    await _type(env, "effects", "add money:5")
    draft = deepcopy(context.user_data["admin_state"]["trigger_draft"])
    await _route(env, "triggers:help:editor")
    assert context.user_data["admin_state"]["trigger_draft"] == draft
    await _route(env, "triggers:editor")
    await _route(env, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    assert definition["source"] == source
    assert "once" in query.edit_message_text.await_args.args[0]
    assert WtRuleService(db, config=config).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    accepted = db.snapshot()["trigger_occurrences"]
    assert len(accepted) == 1
    assert next(iter(accepted.values()))["status"] == "applied"
    await _route(env, "triggers:edit")
    await _type(env, "effects", "add money:99")
    await _route(env, "triggers:save")
    db = Database(path=db.path, remote_mirror=None)
    assert db.snapshot()["trigger_definitions"][definition["id"]]["revision"] == 2
    assert db.snapshot()["trigger_definitions"][definition["id"]]["source"] == source
    assert WtRuleService(db, config=config).set_world_war(actor_user_id=10, expected=1, value=0) == "updated"
    assert WtRuleService(db, config=config).set_world_war(actor_user_id=10, expected=0, value=1) == "updated"
    assert db.snapshot()["trigger_occurrences"] == accepted
    assert db.snapshot()["countries"][country]["resources"]["money"] == 35


@pytest.mark.anyio("asyncio")
async def test_admin_authors_and_views_opening_source_in_existing_editor(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, country, _ = env
    await _route(env, "triggers:new")
    await _type(env, "name", "Open trade")
    await _type(env, "source", json.dumps({"kind": "opening_move", "country": country,
                                           "move": 2}))
    assert "delay_moves" not in context.user_data["admin_state"]["trigger_draft"]
    await _type(env, "effects", "add money:5")
    draft = deepcopy(context.user_data["admin_state"]["trigger_draft"])
    await _route(env, "triggers:help:editor")
    assert context.user_data["admin_state"]["trigger_draft"] == draft
    assert context.user_data["admin_state"]["help_session"]["back"] == "admin:triggers:editor"
    token = next(k for k, value in context.user_data["admin_state"]["keyboard_tokens"]["help_topics"]["values"].items() if value == "back")
    assert f"admin:help_topic:{token}" in _callbacks(query)
    await _route(env, f"help_topic:{token}")
    await _route(env, "triggers:editor")
    await _route(env, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    assert definition["source"] == {"kind": "opening_move", "country": country,
                                    "move": 2}
    assert "opening_move" in query.edit_message_text.await_args.args[0]
    MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["countries"][country]["resources"]["money"] == 35
    await _route(env, "triggers:occurrences")
    selected = next(item for item in _callbacks(query) if ":occurrences:select:" in item)
    await _route(env, selected.split("admin:", 1)[1])
    shown = query.edit_message_text.await_args.args[0]
    assert "opening_move" in shown and "Due move: 2" in shown


@pytest.mark.anyio("asyncio")
async def test_counter_preview_cutover_and_progress_in_admin_editor(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, country, _ = env
    source = {"kind": "resource_gain", "country": country, "resource": "happiness",
              "pool": "regular", "source_kinds": ["admin_resource"], "threshold": 10,
              "accumulation": "positive_applied_per_move", "repeat": "each_threshold"}
    await _route(env, "triggers:new")
    await _type(env, "name", "Happiness gain")
    await _type(env, "source", json.dumps(source))
    await _route(env, "triggers:editor")
    shown = query.edit_message_text.await_args.args[0]
    assert "positive applied" in shown and "earlier facts do not count" in shown
    assert "admin_resource" in shown
    await _type(env, "effects", "add money:1")
    await _route(env, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    shown = query.edit_message_text.await_args.args[0]
    assert "Cutover: event #" in shown and "Progress: 0 crossings" in shown
    from bot.application.admin_resources import AdminResourceService
    AdminResourceService(db).adjust_single(country=country, resource="happiness", delta=10)
    await _route(env, "triggers:detail")
    assert "Progress: 1 crossings" in query.edit_message_text.await_args.args[0]
    assert db.snapshot()["trigger_definitions"][definition["id"]]["revision"] == 1


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language,requested_label,cap_label", [
    ("en", "positive requested", "cap reduces or removes"),
    ("uk", "додатні запитані", "ліміт зменшив або повністю зрізав"),
])
async def test_requested_resource_gain_preview_help_and_save(
    tmp_path, language, requested_label, cap_label
):
    env = _setup(tmp_path, language=language)
    _, db, context, query, _, country, _ = env
    source = {"kind": "resource_gain", "country": country, "resource": "happiness",
              "pool": "regular", "source_kinds": ["admin_resource"], "threshold": 10,
              "accumulation": "positive_requested_per_move", "repeat": "each_threshold"}
    await _route(env, "triggers:new")
    await _type(env, "name", "Requested happiness")
    await _type(env, "source", json.dumps(source))
    await _route(env, "triggers:editor")
    shown = query.edit_message_text.await_args.args[0]
    assert requested_label in shown and cap_label in shown
    await _route(env, "triggers:help:editor")
    help_text = query.edit_message_text.await_args.args[0]
    assert "positive_requested_per_move" in help_text
    assert "positive_applied_per_move" in help_text
    assert len(help_text) < 4096
    await _route(env, "triggers:editor")
    await _type(env, "effects", "add money:1")
    await _route(env, "triggers:save")
    definition = next(iter(db.snapshot()["trigger_definitions"].values()))
    assert definition["source"] == normalize_source(source)


@pytest.mark.anyio("asyncio")
async def test_invalid_source_json_keeps_admin_draft(tmp_path):
    env = _setup(tmp_path)
    _, _, context, _, message, *_ = env
    await _route(env, "triggers:new")
    before = deepcopy(context.user_data["admin_state"]["trigger_draft"])
    await _type(env, "source", '{"kind":"spirit_tick","country":"France",'
                               '"spirit_id":"s","anchor":{},"first_move":0,"interval_moves":1}')
    assert context.user_data["admin_state"]["trigger_draft"] == before
    assert message.reply_text.await_args.args[0] == validation_text(context.user_data["admin_state"]["translator"], "source")


@pytest.mark.anyio("asyncio")
async def test_text_router_applies_admin_input_and_denies_lost_role(tmp_path, monkeypatch):
    from bot.telegram import player_router
    from bot.telegram.text_router import handle_text_message

    env = _setup(tmp_path)
    _, db, context, _, _, _, _ = env
    monkeypatch.setattr(player_router, "handle_text", AsyncMock(return_value=False))
    await _route(env, "triggers:new")
    await _route(env, "triggers:input:name")
    message = SimpleNamespace(text="Routed name", entities=[], caption_entities=[],
                              reply_text=AsyncMock(), from_user=SimpleNamespace(id=10))
    update = SimpleNamespace(effective_user=SimpleNamespace(id=10), message=message)
    await handle_text_message(update, context)
    assert context.user_data["admin_state"]["trigger_draft"]["name"] == "Routed name"
    await _route(env, "triggers:input:name")
    db.commit(lambda state: state["admins"].clear())
    context.application.bot_data["config"].admins.clear()
    update.effective_user.id = 10
    await handle_text_message(update, context)
    assert "awaiting_input" not in context.user_data


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_alpha_discoverable_home_and_full_trigger_authoring(tmp_path, language):
    import importlib
    main = importlib.import_module("bot.main")
    env = _setup(tmp_path, language=language)
    config, db, context, query, _, country, decision = env
    async def route(action):
        query.data = "admin:" + action
        await main.handle_callback(SimpleNamespace(callback_query=query), context)
        for call in query.edit_message_text.await_args_list:
            for row in call.kwargs.get("reply_markup").inline_keyboard:
                for button in row:
                    assert not re.search(r"<[^>]+>|&(?:lt|gt|amp|quot|#\d+);", button.text)
                    assert len(button.callback_data.encode()) <= 64
    await route("triggers")
    assert set(_callbacks(query)) == {
        "admin:triggers:definitions", "admin:triggers:new", "admin:triggers:occurrences",
        "admin:triggers:facts", "admin:triggers:initialize", "admin:triggers:help:home", "admin:panel",
    }
    assert ("Create" if language == "en" else "Створ") in query.edit_message_text.await_args.args[0]
    for action in ("definitions", "occurrences", "facts", "help:home"):
        await route("triggers:" + action)
        if action == "help:home":
            assert context.user_data["admin_state"]["help_session"]["back"] == "admin:triggers:home"
            token = next(k for k, v in context.user_data["admin_state"]["keyboard_tokens"]["help_topics"]["values"].items() if v == "back")
            await route(f"help_topic:{token}")
        else:
            assert any(callback in {"admin:triggers", "admin:triggers:home"} for callback in _callbacks(query))
        await route("triggers:home")
    definition = await _author_effect(env, condition="money >= 0")
    await route("triggers:definitions")
    selected = next(callback for callback in _callbacks(query) if ":definitions:select:" in callback)
    await route(selected.removeprefix("admin:"))
    await route("triggers:edit")
    await _type(env, "name", "Edited alpha")
    await route("triggers:save")
    assert db.snapshot()["trigger_definitions"][definition["id"]]["name"] == "Edited alpha"
    await route("triggers:toggle")
    assert db.snapshot()["trigger_definitions"][definition["id"]]["enabled"] is False
    await route("triggers:toggle")
    assert db.snapshot()["trigger_definitions"][definition["id"]]["enabled"] is True
    await route("triggers:delete")
    assert db.snapshot()["trigger_definitions"] == {}
