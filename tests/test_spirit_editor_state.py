"""Saved activation and unsaved metadata remain independent in the Admin editor."""
from copy import deepcopy
from itertools import permutations
from unittest.mock import Mock

import pytest

from bot.application.spirits import SpiritService
from bot.database import Database
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram.admin_router import handle_admin_actions
from test_admin_spirits import _setup, _route, _input, _choose_country, _callbacks

pytestmark = [pytest.mark.core, pytest.mark.anyio("asyncio")]
MODES = ("normal", "testing", "showcase")


def _mode_env(tmp_path, language, mode):
    config, normal, context, query, message = _setup(tmp_path, language)
    normal.add_sysadmin(20)
    runtime = RuntimeConfig(config, normal, context.application.bot_data["i18n"])
    runtime.initialise()
    manager = RuntimeDatabaseManager(normal, config, runtime)
    context.application.user_data = {10: context.user_data}
    context.application.bot_data.update(database_manager=manager, runtime_config=runtime)
    if mode != "normal":
        manager.switch(context.application, actor_user_id=20, mode=mode)
        manager.active.create_country("A & B", {**normal.snapshot()["countries"]["A & B"], "players": []})
    db = manager.active
    db.set_default_language(language)
    runtime.refresh_i18n()
    return (config, db, context, query, message), manager


async def _open_saved(env, active=True):
    config, db, context, _, _ = env
    saved = SpiritService(db, config=config).save(actor_user_id=10, candidate={
        "country": "A & B", "name": "Saved <name>", "description": "Saved description",
        "manual_action": {"en": "Saved manual", "uk": "Збережена дія"},
        "active": active, "modifiers": {"factory_production": 2}}).spirit
    await _choose_country(env)
    await _route(env, "spirits:list")
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == saved["id"])
    await _route(env, f"spirits:list:select:{token}")
    return saved


async def _edit_all(env):
    await _input(env, "name", "Draft <name>")
    await _input(env, "description", "Draft <description> & more")
    await _input(env, "manual_action", "uk: Чернетка <дія>\nen: Draft <manual>")
    await _route(env, "spirits:modifier:0")
    # The first supported key is factory_production.
    await _input(env, "modifier", "3")
    await _route(env, "spirits:editor")
    return deepcopy(env[2].user_data["admin_state"]["spirit_draft"])


def _text(env):
    return env[3].edit_message_text.await_args.args[0]


def _tr(env, key, **kwargs):
    return env[2].user_data["admin_state"]["translator"]("spirits", key, **kwargs)


def _saved_state(env, active, revision):
    assert _tr(env, "saved_state", active=_tr(env, "active" if active else "inactive"),
               revision=revision) in _text(env)
    assert _tr(env, "activation_hint") in _text(env)
    assert len(_text(env)) <= 4096
    assert all(len(value.encode()) <= 64 for value in _callbacks(env[3]))


