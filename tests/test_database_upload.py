"""SysAdmin upload transaction, recovery and delivery through real routing."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Update
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import CallbackContext

from bot.database import Database
from bot.telegram import sysadmin_database, trades
from bot.telegram.auth import is_sysadmin
from database_upload_support import (
    ACTOR, ADMIN, OPERATORS, OWNERS, expected_import, open_upload, prepare_modes,
    snapshot_bytes, snapshot_config, stored, upload, upload_env,
)
from test_private_chat_boundary import _update
from test_test_mode import main

PRIVATE = "private-upload-content-must-not-appear"


@pytest.mark.anyio
@pytest.mark.parametrize("mode,language", [("normal", "en"), ("testing", "uk"), ("showcase", "en")])
async def test_routed_import_is_complete_isolated_and_durable(upload_env, mode, language):
    env = upload_env
    prepare_modes(env)
    if mode != "normal":
        env.manager.switch(env.app, mode=mode, actor_user_id=ACTOR)
    await open_upload(env, language=language)
    before = stored(env)
    db = env.manager.active
    generation = env.manager.generation
    env.app.user_data[123]["old_draft"] = {"country": "obsolete"}
    env.app.bot_data["resource_caps"] = {"stale": True}
    # A real old-generation timer must not survive an imported empty trade ledger.
    trades.schedule_trade_timeout(CallbackContext(env.app), "obsolete", 3600)
    await upload(env)
    expected = expected_import(env.payload)
    assert db.snapshot() == expected
    assert len(expected["players"]) == 3 and set(expected["countries"]) == {"Alpha", "Beta"}
    assert env.manager.generation == generation + 1
    assert env.app.user_data[123] == {}
    assert "awaiting_input" not in env.app.user_data[ACTOR]
    assert "resource_caps" not in env.app.bot_data
    assert env.app.bot_data["db"] is env.manager.runtime.database is db
    assert env.manager.runtime.config.default_language == expected["settings"]["default_language"]
    assert env.manager.runtime.config.enable_i18n == expected["settings"]["enable_i18n"]
    assert env.app.job_queue.jobs() == ()
    for other, (snapshot, content) in before.items():
        if other != mode:
            other_db = getattr(env.manager, other)
            assert other_db.snapshot() == snapshot and other_db.path.read_bytes() == content
    translate = env.manager.runtime.i18n.get_translator(language)
    assert env.transport["send_message"].await_args.kwargs["text"] == translate(
        "sysadmin_panel", "database_upload_success")
    assert Database(path=db.path, remote_mirror=None).snapshot() == expected
    persisted = db.path.read_bytes()
    await upload(env)
    assert db.path.read_bytes() == persisted and env.manager.generation == generation + 1
    for actor in OPERATORS:
        assert is_sysadmin(actor, env.app.bot_data["config"], db)
        await env.app.process_update(_update(env.app, actor=actor, callback="sysadmin:panel"))
        await env.app.process_update(_update(env.app, actor=actor, callback="sysadmin:group:database"))
        assert "sysadmin:database_upload" in {
            button.callback_data for row in env.transport["edit_message_text"].await_args.kwargs[
                "reply_markup"].inline_keyboard for button in row}
    assert db.snapshot() == expected  # Menus create no progression or player state.


@pytest.mark.anyio
async def test_import_registration_preferences_and_application_restart(upload_env, monkeypatch):
    env = upload_env
    await open_upload(env)
    await upload(env)
    db = env.manager.active
    expected = expected_import(env.payload)
    # Imported OFF beats both bootstrap and environment password fallbacks.
    env.app.bot_data["config"].registration_password = "synthetic-fallback"
    monkeypatch.setenv("REGISTRATION_PASSWORD", "synthetic-env-fallback")
    await env.app.process_update(_update(env.app, actor=77, text="/start"))
    assert db.is_player_registered(77)
    assert db.get_registration_password() == "" and not db.get_registration_password_required()
    preferences = {11: "en", 12: "uk", 22: "uk"}
    for actor in (11, 12):
        language = preferences[actor]
        await env.app.process_update(_update(env.app, actor=actor, text="/language"))
        await env.app.process_update(_update(env.app, actor=actor, callback=f"language:set:{language}"))
        assert db.get_player_language(actor) == language
    persisted_state, persisted = db.snapshot(), db.path.read_bytes()
    restored = deepcopy(persisted_state)
    restored["players"] = expected["players"]
    assert restored == expected  # Registration/preferences cause no gameplay.
    restart_config = snapshot_config().copy(update={
        "admins": [], "sysadmins": [], "registration_password": None,
    }, deep=True)
    # An already-imported bootstrap receipt prevents startup from replacing the
    # population, preferences or recovery counter cutover with pristine state.
    restarted_db, restarted_app = await env.build(restart_config)
    await main.post_init(restarted_app)
    assert restarted_app.bot_data["database_manager"].mode == "normal"
    assert restarted_db.snapshot() == persisted_state and restarted_db.path.read_bytes() == persisted
    assert restarted_db.is_player_registered(77)
    for actor in OPERATORS:
        assert is_sysadmin(actor, restarted_app.bot_data["config"], restarted_db)
    for actor, language in preferences.items():
        assert restarted_db.get_player_language(actor) == language
        assert restarted_db.get_player_countries(actor) == OWNERS[actor]


@pytest.mark.anyio
@pytest.mark.parametrize("stage", ["get_file", "download"])
async def test_reported_telegram_timeout_retries_only_retrieval_then_imports_once(upload_env, monkeypatch, stage, caplog):
    env = upload_env
    await open_upload(env)
    sleep = AsyncMock()
    monkeypatch.setattr(sysadmin_database.asyncio, "sleep", sleep)
    replace = Mock(wraps=env.db.replace_data)
    monkeypatch.setattr(env.db, "replace_data", replace)
    if stage == "get_file":
        env.transport["get_file"].side_effect = [TimedOut(PRIVATE), env.transport["get_file"].return_value]
    else:
        env.download.side_effect = [NetworkError(PRIVATE), bytearray(env.payload)]
    await upload(env)
    replace.assert_called_once()
    assert replace.call_args.kwargs == {"event_mode": "recovery"}
    assert env.db.snapshot() == expected_import(env.payload)
    sleep.assert_awaited_once_with(0.5)
    for call in env.transport["get_file"].await_args_list:
        assert call.kwargs == {"read_timeout": 30, "connect_timeout": 10, "pool_timeout": 10}
    assert env.download.await_args.kwargs == {"read_timeout": 30, "connect_timeout": 10, "pool_timeout": 10}
    assert f"stage={stage} committed=False" in caplog.text and PRIVATE not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("language,failure", [
    ("en", "get_file"), ("uk", "download"), ("en", "bad_request"), ("en", "json"),
    ("uk", "utf8"), ("en", "object"), ("uk", "schema"), ("en", "save"),
    ("uk", "json"), ("uk", "save"),
])
async def test_precommit_failures_keep_state_generation_and_retry_session(upload_env, monkeypatch, failure, language, caplog):
    env = upload_env
    await open_upload(env, language=language)
    before, generation = stored(env), env.manager.generation
    original_save = env.db._store.save
    monkeypatch.setattr(sysadmin_database.asyncio, "sleep", AsyncMock())
    replace = Mock(wraps=env.db.replace_data)
    monkeypatch.setattr(env.db, "replace_data", replace)
    if failure in ("get_file", "bad_request"):
        env.transport["get_file"].side_effect = TimedOut(PRIVATE) if failure == "get_file" else BadRequest(PRIVATE)
    elif failure == "download":
        env.download.side_effect = TimedOut(PRIVATE)
    elif failure in ("json", "utf8", "object"):
        env.download.return_value = {"json": bytearray(b'{invalid'), "utf8": bytearray(b'\xff'),
                                     "object": bytearray(b'[]')}[failure]
    elif failure == "schema":
        payload = json.loads(env.payload)
        payload["world_war"] = PRIVATE
        env.download.return_value = bytearray(json.dumps(payload).encode())
    else:
        monkeypatch.setattr(env.db._store, "save", Mock(side_effect=OSError(PRIVATE)))
    await upload(env)
    assert stored(env) == before and env.manager.generation == generation
    assert env.app.user_data[ACTOR]["awaiting_input"]["handler"] == "database_upload"
    assert Database(path=env.db.path, remote_mirror=None).snapshot() == before["normal"][0]
    assert replace.call_count == (1 if failure in ("schema", "save") else 0)
    if failure == "get_file":
        assert env.transport["get_file"].await_count == 3
    if failure == "download":
        assert env.download.await_count == 3
    if failure == "bad_request":
        assert env.transport["get_file"].await_count == 1
    assert PRIVATE not in caplog.text
    logged_stage = ("replace" if failure in ("schema", "save") else
                    "parse" if failure in ("json", "utf8", "object") else "download")
    assert f"stage={logged_stage} committed=False" in caplog.text
    text = env.transport["send_message"].await_args.kwargs["text"]
    assert PRIVATE not in text
    translate = env.manager.runtime.i18n.get_translator(language)
    if failure in ("json", "utf8", "object"):
        assert text == translate("sysadmin_panel", "database_upload_invalid")
    else:
        stage = "replace" if failure in ("schema", "save") else "download"
        assert text == translate("sysadmin_panel", "database_upload_not_applied", stage=stage)
    # Correcting the input/storage retries the same draft without reopening it.
    env.transport["get_file"].side_effect = None
    env.download.side_effect = None
    env.download.return_value = bytearray(env.payload)
    monkeypatch.setattr(env.db._store, "save", original_save)
    attempts = replace.call_count
    await upload(env)
    assert replace.call_count == attempts + 1
    assert env.db.snapshot() == expected_import(env.payload)
    assert env.manager.generation == generation + 1
    assert "awaiting_input" not in env.app.user_data[ACTOR]
    persisted = env.db.path.read_bytes()
    await upload(env)
    assert replace.call_count == attempts + 1 and env.db.path.read_bytes() == persisted


@pytest.mark.anyio
@pytest.mark.parametrize("language,stage", [
    ("en", "cache"), ("uk", "cache"), ("en", "publication"), ("uk", "session"),
    ("en", "timers"), ("en", "response"), ("uk", "response"),
])
async def test_postcommit_failures_are_truthful_consume_upload_and_invalidate_old_sessions(upload_env, monkeypatch, stage, language, caplog):
    env = upload_env
    await open_upload(env, language=language)
    generation = env.manager.generation
    env.app.user_data[123]["draft"] = "old"
    if stage == "cache":
        monkeypatch.setattr(sysadmin_database, "_refresh_application_cache", Mock(side_effect=RuntimeError(PRIVATE)))
    elif stage == "publication":
        # Real publication failure site: presentation refresh after invalidation.
        original = env.manager.runtime.refresh_i18n
        calls = 0

        def fail_first_refresh():
            nonlocal calls
            calls += 1
            if calls == 1:
                raise RuntimeError(PRIVATE)
            original()

        monkeypatch.setattr(env.manager.runtime, "refresh_i18n", fail_first_refresh)
    elif stage == "session":
        original = env.manager.refresh_session
        calls = 0

        def fail_postcommit_session(context):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise RuntimeError(PRIVATE)
            original(context)

        monkeypatch.setattr(env.manager, "refresh_session", fail_postcommit_session)
    elif stage == "timers":
        monkeypatch.setattr(sysadmin_database, "reschedule_trade_timeouts", Mock(side_effect=RuntimeError(PRIVATE)))
    else:
        sent = env.transport["send_message"].side_effect
        calls = 0

        async def fail_first_response(*args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise TimedOut(PRIVATE)
            return await sent(*args, **kwargs)

        env.transport["send_message"].side_effect = fail_first_response
    await upload(env)
    assert env.db.snapshot() == expected_import(env.payload)
    assert Database(path=env.db.path, remote_mirror=None).snapshot() == expected_import(env.payload)
    assert env.manager.generation == generation + 1 and env.app.user_data[123] == {}
    assert "awaiting_input" not in env.app.user_data[ACTOR]
    assert f"stage={stage} committed=True" in caplog.text and PRIVATE not in caplog.text
    text = env.transport["send_message"].await_args.kwargs["text"]
    translate = env.manager.runtime.i18n.get_translator(language)
    expected_text = (translate("sysadmin_panel", "database_upload_success") if stage == "response"
                     else translate("sysadmin_panel", "database_upload_applied_warning", stage=stage))
    assert text == expected_text
    persisted = env.db.path.read_bytes()
    await upload(env)
    assert env.db.path.read_bytes() == persisted and env.manager.generation == generation + 1


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["revoked", "stale", "expired", "admin", "player", "generation"])
async def test_upload_authority_and_generation_guards_precede_download(upload_env, failure):
    env = upload_env
    await open_upload(env)
    if failure == "revoked":
        env.db.remove_sysadmin(ACTOR)
    elif failure == "expired":
        env.app.user_data[ACTOR]["sysadmin_state"]["flow"] = "other"
    elif failure in ("admin", "player"):
        actor = ADMIN if failure == "admin" else 11
        env.db.register_player(actor)
        env.app.user_data[actor].update(deepcopy(env.app.user_data[ACTOR]))
        env.actor = actor
        assert not is_sysadmin(actor, env.app.bot_data["config"], env.db)
    elif failure == "generation":
        env.manager.replaced(env.app)
    update = _update(env.app, actor=env.actor, document=True)
    if failure == "stale":
        # Use the actual decoded Telegram message with an old timestamp.
        update = update.to_dict()
        update["message"]["date"] = int((datetime.now(timezone.utc) - timedelta(seconds=20)).timestamp())
        update = Update.de_json(update, env.app.bot)
    before, generation = stored(env), env.manager.generation
    await env.app.process_update(update)
    env.transport["get_file"].assert_not_awaited()
    assert stored(env) == before and env.manager.generation == generation


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["keyboard", "transport"])
async def test_committed_import_survives_response_rendering_or_total_delivery_failure(upload_env, monkeypatch, failure, caplog):
    env = upload_env
    await open_upload(env)
    if failure == "keyboard":
        monkeypatch.setattr(sysadmin_database, "_sysadmin_panel_markup", Mock(side_effect=RuntimeError(PRIVATE)))
    else:
        env.transport["send_message"].side_effect = TimedOut(PRIVATE)
    await upload(env)
    assert env.db.snapshot() == expected_import(env.payload)
    assert "awaiting_input" not in env.app.user_data[ACTOR]
    assert "stage=response committed=True" in caplog.text and PRIVATE not in caplog.text
    if failure == "keyboard":
        assert env.transport["send_message"].await_args.kwargs["reply_markup"] is None
    else:
        assert env.transport["send_message"].await_count == 2
    persisted = env.db.path.read_bytes()
    await upload(env)
    assert env.db.path.read_bytes() == persisted
