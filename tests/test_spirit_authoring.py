"""Shared routed selectors store stable Spirit IDs in each accepted authoring shape."""
from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import AsyncMock
from copy import deepcopy

import pytest

from bot.application.spirits import SpiritService
from bot.application.decisions import DecisionWarService
from bot.application.moves import MoveService
from bot.config import BotConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.admin_decisions import _apply_control_decision_uses
from bot.telegram.admin_primitives import render_condition, render_effects_text
from bot.telegram.admin_triggers import _new_stage


def _setup(tmp_path):
    config = BotConfig(bot_token="token", admins=[10], enable_i18n=True)
    db = Database(path=tmp_path / "state.json", remote_mirror=None)
    for name in ("A", "B"):
        db.create_country(name, {"name": name, "resources": {"money": 100},
                                 "extra_resources": {}, "disabled_resources": [],
                                 "modifiers": {}, "players": [], "deals": []})
    spirit = SpiritService(db, config=config).save(actor_user_id=10, candidate={
        "country": "A", "name": "Power & <Name>", "description": "manual",
        "active": True, "modifiers": {}}).spirit
    db.commit(lambda state: state["spirits"].update(bad={"id": "bad", "active": "maybe"}))
    context = SimpleNamespace(application=SimpleNamespace(bot_data={
        "config": config, "db": db, "i18n": I18nManager(config), "resource_emojis": {}}),
        user_data={}, bot=SimpleNamespace(edit_message_text=AsyncMock()))
    query = SimpleNamespace(from_user=SimpleNamespace(id=10),
                            message=SimpleNamespace(chat_id=1, message_id=2),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    message = SimpleNamespace(from_user=SimpleNamespace(id=10), reply_text=AsyncMock())
    return config, db, context, query, message, spirit


async def _route(env, action):
    config, db, context, query, *_ = env
    await handle_admin_actions(query, action, context, config, db)
    return [button.callback_data for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
            for button in row]


async def _pick(env, route):
    _, _, context, _, _, spirit = env
    callbacks = await _route(env, route)
    assert all(len(item.encode()) <= 64 for item in callbacks)
    assert not any("bad" in item for item in callbacks)
    session = context.user_data["admin_state"]["spirit_authoring"]["session"]
    values = context.user_data["admin_state"]["keyboard_tokens"][f"admin:spirit_pick:{session}"]["values"]
    assert list(values.values()) == [spirit["id"]]
    token = next(iter(values))
    await _route(env, f"spirit_pick:{session}:select:{token}")


@pytest.mark.anyio("asyncio")
async def test_decision_condition_and_effect_save_reload(tmp_path):
    env = _setup(tmp_path)
    _, db, context, _, message, spirit = env
    state = context.user_data.setdefault("admin_state", {})
    state.update(flow="control_decisions", country="A",
                 pending_decision={"number": 1, "name": "Use Spirit"})
    await _pick(env, "control_decisions:sp:c:active")
    await _pick(env, "control_decisions:sp:c:inactive")
    await _pick(env, "control_decisions:sp:e:activate")
    await _pick(env, "control_decisions:sp:e:deactivate")
    pending = state["pending_decision"]
    assert pending["conditions"] == [
        {"spirit": {"id": spirit["id"], "state": "active"}},
        {"spirit": {"id": spirit["id"], "state": "inactive"}}]
    assert [item["spirit_id"] for item in pending["effects"]] == [spirit["id"]] * 2
    assert "Power & <Name>" in render_condition(pending["conditions"][0],
        context.application.bot_data["i18n"].get_translator("en"), {spirit["id"]: spirit["name"]})
    assert "Деактивувати дух" in render_effects_text(pending["effects"],
        context.application.bot_data["i18n"].get_translator("uk"))
    await _apply_control_decision_uses(context, db, 1, message)
    reloaded = Database(path=db.path, remote_mirror=None)
    saved = reloaded.list_control_decisions("A")[0]
    assert saved["conditions"] == pending["conditions"]
    assert saved["effects"] == pending["effects"]


@pytest.mark.anyio("asyncio")
async def test_branch_approval_and_trigger_selectors(tmp_path):
    env = _setup(tmp_path)
    _, db, context, _, message, spirit = env
    state = context.user_data.setdefault("admin_state", {})
    state.update(flow="control_decisions", country="A", pending_decision={
        "number": 1, "name": "Branch", "player_branch": {"options": [{
            "id": "opt1", "label": {"en": "Yes", "uk": "Так"}, "effects": []},
            {"id": "opt2", "label": {"en": "No", "uk": "Ні"}, "effects": []}]},
        "approval_stages": [{"id": "stage1", "kind": "admin_approval",
                             "accept_effects": [], "decline_effects": []}]})
    await _pick(env, "control_decisions:branch:sp:opt1:deactivate")
    await _pick(env, "control_decisions:approval:sp:stage1:accept:activate")
    await _pick(env, "control_decisions:approval:sp:stage1:decline:deactivate")
    pending = state["pending_decision"]
    assert pending["player_branch"]["options"][0]["effects"][0]["spirit_id"] == spirit["id"]
    assert pending["approval_stages"][0]["accept_effects"][0]["spirit_id"] == spirit["id"]
    assert pending["approval_stages"][0]["decline_effects"][0]["spirit_id"] == spirit["id"]
    await _apply_control_decision_uses(context, db, 1, message)
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved", message.reply_text.await_args
    MoveService(db).progress(caps={}, expected_move=1)
    resolution_before = deepcopy(db.snapshot()["resolutions"])
    assert resolution_before

    decision = db.upsert_control_decision("A", {"number": 2, "name": "Source"})
    state["trigger_draft"] = {"name": "Later", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 1, "conditions": [], "action": {"kind": "effects", "effects": []}}
    await _pick(env, "triggers:sp:c:active")
    await _pick(env, "triggers:sp:e:deactivate")
    draft = state["trigger_draft"]
    assert draft["conditions"][0]["spirit"]["id"] == spirit["id"]
    assert draft["action"]["effects"][0]["spirit_id"] == spirit["id"]
    await _route(env, "triggers:save")
    reloaded = Database(path=db.path, remote_mirror=None)
    definition = next(iter(reloaded.snapshot()["trigger_definitions"].values()))
    assert definition["conditions"][0]["spirit"]["id"] == spirit["id"]
    assert definition["action"]["effects"][0]["spirit_id"] == spirit["id"]
    assert DecisionWarService(db).select_decision(country="A", number=2).status == "saved"
    MoveService(db).progress(caps={}, expected_move=2)
    occurrences_before = deepcopy(db.snapshot()["trigger_occurrences"])
    assert occurrences_before
    current = db.snapshot()["spirits"][spirit["id"]]
    SpiritService(db, config=env[0]).save(actor_user_id=10,
        candidate={**current, "name": "Renamed", "description": "Changed manual text"},
        expected_revision=current["revision"])
    assert db.snapshot()["resolutions"] == resolution_before
    assert db.snapshot()["trigger_occurrences"] == occurrences_before


@pytest.mark.anyio("asyncio")
async def test_trigger_resolution_option_and_deleted_selection(tmp_path):
    env = _setup(tmp_path)
    _, db, context, query, _, spirit = env
    state = context.user_data.setdefault("admin_state", {})
    decision = db.upsert_control_decision("A", {"number": 1, "name": "Source"})
    stage = _new_stage("choice", "A", context.application.bot_data["i18n"])
    option = stage["options"][0]
    state["trigger_draft"] = {"name": "Resolution", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision["id"]},
        "delay_moves": 1, "conditions": [], "action": {"kind": "resolution",
            "title": {"en": "Choice", "uk": "Вибір"},
            "description": {"en": "Choose", "uk": "Оберіть"},
            "stages": [stage]}}
    state["trigger_option"] = (0, option["id"])
    await _pick(env, "triggers:sp:o:deactivate")
    assert option["effects"][0]["spirit_id"] == spirit["id"]
    await _route(env, "triggers:save")
    reloaded = Database(path=db.path, remote_mirror=None)
    definition = next(iter(reloaded.snapshot()["trigger_definitions"].values()))
    assert definition["action"]["stages"][0]["options"][0]["effects"][0]["spirit_id"] == spirit["id"]

    state["pending_decision"] = {"number": 2, "name": "New"}
    state["flow"] = "control_decisions"
    state["country"] = "A"
    await _route(env, "control_decisions:sp:e:activate")
    callback = next(item for item in [button.callback_data
        for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
        for button in row] if ":select:" in item)
    db.commit(lambda current: current["spirits"].update(
        {spirit["id"]: {"id": spirit["id"], "active": "maybe"}}))
    await _route(env, callback.split("admin:", 1)[1])
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert state["pending_decision"].get("effects", []) == []


@pytest.mark.anyio("asyncio")
async def test_old_picker_and_deleted_spirit_cannot_be_selected(tmp_path):
    env = _setup(tmp_path)
    config, db, context, query, _, spirit = env
    state = context.user_data.setdefault("admin_state", {})
    state.update(flow="control_decisions", country="A",
                 pending_decision={"number": 1, "name": "Draft"})
    callbacks = await _route(env, "control_decisions:sp:c:active")
    old = next(item for item in callbacks if ":select:" in item)
    await _route(env, "control_decisions:sp:e:deactivate")
    await _route(env, old.split("admin:", 1)[1])
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert state["pending_decision"].get("conditions", []) == []
    assert state["pending_decision"].get("effects", []) == []

    current = db.snapshot()["spirits"][spirit["id"]]
    assert SpiritService(db, config=config).delete(
        actor_user_id=10, spirit_id=spirit["id"],
        expected_revision=current["revision"]).status == "deleted"
    callbacks = await _route(env, "control_decisions:sp:e:activate")
    assert not any(":select:" in item for item in callbacks)
