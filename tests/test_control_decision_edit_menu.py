from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database
from bot.domain.decision_history import append_use
from bot.i18n import I18nManager
from bot.telegram.admin_router import handle_admin_actions
from bot.telegram.text_router import handle_text_message


def setup_editor(tmp_path, language="en"):
    config = BotConfig(bot_token="token", admins=[100], enable_i18n=True, default_language=language)
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    for name in ("A", "B"):
        db.create_country(name, {"resources": {"money": 100}, "players": [], "modifiers": {}})
    saved = db.upsert_control_decision("A", {
        "number": 1, "name": "Original", "description": "Unchanged description",
        "enabled": True, "max_uses": 3, "resource_changes": {"money": 2},
        "conditions": ["money >= 0"],
        "effects": [{"type": "set_resource", "target": {"fixed": "B"}, "resource": "money", "value": 7}],
        "player_branch": {"options": [{"id": "option1", "label": {"en": "One", "uk": "Один"}, "effects": []}, {"id": "option2", "label": {"en": "Two", "uk": "Два"}, "effects": []}]},
        "approval_stages": [{"id": "approve1", "kind": "admin_approval",
                             "accept_effects": [], "decline_effects": []}],
    })
    db.commit(lambda state: append_use(state, "A", saved, 1))
    context = SimpleNamespace(
        application=SimpleNamespace(bot_data={"config": config, "db": db, "i18n": I18nManager(config),
                                             "resource_emojis": {}, "resource_caps": {}}),
        user_data={"admin_state": {"flow": "control_decisions", "country": "A"}},
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )
    return db, context, saved


async def route(context, action, actor=100):
    query = SimpleNamespace(from_user=SimpleNamespace(id=actor),
                            message=SimpleNamespace(chat_id=actor, message_id=5),
                            edit_message_text=AsyncMock(), answer=AsyncMock())
    data = context.application.bot_data
    await handle_admin_actions(query, f"control_decisions:{action}", context, data["config"], data["db"])
    return query


async def text(context, value):
    message = SimpleNamespace(text=value, entities=None, caption_entities=None,
                              from_user=SimpleNamespace(id=100), reply_text=AsyncMock())
    await handle_text_message(SimpleNamespace(message=message, effective_user=message.from_user), context)
    return message


