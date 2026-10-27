"""Exercise the composed Telegram dispatcher with offline transports and storage."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import importlib
import json
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram import Chat, Message, Update, User
from telegram.error import TelegramError
from telegram.ext import CallbackContext, ExtBot, TypeHandler

from bot.config import BotConfig
from bot.database import Database
from bot.telegram import announcements, sysadmin_logs
from bot.telegram.chat_scope import require_private_user_chat
from bot.telegram.common import get_translator, welcome_intro_text

main = importlib.import_module("bot.main")
MODES = ("normal", "testing", "showcase")
SHARED_TYPES = ("group", "supergroup", "channel")


def _update(app, *, actor=200, chat_type="private", chat_id=None,
            text=None, callback=None, document=False, field="message", is_bot=False):
    user = {"id": actor, "first_name": "Offline actor", "is_bot": is_bot}
    chat_id = chat_id if chat_id is not None else (actor if chat_type == "private" else -500)
    message = {
        "message_id": 10, "date": int((datetime.now(timezone.utc) + timedelta(seconds=5)).timestamp()),
        "chat": {"id": chat_id, "type": chat_type}, "from": user,
    }
    if text is not None:
        message["text"] = text
        if text.startswith("/"):
            message["entities"] = [{"type": "bot_command", "offset": 0,
                                    "length": len(text.split()[0])}]
    if document:
        message["document"] = {"file_id": "offline-upload", "file_unique_id": "upload",
                               "file_name": "database.json"}
    if callback is not None:
        # Callback text never provides origin identity; the message metadata does.
        message["from"] = {"id": 999, "first_name": "Bot", "is_bot": True}
        payload = {"callback_query": {"id": "offline-callback", "from": user,
                   "chat_instance": "untrusted", "data": callback, "message": message}}
    else:
        payload = {field: message}
    return Update.de_json({"update_id": 1, **payload}, app.bot)


@pytest.fixture
async def routed(tmp_path, monkeypatch):
    # Build the real application, including its registered security boundary.
    # Initialization, every transport operation, and remote persistence are fake.
    config = BotConfig(bot_token="123:test", admins=[100], sysadmins=[200],
                       enable_i18n=True, registration_password="registration-secret")
    db = Database(path=tmp_path / "database.json", remote_mirror=None,
                  default_language=config.default_language, enable_i18n=config.enable_i18n)
    monkeypatch.setattr(main, "Database", lambda **kwargs: db)
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: logging.getLogger("offline-f3"))

    async def initialize(bot):
        bot._bot_user = User(999, "Offline bot", True, username="offline_bot")

    monkeypatch.setattr(ExtBot, "initialize", initialize)
    monkeypatch.setattr(ExtBot, "shutdown", AsyncMock())
    transport = {}
    for method in ("send_message", "edit_message_text", "send_document",
                   "answer_callback_query", "get_file"):
        mock = AsyncMock()
        transport[method] = mock
        monkeypatch.setattr(ExtBot, method, mock)
    _, app = main.build_application(config)
    await app.initialize()

    async def sent_message(*args, **kwargs):
        return _update(app, actor=kwargs.get("chat_id", 200), text=kwargs.get("text", "")).message

    transport["send_message"].side_effect = sent_message
    transport["edit_message_text"].side_effect = sent_message
    transport["send_document"].side_effect = sent_message
    manager = app.bot_data["database_manager"]
    for mode in MODES:
        if manager.mode != mode:
            manager.switch(app, mode=mode, actor_user_id=200)
        current = manager.active
        current.add_admin(100)
        for actor in (11, 100, 200):
            current.register_player(actor, name=str(actor))
        current.set_registration_password("registration-secret")
        current.create_country("Sentinel", {"name": "Sentinel"})
        current.add_player_country(11, "Sentinel")
    manager.switch(app, mode="normal", actor_user_id=200)
    errors = []

    async def error_handler(update, context):
        errors.append(context.error)

    app.remove_error_handler(main.handle_application_error)
    app.add_error_handler(error_handler)
    for mock in transport.values():
        mock.reset_mock()
    env = SimpleNamespace(app=app, manager=manager, transport=transport)
    yield env
    assert errors == [], errors
    await app.shutdown()


def _reset_transport(env):
    for mock in env.transport.values():
        mock.reset_mock()


def _assert_silent(env):
    for mock in env.transport.values():
        mock.assert_not_awaited()


def _stored(env):
    return {mode: (getattr(env.manager, mode).snapshot(), getattr(env.manager, mode).path.read_bytes())
            for mode in MODES}


def _session(env, actor):
    memo = {id(getattr(env.manager, mode)): getattr(env.manager, mode) for mode in MODES}
    data = env.app.user_data.get(actor, {})
    for state in data.values():
        if isinstance(state, dict) and "translator" in state:
            translate = state["translator"]
            memo[id(translate)] = translate
    return deepcopy(dict(data), memo)


def _callbacks(env):
    markup = env.transport["edit_message_text"].await_args.kwargs["reply_markup"]
    return [button.callback_data for row in markup.inline_keyboard for button in row]


@pytest.mark.anyio
async def test_boundary_is_blocking_and_precedes_every_registered_workflow(routed):
    app = routed.app
    assert min(app.handlers) == -1
    handler, = app.handlers[-1]
    assert isinstance(handler, TypeHandler)
    assert handler.type is Update and handler.callback is require_private_user_chat
    assert handler.block
    assert len(app.handlers[0]) == 6
    # Even future handler groups must never receive an unsupported origin.
    later = AsyncMock()
    app.add_handler(TypeHandler(Update, later), group=1)
    await app.process_update(_update(app, callback="menu:main", chat_type="group"))
    later.assert_not_awaited()
    _assert_silent(routed)
    await app.process_update(_update(app, callback="menu:main"))
    later.assert_awaited_once()


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("chat_type", SHARED_TYPES)
async def test_shared_origins_cannot_route_commands_callbacks_text_or_uploads(
    routed, language, mode, chat_type
):
    env, app, manager = routed, routed.app, routed.manager
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    for actor in (11, 100, 200):
        manager.active.set_player_language(actor, language)
    # Obtain real private deletion and move confirmations, then replay them in a
    # shared chat. The guard must preserve these legitimate pending requests.
    await app.process_update(_update(app, callback="sysadmin:database_delete"))
    delete = next(value for value in _callbacks(env) if ":confirm:" in value)
    await app.process_update(_update(app, actor=100, callback="admin:next_move:1"))
    move = next(value for value in _callbacks(env) if ":confirm:" in value)
    before = _stored(env)
    generation = manager.generation
    for actor in (11, 100, 200):
        for command in ("/start", "/language", "/password registration-secret"):
            _reset_transport(env)
            await app.process_update(_update(app, actor=actor, chat_type=chat_type, text=command))
            _assert_silent(env)
        for callback in (
            "menu:main", "menu:my_country", "menu:view_countries",
            "countries:forged:spirit:0:0", "country:buy:factories", "trade:start",
            "r:forged:approve", "language:set:uk", "admin:panel", "admin:next_move:1", move,
            "sysadmin:panel", "sysadmin:database", "sysadmin:database_delete", delete,
            "sysadmin:database_upload", "sysadmin:env", "sysadmin:logs", "sysadmin:app_logs",
            "sysadmin:change_password", "sysadmin:password_required:toggle",
            "sysadmin:test_mode:testing", "sysadmin:showcase_mode:showcase",
            "sysadmin:announcement:compose", "sysadmin:assign_roles",
        ):
            original = _session(env, actor)
            _reset_transport(env)
            await app.process_update(_update(app, actor=actor, chat_type=chat_type, callback=callback))
            _assert_silent(env)
            assert _session(env, actor) == original
        # Simulate an already-open private text/import workflow. Untrusted text
        # cannot change its draft, password, environment roles, or database.
        data = app.user_data[actor]
        data["awaiting_input"] = {"flow": "sysadmin", "handler": "registration_password"}
        data["sysadmin_state"] = {"flow": "change_password"}
        original = _session(env, actor)
        _reset_transport(env)
        await app.process_update(_update(app, actor=actor, chat_type=chat_type, text="replacement-secret"))
        assert _session(env, actor) == original
        _assert_silent(env)
        data["awaiting_input"] = {"flow": "sysadmin", "handler": "database_upload"}
        data["sysadmin_state"] = {"flow": "database_upload"}
        original = _session(env, actor)
        await app.process_update(_update(app, actor=actor, chat_type=chat_type, document=True))
        assert _session(env, actor) == original
        _assert_silent(env)
    assert _stored(env) == before
    assert manager.mode == mode and manager.generation == generation


@pytest.mark.anyio
@pytest.mark.parametrize("kind", ["inline", "missing_user", "missing_chat", "mismatched_private",
                                   "bot_sender", "shared_edit", "channel_post", "empty"])
async def test_invalid_or_missing_origin_fails_closed(routed, kind):
    app = routed.app
    if kind == "empty":
        update = Update(1)
    elif kind == "inline":
        update = Update.de_json({"update_id": 1, "callback_query": {
            "id": "inline", "from": {"id": 200, "first_name": "Actor", "is_bot": False},
            "inline_message_id": "external", "chat_instance": "untrusted", "data": "sysadmin:env",
        }}, app.bot)
    elif kind in {"missing_user", "missing_chat"}:
        message = Message(10, datetime.now(timezone.utc),
                          None if kind == "missing_chat" else Chat(200, "private"),
                          from_user=None if kind == "missing_user" else User(200, "Actor", False),
                          text="/start")
        update = Update(1, message=message)
    else:
        kwargs = {"mismatched_private": {"chat_id": 100}, "bot_sender": {"is_bot": True},
                  "shared_edit": {"field": "edited_message", "chat_type": "group"},
                  "channel_post": {"field": "channel_post", "chat_type": "channel"}}[kind]
        update = _update(app, text="/start", **kwargs)
    before = _stored(routed)
    await app.process_update(update)
    _assert_silent(routed)
    assert _stored(routed) == before
    assert not app.user_data.get(200)


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
async def test_private_player_admin_sysadmin_and_sensitive_delivery(routed, tmp_path, monkeypatch, language, mode):
    env, app, manager = routed, routed.app, routed.manager
    if mode != "normal":
        manager.switch(app, mode=mode, actor_user_id=200)
    db = manager.active
    for actor in (11, 100, 200):
        db.set_player_language(actor, language)
    other_modes = {key: value for key, value in _stored(env).items() if key != mode}
    await app.process_update(_update(app, actor=11, text="/start"))
    assert env.transport["send_message"].await_args.kwargs["chat_id"] == 11
    translate = get_translator(CallbackContext(app, user_id=11), 11)
    assert env.transport["send_message"].await_args.kwargs["text"] == welcome_intro_text(translate)
    await app.process_update(_update(app, actor=11, callback="menu:my_country"))
    assert "Sentinel" in env.transport["edit_message_text"].await_args.kwargs["text"]
    await app.process_update(_update(app, actor=11, text="/language"))
    assert env.transport["send_message"].await_args.kwargs["text"] == translate("language", "prompt")
    await app.process_update(_update(app, actor=11, text="/language", field="edited_message"))
    assert env.transport["send_message"].await_args.kwargs["text"] == translate("language", "prompt")
    await app.process_update(_update(app, actor=11, callback=f"language:set:{language}"))
    assert db.get_player_language(11) == language
    await app.process_update(_update(app, actor=100, callback="admin:next_move:1"))
    move = next(value for value in _callbacks(env) if ":confirm:" in value)
    await app.process_update(_update(app, actor=100, callback=move))
    assert db.snapshot()["global_variables"]["move_number"] == 2

    _reset_transport(env)
    await app.process_update(_update(app, callback="sysadmin:database"))
    call = env.transport["send_document"].await_args.kwargs
    assert call["chat_id"] == 200
    assert call["document"].filename == ("database.json" if mode == "normal" else f"{mode}_database.json")
    assert mode.capitalize() in call["caption"]
    assert json.loads(call["document"].input_file_content) == db.snapshot()
    # Delivery failure still uses the existing snapshot fallback and recipient.
    env.transport["send_document"].side_effect = [TelegramError("offline failure"), True]
    _reset_transport(env)
    await app.process_update(_update(app, callback="sysadmin:database"))
    assert env.transport["send_document"].await_count == 2
    assert all(call.kwargs["chat_id"] == 200 for call in env.transport["send_document"].await_args_list)
    env.transport["send_document"].side_effect = None

    audit_path = tmp_path / "offline-audit.log"
    monkeypatch.setattr(sysadmin_logs, "DEFAULT_AUDIT_LOG_PATH", audit_path)
    monkeypatch.setattr(sysadmin_logs, "_read_application_logs", lambda: (tmp_path / "app.log", ["app-secret"]))
    monkeypatch.setenv("ADMIN_IDS", "100")
    monkeypatch.setenv("SYSADMIN_IDS", "200")
    for callback, expected in (("sysadmin:env", "ADMIN_IDS=100"),
                               ("sysadmin:app_logs", "app-secret"),
                               ("sysadmin:logs", "audit-secret")):
        audit_path.write_text(json.dumps({"action": "audit-secret"}) + "\n")
        _reset_transport(env)
        await app.process_update(_update(app, callback=callback))
        edited = env.transport["edit_message_text"].await_args.kwargs
        assert edited["chat_id"] == 200 and expected in edited["text"]
        env.transport["send_document"].assert_not_awaited()
    audit_path.write_text(json.dumps({"action": "audit-secret-" + "x" * 3600}) + "\n")
    monkeypatch.setattr(sysadmin_logs, "_read_application_logs", lambda: (tmp_path / "app.log", ["app-secret-" + "x" * 3600]))
    monkeypatch.setenv("PC_MODE", "environment-secret-" + "x" * 3600)
    for callback, expected in (("sysadmin:logs", "audit-secret"), ("sysadmin:app_logs", "app-secret"),
                               ("sysadmin:env", "environment-secret")):
        _reset_transport(env)
        await app.process_update(_update(app, callback=callback))
        call = env.transport["send_document"].await_args.kwargs
        assert call["chat_id"] == 200 and expected.encode() in call["document"].input_file_content

    await app.process_update(_update(app, callback="sysadmin:database_delete"))
    delete = next(value for value in _callbacks(env) if ":confirm:" in value)
    snapshot = db.snapshot()
    _reset_transport(env)
    await app.process_update(_update(app, callback=delete))
    backup = env.transport["send_document"].await_args.kwargs
    assert backup["chat_id"] == 200 and json.loads(backup["document"].input_file_content) == snapshot
    assert db.snapshot()["countries"] == {}
    assert {key: value for key, value in _stored(env).items() if key != mode} == other_modes


@pytest.mark.anyio
async def test_private_password_text_and_upload_still_work(routed):
    env, app, db = routed, routed.app, routed.manager.active
    await app.process_update(_update(app, actor=22, text="/start"))
    assert not db.is_player_registered(22)
    await app.process_update(_update(app, actor=22, text="/password registration-secret"))
    assert db.is_player_registered(22)
    await app.process_update(_update(app, actor=23, text="/password registration-secret", field="edited_message"))
    assert db.is_player_registered(23)
    await app.process_update(_update(app, callback="sysadmin:change_password"))
    await app.process_update(_update(app, text="new-private-secret"))
    assert db.get_registration_password() == "new-private-secret"
    await app.process_update(_update(app, callback="sysadmin:database_upload"))
    payload = db.snapshot()
    payload["countries"]["Sentinel"]["resources"]["money"] = 543
    env.transport["get_file"].return_value = SimpleNamespace(
        download_as_bytearray=AsyncMock(return_value=bytearray(json.dumps(payload).encode())))
    await app.process_update(_update(app, document=True))
    assert db.snapshot()["countries"]["Sentinel"]["resources"]["money"] == 543
    assert env.transport["send_message"].await_args.kwargs["chat_id"] == 200


@pytest.mark.anyio
async def test_boundary_leaves_internal_notifications_and_jobs_available(routed):
    env, app = routed, routed.app
    context = CallbackContext(app)
    await announcements._alert_sysadmins(context, "offline private notice")
    assert env.transport["send_message"].await_args.kwargs["chat_id"] == 200
    callback = AsyncMock()
    job = app.job_queue.run_once(callback, when=60, user_id=200)
    await job.run(app)
    callback.assert_awaited_once()


@pytest.mark.anyio
async def test_private_backup_delivery_failure_aborts_deletion(routed):
    env, app = routed, routed.app
    await app.process_update(_update(app, callback="sysadmin:database_delete"))
    delete = next(value for value in _callbacks(env) if ":confirm:" in value)
    before = _stored(env)
    generation = env.manager.generation
    env.transport["send_document"].side_effect = TelegramError("offline backup failure")
    await app.process_update(_update(app, callback=delete))
    assert env.transport["send_document"].await_args.kwargs["chat_id"] == 200
    assert _stored(env) == before
    assert env.manager.generation == generation
    assert "not deleted" in env.transport["edit_message_text"].await_args.kwargs["text"]


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
async def test_white_peace_private_route_and_database_isolation(routed, language, mode):
    from bot.domain.event_facts import source_refs
    from bot.telegram.trades import ensure_trade_draft

    env, app, manager = routed, routed.app, routed.manager
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    db = manager.active
    for actor in (11, 100):
        db.set_player_language(actor, language)
    db.create_country("Peer", {"name": "Peer", "resources": {"money": 77}})
    db.add_player_country(100, "Peer")
    context = CallbackContext(app, user_id=11)
    manager.refresh_session(context)
    draft = ensure_trade_draft(context, 11, "Sentinel")
    draft.update(target="Peer", type="peace")
    before = _stored(env)
    for chat_type in SHARED_TYPES:
        _reset_transport(env)
        await app.process_update(_update(app, actor=11, chat_type=chat_type, callback="trade:send"))
        _assert_silent(env)
        assert _stored(env) == before and context.user_data["trade_draft"] == draft
    await app.process_update(_update(app, actor=11, callback="trade:send"))
    record, = db.snapshot()["trades"].values()
    trade_id = record["trade_id"]
    assert record["trade_type"] == "peace" and record["offer_from"] == record["offer_to"] == {}
    assert record["signatures"] == {"Sentinel": {"11": False}, "Peer": {"100": False}}
    assert {call.kwargs["chat_id"] for call in env.transport["send_message"].await_args_list} == {11, 100}
    sent = _stored(env)
    for callback in (f"trade:sign:{trade_id}", f"trade:revoke:{trade_id}"):
        _reset_transport(env)
        await app.process_update(_update(app, actor=100, chat_type="supergroup", callback=callback))
        _assert_silent(env)
        assert _stored(env) == sent
    # A privileged non-controller has no signature authority.
    await app.process_update(_update(app, actor=200, callback=f"trade:sign:{trade_id}"))
    assert _stored(env) == sent
    for actor in (11, 100):
        await app.process_update(_update(app, actor=actor, callback=f"trade:sign:{trade_id}"))
    state = db.snapshot()
    assert not state["trades"] and list(state["completed_trades"]) == [trade_id]
    assert state["countries"] == before[mode][0]["countries"]
    assert state["event_facts"] == before[mode][0]["event_facts"]
    assert len(list(source_refs(state, kind="trade_completed"))) == 1
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
    after = _stored(env)
    for other in MODES:
        if other != mode:
            assert after[other] == before[other]


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("action,actor", [("reject", 100), ("withdraw", 11)])
@pytest.mark.parametrize("paid", [False, True])
async def test_terminal_peace_routed_authority_and_mode_isolation(routed, language, mode, action, actor, paid):
    from bot.application.trades import TradeService
    from bot.telegram.trades import broadcast_trade

    env, app, manager = routed, routed.app, routed.manager
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    db = manager.active
    for player in (11, 100):
        db.set_player_language(player, language)
    db.create_country("Peer", {"name": "Peer", "resources": {"money": 77}})
    db.add_player_country(100, "Peer")
    db.commit(lambda s: s["countries"]["Sentinel"]["resources"].update(money=50))
    trade = TradeService(db).create(actor_user_id=11, from_country="Sentinel", to_country="Peer",
                                   offer_from={"money": 3} if paid else {}, offer_to={},
                                   trade_type="peace", timeout_seconds=300)
    await broadcast_trade(CallbackContext(app, user_id=actor), trade, db.snapshot())
    before = _stored(env)
    callback = f"trade:{action}:{trade.trade_id}"
    for chat_type in SHARED_TYPES:
        _reset_transport(env)
        await app.process_update(_update(app, actor=actor, chat_type=chat_type, callback=callback))
        _assert_silent(env)
        assert _stored(env) == before
    for unauthorized in (200, 11 if actor == 100 else 100):
        await app.process_update(_update(app, actor=unauthorized, callback=callback))
        assert _stored(env) == before
    # A callback from a previous database generation cannot touch a colliding ID.
    old = _update(app, actor=actor, callback=callback)
    other_mode = next(value for value in MODES if value != mode)
    manager.switch(app, mode=other_mode, actor_user_id=200)
    manager.switch(app, mode=mode, actor_user_id=200)
    manager.changed_at = old.callback_query.message.date.timestamp() + 0.1
    await app.process_update(old)
    assert _stored(env) == before
    _reset_transport(env)
    current = _update(app, actor=actor, callback=callback)
    manager.changed_at = current.callback_query.message.date.timestamp() - 0.1
    await app.process_update(current)
    state = db.snapshot()
    assert not state["trades"] and not state["completed_trades"]
    status = "rejected" if action == "reject" else "withdrawn"
    assert state["terminated_peace_offers"][trade.trade_id]["status"] == status
    for key in ("countries", "event_facts", "wars"):
        assert state.get(key) == before[mode][0].get(key)
    edits = env.transport["edit_message_text"].await_args_list
    assert {call.kwargs["chat_id"] for call in edits} == {11, 100}
    for call in edits:
        assert call.kwargs["reply_markup"] is None
        assert get_translator(CallbackContext(app), call.kwargs["chat_id"])(
            "trade_notifications", status) in call.kwargs["text"]
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
    after = _stored(env)
    assert all(after[other] == before[other] for other in MODES if other != mode)
    await app.process_update(_update(app, actor=actor, callback=callback))
    assert _stored(env) == after and env.transport["edit_message_text"].await_count == 2


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", MODES)
async def test_effective_limits_private_routed_read_only_and_mode_isolation(routed, language, mode):
    from telegram_html_assertions import assert_telegram_html
    env, app, manager = routed, routed.app, routed.manager
    # Each mode has distinct policy and balances. No live files or mirrors exist.
    for index, target in enumerate(MODES):
        if manager.mode != target:
            manager.switch(app, mode=target, actor_user_id=200)
        db = manager.active
        db.set_player_language(11, language)
        db.create_country("Foreign", {"resources": {"money": 123456789},
                                      "resource_caps": {"money": {"max": 87654321}}})
        db.commit(lambda state: state["countries"]["Sentinel"].update(
            resources={"divisions": 50, "steel": 60 + index, "money": 1000 + index,
                       "factories": index + 1, "military_factories": 0, "shipyards": 0},
            disabled_resources=["military_factories"],
            cap_exempt={"divisions": 20, "ships": 0},
            description="**Long country** " + "🧭 <cell> & " * 400,
            resource_caps={"divisions": {"max": 80}, "factories": {"max": index + 1}}))
        db.set_resource_cap("divisions", {"max": 90, "per_resource": {"steel": 1}})
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    before = _stored(env)
    translate = get_translator(CallbackContext(app, user_id=11), 11)
    _reset_transport(env)
    await app.process_update(_update(app, actor=11, callback="menu:my_country"))
    first_next = next(value for value in _callbacks(env) if ":page:" in value)
    pages = []
    while True:
        call = env.transport["edit_message_text"].await_args.kwargs
        assert call["chat_id"] == 11
        pages.append(assert_telegram_html(call["text"], limit=3500))
        buttons = [button for row in call["reply_markup"].inline_keyboard for button in row]
        assert all(len(button.callback_data.encode()) <= 64 for button in buttons)
        forward = next((button.callback_data for button in buttons
                        if ":page:" in button.callback_data
                        and button.text == translate("admin_list_navigation", "next")), None)
        if forward is None:
            break
        await app.process_update(_update(app, actor=11, callback=forward))
    visible = "".join(pages)
    assert len(pages) > 1
    assert translate("country", "limits_heading") in visible
    assert translate("country", "limits_range", minimum=translate("country", "limits_unbounded"),
                     maximum=60 + MODES.index(mode)) in visible
    assert translate("country", "limits_pools", exempt=20, total=70) in visible
    assert translate("country", "limits_regular_headroom", value=10 + MODES.index(mode)) in visible
    assert translate("country_purchase", "heading") in visible
    assert translate("country_purchase", "disabled") in visible
    assert translate("country_purchase", "cap_reached", current=MODES.index(mode) + 1,
                     maximum=MODES.index(mode) + 1) in visible
    assert translate("country_purchase", "available") in visible
    assert [b.callback_data.rsplit(":", 1)[-1] for b in buttons if ":buy:" in b.callback_data] == ["shipyards"]
    assert "123456789" not in visible and "87654321" not in visible
    assert _stored(env) == before  # Includes all facts, receipts and all three files.

    # Even privileged nonowners cannot use the private token. Shared ingress
    # cannot expose the owner's page, and a mode round-trip invalidates it.
    for actor, chat_type in ((100, "private"), (200, "private"), (11, "supergroup")):
        _reset_transport(env)
        await app.process_update(_update(app, actor=actor, chat_type=chat_type, callback=first_next))
        env.transport["edit_message_text"].assert_not_awaited()
        assert _stored(env) == before
    other = next(value for value in MODES if value != mode)
    manager.switch(app, mode=other, actor_user_id=200)
    manager.switch(app, mode=mode, actor_user_id=200)
    _reset_transport(env)
    await app.process_update(_update(app, actor=11, callback=first_next))
    env.transport["edit_message_text"].assert_not_awaited()
    assert _stored(env) == before


@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('mode', MODES)
async def test_building_purchase_routed_live_authority_and_mode_isolation(routed, language, mode):
    env, app, manager = routed, routed.app, routed.manager
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    db = manager.active
    db.set_player_language(11, language)
    db.commit(lambda s: s['countries']['Sentinel']['resources'].update(money=1000, factories=0))
    db.set_resource_cap('factories', {'max': 1})
    await app.process_update(_update(app, actor=11, callback='menu:my_country'))
    buy = next(value for value in _callbacks(env) if value.endswith(':buy:factories'))
    before = _stored(env)
    for actor, chat_type in ((100, 'private'), (200, 'private'), (11, 'group')):
        _reset_transport(env)
        await app.process_update(_update(app, actor=actor, chat_type=chat_type, callback=buy))
        env.transport['edit_message_text'].assert_not_awaited()
        assert _stored(env) == before
    await app.process_update(_update(app, actor=11, callback=buy))
    after = _stored(env)
    state = db.snapshot()
    assert state['countries']['Sentinel']['resources']['money'] == 800
    assert state['countries']['Sentinel']['resources']['factories'] == 1
    assert len(state['event_facts']) - len(before[mode][0]['event_facts']) == 3
    assert Database(path=db.path, remote_mirror=None).snapshot() == state
    assert not any(value.endswith(':buy:factories') for value in _callbacks(env))
    assert {m: value for m, value in after.items() if m != mode} == {
        m: value for m, value in before.items() if m != mode}
    # A still-live old button is informational only: the current cap rejects it.
    await app.process_update(_update(app, actor=11, callback=buy))
    assert _stored(env) == after
    answer = env.transport['answer_callback_query'].await_args.kwargs
    assert answer['show_alert'] is True
    translate = get_translator(CallbackContext(app, user_id=11), 11)
    assert answer['text'] == translate('country_purchase', 'purchase_capped')
    other = next(m for m in MODES if m != mode)
    manager.switch(app, mode=other, actor_user_id=200)
    manager.switch(app, mode=mode, actor_user_id=200)
    _reset_transport(env)
    await app.process_update(_update(app, actor=11, callback=buy))
    env.transport['edit_message_text'].assert_not_awaited()
    assert _stored(env) == after


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize('language', ['en', 'uk'])
@pytest.mark.parametrize('mode', MODES)
async def test_modifier_breakdown_routed_selection_privacy_pagination_and_mode_isolation(routed, language, mode):
    from telegram_html_assertions import assert_telegram_html
    env, app, manager = routed, routed.app, routed.manager
    for index, target in enumerate(MODES):
        if manager.mode != target:
            manager.switch(app, mode=target, actor_user_id=200)
        db = manager.active
        db.set_player_language(11, language)
        db.set_player_language(100, language)
        db.create_country('Other owned', {'resources': {'happiness': 50},
                                        'modifiers': {'factory_production': 9}})
        db.add_player_country(11, 'Other owned')
        db.create_country('Hidden foreign', {'resources': {'oil': 987654321}})
        db.commit(lambda state: state['countries']['Sentinel'].update(
            resources={'happiness': 100, 'money': 500}, modifiers={'factory_production': index + 1}))
        db.upsert_campaign_modifier({'id': 'copy', 'name': 'Core copy', 'enabled': True,
            'target_mode': 'one', 'target_countries': ['Sentinel'], 'modifier_key': 'factory_production',
            'multiplier': 2, 'conditions': ['happiness == 100']})
        db.upsert_campaign_modifier({'id': 'unmet', 'name': 'Unmet guard', 'enabled': True,
            'target_mode': 'one', 'target_countries': ['Sentinel'], 'modifier_key': 'factory_production',
            'multiplier': 2, 'conditions': ['Hidden foreign.oil > 999999999']})
        for number in range(20):
            db.upsert_campaign_modifier({'id': f'long-{number:02}', 'name': f'Factor {number} <&> 😀 ' + 'x' * 130,
                'enabled': True, 'target_mode': 'one', 'target_countries': ['Sentinel'],
                'modifier_key': 'factory_production', 'multiplier': 1, 'conditions': []})
    if manager.mode != mode:
        manager.switch(app, mode=mode, actor_user_id=200)
    before = _stored(env)
    translate = get_translator(CallbackContext(app, user_id=11), 11)

    async def collect(actor, next_marker):
        pages = []
        while True:
            call = env.transport['edit_message_text'].await_args.kwargs
            pages.append(assert_telegram_html(call['text'], limit=3500))
            buttons = [b for row in call['reply_markup'].inline_keyboard for b in row]
            assert all(len(b.callback_data.encode()) <= 64 for b in buttons)
            forward = next((b.callback_data for b in buttons if next_marker in b.callback_data
                            and b.text == translate('admin_list_navigation', 'next')), None)
            if forward is None:
                return '\n'.join(pages)
            await app.process_update(_update(app, actor=actor, callback=forward))
            assert len(pages) < 100

    await app.process_update(_update(app, actor=11, callback='menu:my_country'))
    markup = env.transport['edit_message_text'].await_args.kwargs['reply_markup']
    selected = next(b.callback_data for row in markup.inline_keyboard for b in row if b.text == 'Sentinel')
    await app.process_update(_update(app, actor=11, callback=selected))
    stale_player_page = next(value for value in _callbacks(env) if ':page:' in value)
    visible = await collect(11, ':page:')
    assert translate('modifier_breakdown', 'heading') in visible
    assert translate('modifier_breakdown', 'base', value=MODES.index(mode) + 1) in visible
    assert translate('modifier_breakdown', 'core_duplicate') in visible
    assert translate('modifier_breakdown', 'conditions') in visible
    for value in ('987654321', '999999999', 'Hidden foreign.oil'):
        assert value not in visible
    assert 'Factor 19 <&> 😀' in visible
    assert _stored(env) == before
    for actor, chat_type in ((100, 'private'), (200, 'private'), (11, 'supergroup')):
        _reset_transport(env)
        await app.process_update(_update(app, actor=actor, chat_type=chat_type, callback=stale_player_page))
        env.transport['edit_message_text'].assert_not_awaited()

    await app.process_update(_update(app, actor=100, callback='admin:modifiers'))
    state = app.user_data[100]['admin_state']
    token = next(token for token, name in state['keyboard_tokens']['admin:modifiers:country']['values'].items()
                 if name == 'Sentinel')
    await app.process_update(_update(app, actor=100, callback=f'admin:modifiers:country:select:{token}'))
    assert 'admin:modifiers:breakdown:0' in _callbacks(env)
    await app.process_update(_update(app, actor=100, callback='admin:modifiers:breakdown:0'))
    assert translate('modifier_breakdown', 'heading') in env.transport['edit_message_text'].await_args.kwargs['text']
    stale_admin_page = next(value for value in _callbacks(env) if ':breakdown:' in value)
    visible = await collect(100, ':breakdown:')
    assert 'Factor 19 <&> 😀' in visible
    assert '987654321' not in visible and '999999999' not in visible
    await app.process_update(_update(app, actor=100, callback='admin:modifiers:modifier:back'))
    assert any(':modifier:select:' in value for value in _callbacks(env))
    assert _stored(env) == before
    await app.process_update(_update(app, actor=11, callback='admin:modifiers:breakdown:0'))
    assert translate('modifier_breakdown', 'heading') not in env.transport['edit_message_text'].await_args.kwargs['text']
    manager.active.remove_admin(100)
    await app.process_update(_update(app, actor=100, callback=stale_admin_page))
    assert translate('modifier_breakdown', 'heading') not in env.transport['edit_message_text'].await_args.kwargs['text']
    manager.active.add_admin(100)
    before = _stored(env)
    other = next(value for value in MODES if value != mode)
    manager.switch(app, mode=other, actor_user_id=200)
    manager.switch(app, mode=mode, actor_user_id=200)
    for actor, callback in ((11, stale_player_page), (100, stale_admin_page)):
        _reset_transport(env)
        await app.process_update(_update(app, actor=actor, callback=callback))
        env.transport['edit_message_text'].assert_not_awaited()
    assert _stored(env) == before
