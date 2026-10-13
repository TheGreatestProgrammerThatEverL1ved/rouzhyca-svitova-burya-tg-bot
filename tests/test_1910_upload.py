"""P1: complete tracked 1910 imports through the composed offline PTB dispatcher."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import Update, User
from telegram.error import BadRequest, NetworkError, TimedOut
from telegram.ext import CallbackContext, ExtBot

from bot.config import BotConfig
from bot.database import Database
from bot.telegram import sysadmin_database, trades
from bot.telegram.auth import is_sysadmin
from scripts.build_1910_players import ASSIGNMENTS, DESTINATION, INITIAL_OPERATORS, ROOT
from telegram_html_assertions import assert_telegram_html
from test_private_chat_boundary import _update
from test_test_mode import main

ACTOR = INITIAL_OPERATORS[0]
PRIVATE = "private-upload-content-must-not-appear"
MODES = ("normal", "testing", "showcase")


@pytest.fixture
async def upload_env(tmp_path, monkeypatch):
    # Compose actual accepted config, router, runtime manager, i18n and JobQueue.
    # No role fallback can accidentally prove the imported operators' access.
    raw = json.loads((ROOT / "config.json").read_text())
    raw.update(bot_token="123:offline", admins=[], sysadmins=[], registration_password=None,
               seed_players=[])
    config = BotConfig.parse_obj(raw)
    path = tmp_path / "database.json"
    discovery = Mock(side_effect=AssertionError("Remote discovery forbidden"))
    monkeypatch.setattr("bot.database.R2Storage.from_env", discovery)
    for key in ("ADMIN_IDS", "SYSADMIN_IDS"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setattr(main, "Database", lambda **kwargs: Database(
        path=path, remote_mirror=None, **kwargs))
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: logging.getLogger("offline-p1"))

    async def initialize(bot):
        bot._bot_user = User(999, "Offline bot", True, username="offline_bot")

    monkeypatch.setattr(ExtBot, "initialize", initialize)
    monkeypatch.setattr(ExtBot, "shutdown", AsyncMock())
    monkeypatch.setattr(ExtBot, "get_me", AsyncMock(return_value=User(
        999, "Offline bot", True, username="offline_bot")))
    transport = {}
    for method in ("send_message", "edit_message_text", "send_document",
                   "answer_callback_query", "get_file"):
        transport[method] = AsyncMock()
        monkeypatch.setattr(ExtBot, method, transport[method])
    apps, errors = [], []

    async def build():
        db, app = main.build_application(config.copy(deep=True))
        apps.append(app)
        await app.initialize()
        app.remove_error_handler(main.handle_application_error)

        async def on_error(update, context):
            errors.append(context.error)

        app.add_error_handler(on_error)
        return db, app

    db, app = await build()

    async def sent_message(*args, **kwargs):
        text = kwargs.get("text", "")
        assert_telegram_html(text, limit=4096)
        markup = kwargs.get("reply_markup")
        if markup:
            for row in markup.inline_keyboard:
                for button in row:
                    assert len(button.callback_data.encode()) <= 64
        return _update(app, actor=kwargs.get("chat_id", ACTOR), text=text).message

    for method in ("send_message", "edit_message_text", "send_document"):
        transport[method].side_effect = sent_message
    db.add_sysadmin(ACTOR)
    manager = app.bot_data["database_manager"]
    # Both sandboxes exist before upload; each has a distinct persisted sentinel.
    for index, mode in enumerate(("testing", "showcase"), start=1):
        manager.switch(app, mode=mode, actor_user_id=ACTOR)
        manager.active.set_registration_password(f"sandbox-{index}")
    manager.switch(app, mode="normal", actor_user_id=ACTOR)
    env = SimpleNamespace(db=db, app=app, manager=manager, transport=transport, build=build,
                          errors=errors)
    yield env
    for application in apps:
        await application.shutdown()
    assert errors == [], errors
    discovery.assert_not_called()


def _expected_import():
    expected = json.loads(DESTINATION.read_bytes())
    # Specify the fresh snapshot's recovery delta independently of the production
    # mutator, so replayed facts/rewards or unrelated state changes fail equality.
    expected["event_fact_coverage"] = {
        "status": "incomplete_before_cutover", "cutover_move": 1, "cutover_sequence": 0,
    }
    for progress in expected["trigger_counter_progress"].values():
        progress["event_coverage"] = "incomplete_before_cutover"
    return expected


def _stored(env):
    return {mode: (getattr(env.manager, mode).snapshot(), getattr(env.manager, mode).path.read_bytes())
            for mode in MODES}


async def _open(env, *, language="en"):
    # Set the uploading operator's language only in the temporary old snapshot.
    env.manager.active.register_player(ACTOR)
    env.manager.active.set_player_language(ACTOR, language)
    await env.app.process_update(_update(env.app, actor=ACTOR, callback="sysadmin:database_upload"))
    assert env.app.user_data[ACTOR]["awaiting_input"]["handler"] == "database_upload"
    env.download = AsyncMock(return_value=bytearray(DESTINATION.read_bytes()))
    env.transport["get_file"].return_value = SimpleNamespace(download_as_bytearray=env.download)
    for mock in env.transport.values():
        mock.reset_mock()


async def _upload(env):
    await env.app.process_update(_update(env.app, actor=ACTOR, document=True))


@pytest.mark.anyio
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_actual_snapshot_routed_import_is_complete_isolated_and_durable(upload_env, mode, language):
    env = upload_env
    if mode != "normal":
        env.manager.switch(env.app, mode=mode, actor_user_id=ACTOR)
    await _open(env, language=language)
    before = _stored(env)
    db = env.manager.active
    generation = env.manager.generation
    env.app.user_data[123]["old_draft"] = {"country": "obsolete"}
    env.app.bot_data["resource_caps"] = {"stale": True}
    # A real old-generation timer must not survive an imported empty trade ledger.
    trades.schedule_trade_timeout(CallbackContext(env.app), "obsolete", 3600)
    await _upload(env)
    expected = _expected_import()
    assert db.snapshot() == expected
    assert len(expected["players"]) == 33 and len(expected["countries"]) == 18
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
    await _upload(env)
    assert db.path.read_bytes() == persisted and env.manager.generation == generation + 1
    for actor in INITIAL_OPERATORS:
        assert is_sysadmin(actor, env.app.bot_data["config"], db)
        await env.app.process_update(_update(env.app, actor=actor, callback="sysadmin:panel"))
        assert "sysadmin:database_upload" in {
            button.callback_data for row in env.transport["edit_message_text"].await_args.kwargs[
                "reply_markup"].inline_keyboard for button in row}
    assert db.snapshot() == expected  # Menus create no progression or player state.


@pytest.mark.anyio
async def test_import_registration_languages_country_access_and_real_restart(upload_env, monkeypatch):
    env = upload_env
    await _open(env)
    await _upload(env)
    db = env.manager.active
    expected = _expected_import()
    # Even bootstrap/env fallback passwords cannot override the imported OFF toggle.
    env.app.bot_data["config"].registration_password = "synthetic-fallback"
    monkeypatch.setenv("REGISTRATION_PASSWORD", "synthetic-env-fallback")
    await env.app.process_update(_update(env.app, actor=123, text="/start"))
    assert db.is_player_registered(123)
    assert db.get_registration_password() == "" and not db.get_registration_password_required()
    for language in ("en", "uk"):
        for country, roster in ASSIGNMENTS.items():
            for actor in roster:
                await env.app.process_update(_update(env.app, actor=actor, text="/language"))
                await env.app.process_update(_update(env.app, actor=actor, callback=f"language:set:{language}"))
                assert db.get_player_language(actor) == language
                await env.app.process_update(_update(env.app, actor=actor, callback="menu:my_country"))
                text = env.transport["edit_message_text"].await_args.kwargs["text"]
                label = env.manager.runtime.i18n.translate("countries", country, language=language, default=country)
                assert f"<b>{label}</b>" in text
                assert {flow["country"] for flow in env.app.user_data[actor]["player_country_flows"].values()} == {country}
    en_actor = next(iter(ASSIGNMENTS.values()))[0]
    await env.app.process_update(_update(env.app, actor=en_actor, callback="language:set:en"))
    persisted_state, persisted = db.snapshot(), db.path.read_bytes()
    # All gameplay fields still match the fresh recovered snapshot.
    restored = deepcopy(persisted_state)
    restored["players"] = expected["players"]
    assert restored == expected
    restarted_db, restarted_app = await env.build()
    await main.post_init(restarted_app)
    assert restarted_app.bot_data["database_manager"].mode == "normal"
    assert restarted_db.snapshot() == persisted_state and restarted_db.path.read_bytes() == persisted
    for actor in INITIAL_OPERATORS:
        assert is_sysadmin(actor, restarted_app.bot_data["config"], restarted_db)
    for roster in ASSIGNMENTS.values():
        for actor in roster:
            assert restarted_db.get_player_language(actor) == ("en" if actor == en_actor else "uk")


@pytest.mark.anyio
@pytest.mark.parametrize("stage", ["get_file", "download"])
async def test_reported_telegram_timeout_retries_only_retrieval_then_imports_once(upload_env, monkeypatch, stage, caplog):
    env = upload_env
    await _open(env)
    sleep = AsyncMock()
    monkeypatch.setattr(sysadmin_database.asyncio, "sleep", sleep)
    replace = Mock(wraps=env.db.replace_data)
    monkeypatch.setattr(env.db, "replace_data", replace)
    if stage == "get_file":
        env.transport["get_file"].side_effect = [TimedOut(PRIVATE), env.transport["get_file"].return_value]
    else:
        env.download.side_effect = [NetworkError(PRIVATE), bytearray(DESTINATION.read_bytes())]
    await _upload(env)
    replace.assert_called_once()
    assert replace.call_args.kwargs == {"event_mode": "recovery"}
    assert env.db.snapshot() == _expected_import()
    sleep.assert_awaited_once_with(0.5)
    for call in env.transport["get_file"].await_args_list:
        assert call.kwargs == {"read_timeout": 30, "connect_timeout": 10, "pool_timeout": 10}
    assert env.download.await_args.kwargs == {"read_timeout": 30, "connect_timeout": 10, "pool_timeout": 10}
    assert f"stage={stage} committed=False" in caplog.text and PRIVATE not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["get_file", "download", "bad_request", "json", "utf8", "object", "schema", "save"])
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_precommit_failures_keep_state_generation_and_retry_session(upload_env, monkeypatch, failure, language, caplog):
    env = upload_env
    await _open(env, language=language)
    before, generation = _stored(env), env.manager.generation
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
        payload = json.loads(DESTINATION.read_bytes())
        payload["world_war"] = PRIVATE
        env.download.return_value = bytearray(json.dumps(payload).encode())
    else:
        monkeypatch.setattr(env.db._store, "save", Mock(side_effect=OSError(PRIVATE)))
    await _upload(env)
    assert _stored(env) == before and env.manager.generation == generation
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
    text = env.transport["send_message"].await_args.kwargs["text"]
    assert PRIVATE not in text
    translate = env.manager.runtime.i18n.get_translator(language)
    if failure in ("json", "utf8", "object"):
        assert text == translate("sysadmin_panel", "database_upload_invalid")
    else:
        stage = "replace" if failure in ("schema", "save") else "download"
        assert text == translate("sysadmin_panel", "database_upload_not_applied", stage=stage)


@pytest.mark.anyio
@pytest.mark.parametrize("stage", ["cache", "publication", "session", "timers", "response"])
@pytest.mark.parametrize("language", ["en", "uk"])
async def test_postcommit_failures_are_truthful_consume_upload_and_invalidate_old_sessions(upload_env, monkeypatch, stage, language, caplog):
    env = upload_env
    await _open(env, language=language)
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
    await _upload(env)
    assert env.db.snapshot() == _expected_import()
    assert Database(path=env.db.path, remote_mirror=None).snapshot() == _expected_import()
    assert env.manager.generation == generation + 1 and env.app.user_data[123] == {}
    assert "awaiting_input" not in env.app.user_data[ACTOR]
    assert f"stage={stage} committed=True" in caplog.text and PRIVATE not in caplog.text
    text = env.transport["send_message"].await_args.kwargs["text"]
    translate = env.manager.runtime.i18n.get_translator(language)
    expected_text = (translate("sysadmin_panel", "database_upload_success") if stage == "response"
                     else translate("sysadmin_panel", "database_upload_applied_warning", stage=stage))
    assert text == expected_text
    persisted = env.db.path.read_bytes()
    await _upload(env)
    assert env.db.path.read_bytes() == persisted and env.manager.generation == generation + 1


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["revoked", "stale", "expired"])
async def test_upload_authority_and_generation_guards_precede_download(upload_env, failure):
    env = upload_env
    await _open(env)
    if failure == "revoked":
        env.db.remove_sysadmin(ACTOR)
    elif failure == "expired":
        env.app.user_data[ACTOR]["sysadmin_state"]["flow"] = "other"
    update = _update(env.app, actor=ACTOR, document=True)
    if failure == "stale":
        # Use the actual decoded Telegram message with an old timestamp.
        update = update.to_dict()
        update["message"]["date"] = int((datetime.now(timezone.utc) - timedelta(seconds=20)).timestamp())
        update = Update.de_json(update, env.app.bot)
    before, generation = _stored(env), env.manager.generation
    await env.app.process_update(update)
    env.transport["get_file"].assert_not_awaited()
    assert _stored(env) == before and env.manager.generation == generation


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["keyboard", "transport"])
async def test_committed_import_survives_response_rendering_or_total_delivery_failure(upload_env, monkeypatch, failure, caplog):
    env = upload_env
    await _open(env)
    if failure == "keyboard":
        monkeypatch.setattr(sysadmin_database, "_sysadmin_panel_markup", Mock(side_effect=RuntimeError(PRIVATE)))
    else:
        env.transport["send_message"].side_effect = TimedOut(PRIVATE)
    await _upload(env)
    assert env.db.snapshot() == _expected_import()
    assert "awaiting_input" not in env.app.user_data[ACTOR]
    assert "stage=response committed=True" in caplog.text and PRIVATE not in caplog.text
    if failure == "keyboard":
        assert env.transport["send_message"].await_args.kwargs["reply_markup"] is None
    else:
        assert env.transport["send_message"].await_count == 2
    persisted = env.db.path.read_bytes()
    await _upload(env)
    assert env.db.path.read_bytes() == persisted