def callbacks(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    return {button.callback_data for row in markup.inline_keyboard for button in row}


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_edit_opens_optional_field_overview_and_natural_subeditor_back(tmp_path, language):
    db, context, _ = setup_editor(tmp_path, language)
    before = db.snapshot()
    query = await route(context, "edit:1")
    assert "awaiting_input" not in context.user_data
    assert "Original" in query.edit_message_text.await_args.args[0]
    assert len(query.edit_message_text.await_args.args[0]) < 4096
    destinations = callbacks(query)
    assert {f"admin:control_decisions:field:{field}" for field in ("name", "description", "uses", "enabled")} <= destinations
    assert {"admin:control_decisions:changes:editor", "admin:control_decisions:branch:list",
            "admin:control_decisions:approval:list", "admin:control_decisions:slots:list",
            "admin:control_decisions:save", "admin:control_decisions:discard"} <= destinations
    for action in ("changes:editor", "branch:list", "approval:list", "slots:list"):
        query = await route(context, action)
        assert "admin:control_decisions:edit_menu" in callbacks(query)
        assert all(len(value.encode()) <= 64 for value in callbacks(query))
        await route(context, "edit_menu")
    assert db.snapshot() == before


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(("field", "value", "key", "expected"), [
    ("name", "Renamed", "name", "Renamed"),
    ("description", "New description", "description", "New description"),
    ("description", "none", "description", ""),
    ("uses", "0", "max_uses", 0),
    ("enabled", None, "enabled", False),
])
async def test_one_field_save_preserves_every_other_primitive_identity_and_history(tmp_path, field, value, key, expected):
    db, context, saved = setup_editor(tmp_path)
    before = db.snapshot()
    await route(context, "edit:1")
    await route(context, f"field:{field}")
    if value is not None:
        await text(context, value)
    assert context.user_data["admin_state"]["stage"] == "edit_menu"
    assert "awaiting_input" not in context.user_data
    assert db.snapshot() == before
    await route(context, "save")
    loaded = Database(path=db.path, remote_mirror=None)
    result = loaded.list_control_decisions("A")[0]
    expected_definition = {**saved, key: expected, "revision": saved["revision"] + 1}
    assert result == expected_definition
    assert loaded.snapshot()["control_decision_history"] == before["control_decision_history"]
    assert "pending_decision" not in context.user_data["admin_state"]


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("exit_action", ["discard", "list", "country:back"])
async def test_back_and_cancel_never_commit_draft_or_allow_stale_save(tmp_path, exit_action):
    db, context, _ = setup_editor(tmp_path)
    before = db.snapshot()
    await route(context, "edit:1")
    await route(context, "field:name")
    await text(context, "Draft")
    await route(context, "field:description")
    await route(context, "edit_menu")  # Prompt Back keeps the draft without editing description.
    assert context.user_data["admin_state"]["pending_decision"]["name"] == "Draft"
    await route(context, exit_action)
    assert "pending_decision" not in context.user_data["admin_state"]
    assert "awaiting_input" not in context.user_data
    query = await route(context, "save")
    query.answer.assert_awaited()
    await route(context, "changes:editor")
    assert "pending_decision" not in context.user_data["admin_state"]
    assert db.snapshot() == before


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("concurrent", ["edit", "delete"])
async def test_stale_draft_save_rejected_without_recreation(tmp_path, concurrent):
    db, context, saved = setup_editor(tmp_path)
    await route(context, "edit:1")
    await route(context, "field:name")
    await text(context, "Stale")
    if concurrent == "edit":
        db.upsert_control_decision("A", {**saved, "name": "Newer"}, expected_revision=1)
    else:
        db.delete_control_decision("A", 1)
    before = db.snapshot()
    query = await route(context, "save")
    assert query.answer.await_args.kwargs["show_alert"]
    assert db.snapshot() == before
    assert context.user_data["admin_state"]["pending_decision"]["revision"] == 1


@pytest.mark.anyio("asyncio")
async def test_failed_persistence_keeps_draft_and_database(tmp_path, monkeypatch):
    db, context, _ = setup_editor(tmp_path)
    await route(context, "edit:1")
    await route(context, "field:enabled")
    before = db.snapshot()
    def fail(_):
        raise OSError("disk full")
    monkeypatch.setattr(db._store, "save", fail)
    with pytest.raises(OSError, match="disk full"):
        await route(context, "save")
    assert db.snapshot() == before
    assert context.user_data["admin_state"]["pending_decision"]["enabled"] is False
    assert Database(path=db.path, remote_mirror=None).snapshot() == before


@pytest.mark.anyio("asyncio")
async def test_creation_still_requires_name_description_changes_and_uses(tmp_path):
    db, context, _ = setup_editor(tmp_path)
    await route(context, "edit:1")
    await route(context, "discard")
    await route(context, "add")
    assert not context.user_data["admin_state"].get("decision_edit")
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_name"
    await text(context, "New")
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_description"
    await text(context, "Description")
    await route(context, "changes:done")
    assert context.user_data["awaiting_input"]["handler"] == "control_decision_uses"
    await text(context, "1")
    assert len(db.list_control_decisions("A")) == 2


@pytest.mark.anyio("asyncio")
async def test_unauthorized_editor_actions_do_not_touch_draft_or_state(tmp_path):
    db, context, _ = setup_editor(tmp_path)
    await route(context, "edit:1")
    before = db.snapshot()
    draft = deepcopy(context.user_data["admin_state"]["pending_decision"])
    for action in ("edit:1", "field:enabled", "field:name", "save", "discard"):
        await route(context, action, actor=999)
    assert db.snapshot() == before
    assert context.user_data["admin_state"]["pending_decision"] == draft


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_overview_and_help_fit_even_with_long_escaped_metadata(tmp_path, language):
    db, context, saved = setup_editor(tmp_path, language)
    db.upsert_control_decision("A", {**saved, "name": "&" * 4000, "description": "<" * 6000})
    query = await route(context, "edit:1")
    assert len(query.edit_message_text.await_args.args[0]) < 4096
    query = await route(context, "help:edit_menu")
    assert len(query.edit_message_text.await_args.args[0]) < 4096
    state = context.user_data["admin_state"]
    assert state["help_session"]["back"] == "admin:control_decisions:edit_menu"
    token = next(k for k, v in state["keyboard_tokens"]["help_topics"]["values"].items() if v == "back")
    assert f"admin:help_topic:{token}" in callbacks(query)
    from bot.telegram.admin_router import handle_admin_actions
    await handle_admin_actions(query, f"help_topic:{token}", context,
                               context.application.bot_data["config"], db)
    assert "admin:control_decisions:save" in callbacks(query)


@pytest.mark.anyio("asyncio")
@pytest.mark.parametrize(("action", "value", "key", "expected"), [
    ("changes:conditions", "none", "conditions", []),
    ("changes:exact", "none", "effects", []),
    ("branch:clear", None, "player_branch", None),
    ("approval:clear", None, "approval_stages", None),
])
async def test_subeditor_only_edit_returns_and_saves_without_metadata_prompts(tmp_path, action, value, key, expected):
    db, context, saved = setup_editor(tmp_path)
    before = db.snapshot()
    await route(context, "edit:1")
    await route(context, action)
    if value is not None:
        await text(context, value)
    query = await route(context, "changes:done" if action.startswith("changes:") else "edit_menu")
    assert "admin:control_decisions:save" in callbacks(query)
    assert "awaiting_input" not in context.user_data
    assert db.snapshot() == before
    await route(context, "save")
    result = db.list_control_decisions("A")[0]
    assert result["name"] == saved["name"] and result["description"] == saved["description"]
    assert result.get(key) == expected
    assert result["id"] == saved["id"]
    assert db.snapshot()["control_decision_history"] == before["control_decision_history"]


@pytest.mark.anyio("asyncio")
async def test_target_edit_preserves_bound_delayed_effects_and_metadata(tmp_path):
    db, context, saved = setup_editor(tmp_path)
    saved = db.upsert_control_decision("A", {
        **saved, "player_branch": None, "approval_stages": None,
        "target_slots": [{"kind": "country", "bindings": ["t1"], "min": 1, "max": 1, "allow_self": True}],
        "resolution_effects": [{"type": "add_resource", "target": {"binding": "t1"},
                                "resource": "money", "value": 1}],
    })
    await route(context, "edit:1")
    await route(context, "slots:self:0")
    await route(context, "edit_menu")
    await route(context, "save")
    result = Database(path=db.path, remote_mirror=None).list_control_decisions("A")[0]
    expected = deepcopy(saved)
    expected["target_slots"][0]["allow_self"] = False
    expected["revision"] += 1
    assert result == expected