def _assert_draft(env, expected):
    draft = env[2].user_data["admin_state"]["spirit_draft"]
    for field in ("name", "description", "manual_action", "modifiers"):
        assert draft.get(field) == expected.get(field)


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("initial_active", [True, False])
async def test_immediate_state_keeps_every_draft_field_until_save(tmp_path, language, mode, initial_active):
    env, manager = _mode_env(tmp_path, language, mode)
    config, db, context, query, _ = env
    untouched = manager.normal.path.read_bytes() if mode != "normal" else None
    saved = await _open_saved(env, initial_active)
    _saved_state(env, initial_active, 1)
    assert _tr(env, "draft_clean") in _text(env)
    draft = await _edit_all(env)
    for key in ("name", "description", "manual_action", "modifiers"):
        assert _tr(env, key) + _tr(env, "unsaved_marker") in _text(env)
    assert _tr(env, "save_hint") in _text(env)
    assert _tr(env, "save") in [b.text for row in query.edit_message_text.await_args.kwargs[
        "reply_markup"].inline_keyboard for b in row]
    stale_save = next(value for value in _callbacks(query) if ":save:" in value)
    # Two transitions plus an already-set request preserve every field and revision rules.
    for active, revision, feedback in ((not initial_active, 2, "activation_applied"),
                                      (initial_active, 3, "activation_applied"),
                                      (initial_active, 3, "activation_unchanged")):
        await _route(env, f"spirits:state:{int(active)}")
        current = db.snapshot()["spirits"][saved["id"]]
        assert current == {**saved, "active": active, "revision": revision}
        assert Database(path=db.path, remote_mirror=None).snapshot()["spirits"][saved["id"]] == current
        _assert_draft(env, draft)
        _saved_state(env, active, revision)
        assert _tr(env, feedback) in _text(env)
        assert resolve_effective_modifiers(db.snapshot(), "A & B")["factory_production"] == (2 if active else 1)
        assert context.user_data["admin_state"]["spirit_draft"]["revision"] == revision
    before = db.snapshot()
    await handle_admin_actions(query, stale_save.removeprefix("admin:"), context, config, db)
    assert query.answer.await_args.kwargs["show_alert"] is True
    assert db.snapshot() == before
    await _route(env, "spirits:save")
    current = db.snapshot()["spirits"][saved["id"]]
    assert current == {**draft, "active": initial_active, "revision": 4}
    assert _tr(env, "updated") in _text(env)
    assert _tr(env, "draft_clean") in _text(env)
    assert _tr(env, "unsaved_marker") not in _text(env)
    assert Database(path=db.path, remote_mirror=None).snapshot()["spirits"][saved["id"]] == current
    if untouched is not None:
        assert manager.normal.path.read_bytes() == untouched


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_back_cancel_help_keep_draft_and_reopen_discards_only_draft(tmp_path, language):
    env = _setup(tmp_path, language)
    _, db, context, query, _ = env
    saved = await _open_saved(env)
    draft = await _edit_all(env)
    await _route(env, "spirits:state:0")
    before, disk = db.snapshot(), db.path.read_bytes()
    for action in ("spirits:input:name", "spirits:description:0", "spirits:help:editor",
                   "spirits:modifiers", "spirits:modifier:0"):
        await _route(env, action)
        # Modifier input has distinct Back (modifiers) and Cancel (editor) routes.
        callbacks = _callbacks(query)
        if action.endswith("modifier:0"):
            assert len(callbacks) == 2
            assert ":modifiers:" in callbacks[0] and ":editor:" in callbacks[1]
        await handle_admin_actions(query, callbacks[-1].removeprefix("admin:"), context, env[0], db)
        _assert_draft(env, draft)
        assert "awaiting_input" not in context.user_data
        assert db.snapshot() == before and db.path.read_bytes() == disk
    await _route(env, "spirits:list")
    _assert_draft(env, draft)
    values = context.user_data["admin_state"]["keyboard_tokens"]["admin:spirits:list"]["values"]
    token = next(token for token, value in values.items() if value == saved["id"])
    await _route(env, f"spirits:list:select:{token}")
    _assert_draft(env, saved)
    _saved_state(env, False, 2)
    assert _tr(env, "draft_clean") in _text(env)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    await _route(env, "panel")
    assert "spirit_draft" not in context.user_data["admin_state"]


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("operation", ["save", "state:0", "state:1"])
async def test_stale_draft_shows_current_saved_activation_without_rebasing(tmp_path, language, mode, operation):
    env, _ = _mode_env(tmp_path, language, mode)
    config, db, context, _, _ = env
    saved = await _open_saved(env)
    draft = await _edit_all(env)
    SpiritService(db, config=config).set_active(actor_user_id=10, spirit_id=saved["id"],
                                                active=False, expected_revision=1)
    before, disk = db.snapshot(), db.path.read_bytes()
    await _route(env, "spirits:editor")
    _saved_state(env, False, 2)
    assert _tr(env, "stale_revision") in _text(env)
    assert any(":state:1:" in callback for callback in _callbacks(env[3]))
    await _route(env, "spirits:" + operation)
    _saved_state(env, False, 2)
    assert _tr(env, "stale_revision") in _text(env)
    assert context.user_data["admin_state"]["spirit_draft"] == draft
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("operation", ["save", "state:0"])
async def test_lost_admin_rejects_write_and_keeps_draft(tmp_path, language, mode, operation):
    env, _ = _mode_env(tmp_path, language, mode)
    config, db, context, _, _ = env
    await _open_saved(env)
    draft = await _edit_all(env)
    config.admins = []
    before, disk = db.snapshot(), db.path.read_bytes()
    nonce = context.user_data["admin_state"]["spirit_editor_nonce"]
    await handle_admin_actions(env[3], f"spirits:{operation}:{nonce}", context, config, db)
    assert "reply_markup" not in env[3].edit_message_text.await_args.kwargs
    assert context.user_data["admin_state"]["spirit_draft"] == draft
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("operation", ["save", "state:0", "state:1"])
async def test_write_failure_keeps_saved_state_draft_and_nonce_then_retry(tmp_path, monkeypatch, language, mode, operation):
    env, _ = _mode_env(tmp_path, language, mode)
    _, db, context, _, _ = env
    saved = await _open_saved(env, active=operation != "state:1")
    draft = await _edit_all(env)
    state = context.user_data["admin_state"]
    nonce = state["spirit_editor_nonce"]
    before, disk = db.snapshot(), db.path.read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(db._store, "save", Mock(side_effect=OSError("disk unavailable")))
        with pytest.raises(OSError, match="disk unavailable"):
            await _route(env, "spirits:" + operation)
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert Database(path=db.path, remote_mirror=None).snapshot() == before
    assert state["spirit_draft"] == draft and state["spirit_editor_nonce"] == nonce
    await _route(env, "spirits:editor")
    _saved_state(env, saved["active"], 1)
    await _route(env, "spirits:" + operation)
    current = db.snapshot()["spirits"][saved["id"]]
    assert current["revision"] == 2
    if operation.startswith("state:"):
        assert current == {**saved, "active": operation == "state:1", "revision": 2}
        _assert_draft(env, draft)
    else:
        assert current == {**draft, "revision": 2}
    assert Database(path=db.path, remote_mirror=None).snapshot()["spirits"][saved["id"]] == current


@pytest.mark.parametrize("language", ["en", "uk"])
async def test_new_spirit_manual_clear_and_missing_saved_state_are_explicit(tmp_path, language):
    env = _setup(tmp_path, language)
    config, db, context, _, _ = env
    await _choose_country(env)
    await _route(env, "spirits:new")
    assert _tr(env, "new_state", active=_tr(env, "active")) in _text(env)
    assert _tr(env, "create_hint") in _text(env)
    assert not any(":state:" in value for value in _callbacks(env[3]))
    await _input(env, "name", "New Spirit")
    await _input(env, "manual_action", "uk: Дія\nen: Action")
    await _route(env, "spirits:save")
    saved = next(iter(db.snapshot()["spirits"].values()))
    _saved_state(env, True, 1)
    await _input(env, "manual_action", "clear")
    await _route(env, "spirits:state:0")
    assert _tr(env, "manual_action") + _tr(env, "unsaved_marker") in _text(env)
    assert "manual_action" in db.snapshot()["spirits"][saved["id"]]
    await _route(env, "spirits:save")
    assert "manual_action" not in db.snapshot()["spirits"][saved["id"]]
    SpiritService(db, config=config).delete(actor_user_id=10, spirit_id=saved["id"], expected_revision=3)
    await _route(env, "spirits:editor")
    assert _tr(env, "saved_unavailable") in _text(env)
    assert not any(":state:" in value for value in _callbacks(env[3]))
    before = db.snapshot()
    await _route(env, "spirits:save")
    assert db.snapshot() == before


@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("origin,target", list(permutations(MODES, 2)))
async def test_mode_switch_discards_draft_and_rejects_old_activation_and_save(tmp_path, language, origin, target):
    env, manager = _mode_env(tmp_path, language, origin)
    _, db, context, query, _ = env
    await _open_saved(env)
    await _edit_all(env)
    await _route(env, "spirits:state:0")
    old = [value for value in _callbacks(query) if ":state:" in value or ":save:" in value]
    # Sandbox switching requires current sandbox SysAdmin authority.
    db.add_sysadmin(20)
    before, disk = db.snapshot(), db.path.read_bytes()
    manager.switch(context.application, actor_user_id=20, mode=target)
    active = manager.active
    assert "admin_state" not in context.user_data
    target_before, target_disk = active.snapshot(), active.path.read_bytes()
    for callback in old:
        await handle_admin_actions(query, callback.removeprefix("admin:"), context, env[0], active)
        assert query.answer.await_args.kwargs["show_alert"] is True
        assert "spirit_draft" not in context.user_data["admin_state"]
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert active.snapshot() == target_before and active.path.read_bytes() == target_disk
