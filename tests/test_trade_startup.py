"""F5: persisted timers restored by the composed, offline PTB startup lifecycle."""
import asyncio
from copy import deepcopy
from datetime import timedelta
import importlib
import json
import logging
from itertools import permutations
from types import SimpleNamespace
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest
from telegram import User
from telegram.ext import Application, ExtBot, JobQueue, Updater

from bot.application import TradeService
from bot.config import BotConfig
from bot.database import Database
from bot.telegram import trades
from bot.telegram.common import get_translator
from test_r2_storage import _storage
from test_test_mode import _callbacks, _query, _route

main = importlib.import_module("bot.main")
MODES = ("normal", "testing", "showcase")


def _players(db):
    for country, actor in (("A", 11), ("B", 12)):
        db.create_country(country, {"name": country, "resources": {"money": 100}})
        db.register_player(actor, name=str(actor))
        db.add_player_country(actor, country)
    db.set_player_language(11, "en")
    db.set_player_language(12, "uk")


def _pending(db, *, created=900, duration=300, trade_type="silent", white_peace=False):
    service = TradeService(db, clock=lambda: created)
    trade = service.create(from_country="A", to_country="B", offer_from={} if white_peace else {"money": 2},
                           offer_to={}, trade_type="peace" if white_peace else trade_type, timeout_seconds=duration)
    # Persist one existing signature and the exact notification recipients.
    service.set_signature(trade_id=trade.trade_id, user_id=11, signed=True, caps={})
    for actor in (11, 12):
        service.add_notification(trade.trade_id, chat_id=actor, message_id=actor + 100)
    return trade


@pytest.fixture
async def startup(tmp_path, monkeypatch):
    path = tmp_path / "database.json"
    now = [1000.0]
    scheduled, apps, errors = [], [], []
    user = User(999, "Offline bot", True, username="offline_bot")

    async def initialize(bot):
        bot._bot_user = user

    monkeypatch.setattr(ExtBot, "initialize", initialize)
    monkeypatch.setattr(ExtBot, "shutdown", AsyncMock())
    get_me, edits, sends = AsyncMock(return_value=user), AsyncMock(), AsyncMock()
    monkeypatch.setattr(ExtBot, "get_me", get_me)
    monkeypatch.setattr(ExtBot, "edit_message_text", edits)
    monkeypatch.setattr(ExtBot, "send_message", sends)
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: logging.getLogger("offline-f5"))
    monkeypatch.setattr(main, "Database", lambda **kwargs: Database(
        path=path, remote_mirror=None, **kwargs))
    monkeypatch.setattr(trades, "time", SimpleNamespace(time=lambda: now[0]))
    monkeypatch.setattr(trades, "TradeService", lambda db: TradeService(db, clock=lambda: now[0]))
    run_once = JobQueue.run_once

    def schedule(queue, callback, when, data=None, **kwargs):
        scheduled.append((callback, when, deepcopy(data)))
        return run_once(queue, callback, when, data=data, **kwargs)

    monkeypatch.setattr(JobQueue, "run_once", schedule)
    config = BotConfig(bot_token="123:test", sysadmins=[91], enable_i18n=True,
                       default_language="en", trade_timeout_seconds=300)

    async def error_handler(update, context):
        errors.append(context.error)

    async def build():
        for previous in apps:
            await main.post_stop(previous)
            if previous.running:
                await previous.stop()
            await previous.shutdown()
            await main.post_shutdown(previous)
        db, app = main.build_application(config.copy(deep=True))
        app.remove_error_handler(main.handle_application_error)
        app.add_error_handler(error_handler)
        apps.append(app)
        await app.initialize()
        assert app.post_init is main.post_init
        return db, app

    db, app = await build()
    _players(db)
    yield SimpleNamespace(db=db, app=app, build=build, now=now, scheduled=scheduled,
                          edits=edits, sends=sends, get_me=get_me)
    for app in apps:
        if app.running:
            await app.stop()
        await main.post_stop(app)
        await app.shutdown()
        await main.post_shutdown(app)
    assert errors == [], errors


def _jobs(app):
    jobs = [job for job in app.job_queue.jobs()
            if isinstance(job.data, dict) and "trade_id" in job.data]
    by_id = {job.data["trade_id"]: job for job in jobs}
    assert len(jobs) == len(by_id), "Duplicate active trade timers"
    return by_id


def _stored(manager):
    return {mode: (db.snapshot(), db.path.read_bytes()) for mode in MODES
            if (db := getattr(manager, mode)) is not None}


@pytest.mark.anyio
async def test_restart_restores_all_original_deadlines_without_state_changes(startup):
    env = startup
    expected_delays = {}
    for created, duration, kind, white_peace in ((900, 300, "silent", False), (950, 100, "standard", False),
                                    (800, 50, "peace", False), (900, 100, "silent", False),
                                    (900, 300, "peace", True)):
        trade = _pending(env.db, created=created, duration=duration, trade_type=kind, white_peace=white_peace)
        expected_delays[trade.trade_id] = max(0, trade.expires_at - env.now[0])
    completed = _pending(env.db, created=900)
    assert TradeService(env.db, clock=lambda: 950).set_signature(
        trade_id=completed.trade_id, user_id=12, signed=True, caps={}).status == "success"
    deleted = _pending(env.db)
    env.db.delete_trade(deleted.trade_id)
    expected_state, disk = env.db.snapshot(), env.db.path.read_bytes()

    db, app = await env.build()
    assert db is not env.db
    assert db.snapshot() == expected_state
    assert app.job_queue.jobs() == ()
    unrelated = app.job_queue.run_once(AsyncMock(), 3600, data={"other": True})
    env.scheduled.clear()
    await app.post_init(app)
    assert {data["trade_id"]: delay for _, delay, data in env.scheduled} == expected_delays
    assert all(callback is trades.trade_timeout_job for callback, _, _ in env.scheduled)
    assert len(_jobs(app)) == len(expected_delays)
    assert unrelated in app.job_queue.jobs() and not unrelated.removed
    assert all(job.data["database_generation"] == 0 for job in _jobs(app).values())
    assert db.snapshot() == expected_state and db.path.read_bytes() == disk
    assert completed.trade_id not in _jobs(app) and deleted.trade_id not in _jobs(app)
    env.edits.assert_not_awaited()
    env.sends.assert_not_awaited()

    old_jobs = tuple(_jobs(app).values())
    env.now[0] += 10
    env.scheduled.clear()
    await app.post_init(app)
    assert all(job.removed for job in old_jobs)
    assert {data["trade_id"]: delay for _, delay, data in env.scheduled} == {
        tid: max(0, delay - 10) for tid, delay in expected_delays.items()}
    assert len(_jobs(app)) == len(expected_delays)
    assert db.snapshot() == expected_state and db.path.read_bytes() == disk
    env.edits.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("trade_type,white_peace", [("standard", False), ("silent", False), ("peace", False), ("peace", True)])
async def test_overdue_jobs_use_existing_expiry_and_localized_notifications_once(startup, trade_type, white_peace):
    env = startup
    trade = _pending(env.db, created=800, duration=50, trade_type=trade_type, white_peace=white_peace)
    db, app = await env.build()
    before = db.snapshot()
    await app.post_init(app)
    old_job = _jobs(app)[trade.trade_id]
    assert env.scheduled[-1][1] == 0
    assert db.snapshot() == before
    await app.post_init(app)
    job = _jobs(app)[trade.trade_id]
    assert old_job.removed and len(_jobs(app)) == 1
    # Even a removed/already-dispatched callback racing a replacement can only expire once.
    await asyncio.gather(job.run(app), old_job.run(app), job.run(app))
    expected = deepcopy(before)
    expected["trades"].pop(trade.trade_id)
    assert db.snapshot() == expected
    assert Database(path=db.path, remote_mirror=None).snapshot() == expected
    calls = env.edits.await_args_list
    assert len(calls) == 2
    context = app.context_types.context(app)
    for call, actor in zip(calls, (11, 12)):
        assert call.kwargs["chat_id"] == actor
        assert call.kwargs["message_id"] == actor + 100
        assert get_translator(context, actor)("trade_notifications", "timeout_expired") in call.kwargs["text"]
    env.sends.assert_not_awaited()
    await app.post_init(app)
    assert _jobs(app) == {}
    _, restarted = await env.build()
    await restarted.post_init(restarted)
    assert _jobs(restarted) == {}
    assert env.edits.await_count == 2


@pytest.mark.anyio
async def test_future_job_does_not_expire_early_and_eventually_uses_original_deadline(startup):
    env = startup
    trade = _pending(env.db)
    db, app = await env.build()
    await app.post_init(app)
    job = _jobs(app)[trade.trade_id]
    before = db.snapshot()
    await job.run(app)
    assert db.snapshot() == before
    env.edits.assert_not_awaited()
    env.now[0] = trade.expires_at
    await job.run(app)
    assert trade.trade_id not in db.snapshot()["trades"]
    assert env.edits.await_count == 2
    await job.run(app)
    assert env.edits.await_count == 2


@pytest.mark.anyio
@pytest.mark.parametrize("white_peace", [False, True])
async def test_startup_timers_reload_and_three_mode_generations_are_isolated(startup, white_peace):
    env = startup
    env.db.upsert_trade("invalid", {})
    normal_trade = _pending(env.db, created=800, duration=50, white_peace=white_peace)
    _, app = await env.build()
    manager = app.bot_data["database_manager"]
    await app.post_init(app)
    stale_jobs = [_jobs(app)[normal_trade.trade_id]]
    # Use colliding IDs in each independently persisted sandbox.
    for mode in ("testing", "showcase"):
        manager.switch(app, mode=mode, actor_user_id=91)
        _players(manager.active)
        manager.active.upsert_trade("invalid", {"expires_at": None})
        trade = _pending(manager.active, created=800, duration=50, white_peace=white_peace)
        assert trade.trade_id == normal_trade.trade_id
        before = _stored(manager)
        trades.reschedule_trade_timeouts(app.context_types.context(app))
        assert _stored(manager) == before
        assert stale_jobs[-1].removed
        job = _jobs(app)[trade.trade_id]
        assert job.data["database_generation"] == manager.generation
        for stale in stale_jobs:
            await stale.run(app)
        assert _stored(manager) == before
        env.edits.assert_not_awaited()
        stale_jobs.append(job)

    # Authorized reload invalidates even a job for the same database and trade ID.
    manager.active.replace_data(manager.active.snapshot())
    manager.replaced(app)
    before = _stored(manager)
    trades.reschedule_trade_timeouts(app.context_types.context(app))
    for stale in stale_jobs:
        await stale.run(app)
    assert _stored(manager) == before
    env.edits.assert_not_awaited()
    for mode in ("showcase", "testing", "normal"):
        if mode != manager.mode:
            manager.switch(app, mode=mode, actor_user_id=91)
            trades.reschedule_trade_timeouts(app.context_types.context(app))
        before = _stored(manager)
        job = _jobs(app)[normal_trade.trade_id]
        assert job.data["database_generation"] == manager.generation
        await job.run(app)
        after = _stored(manager)
        for other in MODES:
            if other != mode:
                assert after[other] == before[other]
        expected = deepcopy(before[mode][0])
        expected["trades"].pop(normal_trade.trade_id)
        assert after[mode][0] == expected
        assert Database(path=manager.active.path, remote_mirror=None).snapshot() == expected
        await job.run(app)
        trades.reschedule_trade_timeouts(app.context_types.context(app))
        assert _jobs(app) == {}
    assert env.edits.await_count == 6
    assert manager.testing.remote_mirror is None and manager.showcase.remote_mirror is None


@pytest.mark.anyio
async def test_mixed_records_keep_legacy_deadlines_and_expire_only_valid_trades(startup):
    env = startup
    env.db.upsert_trade("invalid-first", {})
    overdue = _pending(env.db, created=800, duration=50)
    env.db.upsert_trade("invalid-middle", {"expires_at": "private-marker"})
    pending = _pending(env.db)
    for trade in (overdue, pending):
        record = env.db.snapshot()["trades"][trade.trade_id]
        record["created_at"] = str(trade.created_at)
        record["expires_at"] = str(trade.expires_at)
        # Legacy optional fields retain the parser's supported defaults.
        record.pop("trade_type")
        record.pop("broadcasted_at")
        env.db.upsert_trade(trade.trade_id, record)
    env.db.upsert_trade("invalid-last", [])
    disk = env.db.path.read_bytes()
    db, app = await env.build()
    before = db.snapshot()
    await app.post_init(app)
    assert {data["trade_id"]: delay for _, delay, data in env.scheduled} == {
        overdue.trade_id: 0, pending.trade_id: 200,
    }
    assert db.snapshot() == before and db.path.read_bytes() == disk
    old = _jobs(app)
    await app.post_init(app)
    jobs = _jobs(app)
    assert all(job.removed for job in old.values())
    await jobs[pending.trade_id].run(app)
    assert db.snapshot() == before
    await asyncio.gather(jobs[overdue.trade_id].run(app), old[overdue.trade_id].run(app))
    assert env.edits.await_count == 2
    env.now[0] = pending.expires_at
    await jobs[pending.trade_id].run(app)
    assert env.edits.await_count == 4
    expected = deepcopy(before)
    for trade in (overdue, pending):
        expected["trades"].pop(trade.trade_id)
    assert db.snapshot() == expected
    assert Database(path=db.path, remote_mirror=None).snapshot() == expected
    for call, actor in zip(env.edits.await_args_list, (11, 12, 11, 12)):
        assert call.kwargs["chat_id"] == actor
        assert get_translator(app.context_types.context(app), actor)(
            "trade_notifications", "timeout_expired") in call.kwargs["text"]
    _, restarted = await env.build()
    await restarted.post_init(restarted)
    assert _jobs(restarted) == {}
    assert env.edits.await_count == 4


@pytest.mark.anyio
async def test_r2_restored_malformed_trades_start_without_remote_writes(startup, monkeypatch):
    env = startup
    env.db.upsert_trade("invalid-first", {})
    pending = _pending(env.db)
    env.db.upsert_trade("invalid-last", {"expires_at": None})
    expected, payload = env.db.snapshot(), env.db.path.read_bytes()
    storage, client = _storage(monkeypatch)
    client.download_file.side_effect = lambda _bucket, _key, target: Path(target).write_bytes(payload)
    monkeypatch.setattr("bot.database.R2Storage.from_env", Mock(return_value=storage))
    monkeypatch.setattr(main, "Database", lambda **kwargs: Database(path=env.db.path, **kwargs))
    for _ in range(2):
        env.db.path.write_text('{"obsolete-local": true}')
        db, app = await env.build()
        await app.post_init(app)
        assert set(_jobs(app)) == {pending.trade_id}
        assert db.snapshot() == expected and db.path.read_bytes() == payload
        assert db.shutdown_remote(1)
    client.upload_file.assert_not_called()
    env.edits.assert_not_awaited()
    env.sends.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("error", [OSError, RuntimeError, ValueError, TypeError, OverflowError])
async def test_startup_does_not_swallow_queue_failures(startup, monkeypatch, error):
    env = startup
    env.db.upsert_trade("invalid", {})
    _pending(env.db)
    db, app = await env.build()
    before, disk = db.snapshot(), db.path.read_bytes()
    monkeypatch.setattr(JobQueue, "run_once", Mock(side_effect=error("queue failure")))
    with pytest.raises(error, match="queue failure"):
        await app.post_init(app)
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.anyio
async def test_startup_does_not_swallow_telegram_initialization_failure(startup):
    env = startup
    env.db.upsert_trade("invalid", {})
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    env.get_me.side_effect = RuntimeError("transport failure")
    with pytest.raises(RuntimeError, match="transport failure"):
        await env.app.post_init(env.app)
    assert env.db.snapshot() == before and env.db.path.read_bytes() == disk


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("origin,target", list(permutations(MODES, 2)))
async def test_routed_switches_reschedule_mixed_records_without_data_changes(
    startup, language, origin, target
):
    env = startup
    app = env.app
    manager = app.bot_data["database_manager"]
    for mode in MODES:
        if mode != manager.mode:
            manager.switch(app, mode=mode, actor_user_id=91)
        if mode != "normal":
            _players(manager.active)
        manager.active.register_player(91)
        manager.active.set_player_language(91, language)
        manager.active.upsert_trade("invalid", {})
        _pending(manager.active)
    if origin != manager.mode:
        manager.switch(app, mode=origin, actor_user_id=91)
    context = app.context_types.context(app, user_id=91, chat_id=91)
    trades.reschedule_trade_timeouts(context)
    old_job, = _jobs(app).values()
    before = _stored(manager)
    route = "test_mode" if target == "testing" else "showcase_mode"
    query = _query()
    await _route(context, query, f"sysadmin:{route}:{target}")
    confirmation = next(value for value in _callbacks(query) if ":confirm:" in value)
    await _route(context, query, confirmation)
    assert manager.mode == target and _stored(manager) == before
    job, = _jobs(app).values()
    assert old_job.removed and job.data["database_generation"] == manager.generation
    await old_job.run(app)
    assert _stored(manager) == before
    generation = manager.generation
    await _route(context, query, confirmation)
    assert manager.generation == generation and _jobs(app) == {job.data["trade_id"]: job}
    env.edits.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["testing", "showcase"])
async def test_routed_reset_removes_old_timers_and_keeps_malformed_records_in_backup(
    startup, language, mode
):
    env = startup
    app = env.app
    manager = app.bot_data["database_manager"]
    # Initialize both sandboxes so byte isolation covers all three modes.
    for target in ("testing", "showcase", "normal", mode):
        manager.switch(app, mode=target, actor_user_id=91)
    _players(manager.active)
    manager.active.register_player(91)
    manager.active.set_player_language(91, language)
    manager.active.upsert_trade("invalid", {})
    _pending(manager.active)
    context = app.context_types.context(app, user_id=91, chat_id=91)
    trades.reschedule_trade_timeouts(context)
    old_job, = _jobs(app).values()
    before = _stored(manager)
    route = "test_mode" if mode == "testing" else "showcase_mode"
    query = _query()
    await _route(context, query, f"sysadmin:{route}:reset")
    confirmation = next(value for value in _callbacks(query) if ":confirm:" in value)
    await _route(context, query, confirmation)
    assert manager.mode == mode and _jobs(app) == {} and old_job.removed
    backup, = getattr(manager, f"{mode}_backups").glob("*.json")
    assert json.loads(backup.read_text()) == before[mode][0]
    after = _stored(manager)
    assert all(after[other] == before[other] for other in MODES if other != mode)
    await old_job.run(app)
    assert _stored(manager) == after
    generation = manager.generation
    await _route(context, query, confirmation)
    assert manager.generation == generation and _jobs(app) == {}
    env.edits.assert_not_awaited()


@pytest.mark.anyio
async def test_repeated_restarts_reload_mixed_records_in_each_persisted_mode(startup):
    env = startup
    original = env.app.bot_data["database_manager"]
    for mode in MODES:
        if mode != original.mode:
            original.switch(env.app, mode=mode, actor_user_id=91)
        if mode != "normal":
            _players(original.active)
        original.active.upsert_trade("invalid", {})
        trade = _pending(original.active)
        assert trade.trade_id == "1"
    before = _stored(original)
    for _ in range(2):
        _, app = await env.build()
        manager = app.bot_data["database_manager"]
        assert manager.mode == "normal" and manager.testing is None and manager.showcase is None
        await app.post_init(app)
        for mode in MODES:
            old_job, = _jobs(app).values()
            if mode != manager.mode:
                manager.switch(app, mode=mode, actor_user_id=91)
                trades.reschedule_trade_timeouts(app.context_types.context(app))
                assert old_job.removed
                await old_job.run(app)
            assert set(_jobs(app)) == {"1"}
            assert _jobs(app)["1"].data["database_generation"] == manager.generation
            assert (manager.active.snapshot(), manager.active.path.read_bytes()) == before[mode]
            assert _stored(original) == before
        assert _stored(manager) == before
    env.edits.assert_not_awaited()
    env.sends.assert_not_awaited()


@pytest.mark.anyio
async def test_startup_without_job_queue_preserves_pending_state(startup):
    env = startup
    _pending(env.db, created=800, duration=50)
    app = env.app
    app._job_queue = None  # PTB supports building an application without this optional extra.
    before, disk = env.db.snapshot(), env.db.path.read_bytes()
    with pytest.warns(UserWarning, match="No `JobQueue` set up"):
        await app.post_init(app)
    assert env.db.snapshot() == before and env.db.path.read_bytes() == disk
    env.edits.assert_not_awaited()
    env.sends.assert_not_awaited()


@pytest.mark.anyio
@pytest.mark.parametrize("record", [
    {}, {"expires_at": None}, {"expires_at": "private-marker\ninvalid"},
    {"expires_at": float("nan")}, {"expires_at": float("inf")},
    {"expires_at": -float("inf")}, {"expires_at": "NaN"},
    {"expires_at": "Infinity"}, {"expires_at": True}, {"expires_at": False},
    {"expires_at": []}, {"expires_at": {}}, {"expires_at": 10 ** 400},
    {"expires_at": 1e308}, {"expires_at": 1e12},
    None, [], ["private-marker"], "private-marker", 42,
    {"expires_at": 1200, "offer_from": None},
    {"expires_at": 1200, "created_at": "private-marker"},
    {"expires_at": 1200, "notifications": None},
])
async def test_startup_skips_invalid_persisted_records_without_rewriting(startup, record, caplog):
    env = startup
    if isinstance(record, dict):
        record = {"trade_id": "private-marker", "from_country": "A", "to_country": "B", **record}
    env.db.upsert_trade("private-marker\ntrade-id", record)
    disk = env.db.path.read_bytes()
    for _ in range(2):
        with caplog.at_level(logging.WARNING, logger=trades.__name__):
            db, app = await env.build()
            before = db.snapshot()
            await app.post_init(app)
            await app.post_init(app)
        assert _jobs(app) == {}
        assert db.snapshot() == before and db.path.read_bytes() == disk
    warnings = [entry for entry in caplog.records if entry.name == trades.__name__]
    assert len(warnings) == 4
    assert all("Skipping" in entry.message and "unchanged" in entry.message for entry in warnings)
    assert "private-marker" not in caplog.text
    env.edits.assert_not_awaited()
    env.sends.assert_not_awaited()


@pytest.mark.anyio
async def test_valid_deadline_with_missing_required_trade_fields_is_skipped(startup):
    env = startup
    env.db.upsert_trade("invalid", {"expires_at": 1200})
    db, app = await env.build()
    before, disk = db.snapshot(), db.path.read_bytes()
    await app.post_init(app)
    assert _jobs(app) == {}
    assert db.snapshot() == before and db.path.read_bytes() == disk


@pytest.mark.anyio
async def test_missing_expiry_in_otherwise_valid_trade_starts_without_guessing(startup, caplog):
    env = startup
    trade = _pending(env.db)
    record = env.db.snapshot()["trades"][trade.trade_id]
    record.pop("expires_at")
    env.db.upsert_trade(trade.trade_id, record)
    # Preserve operator formatting as well as all persisted fields.
    env.db.path.write_text(json.dumps(env.db.snapshot(), separators=(",", ":")) + "\n\n")
    disk = env.db.path.read_bytes()
    db, app = await env.build()
    before = db.snapshot()
    with caplog.at_level(logging.WARNING, logger=trades.__name__):
        await app.post_init(app)
    assert _jobs(app) == {}
    assert db.snapshot() == before and db.path.read_bytes() == disk
    assert "Skipping" in caplog.text
    env.edits.assert_not_awaited()
    env.sends.assert_not_awaited()


@pytest.mark.parametrize("mode", ["polling", "webhook"])
def test_main_runs_shared_startup_hook_before_queue_and_shuts_down(tmp_path, monkeypatch, mode):
    path = tmp_path / "database.json"
    db = Database(path=path, remote_mirror=None)
    _players(db)
    db.upsert_trade("invalid", {})
    trade = _pending(db, created=900, duration=300)
    config = BotConfig(bot_token="123:test", enable_i18n=True)
    monkeypatch.setattr(main, "load_config", lambda _: config)
    monkeypatch.setattr(main, "Database", lambda **kwargs: Database(
        path=path, remote_mirror=None, **kwargs))
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: logging.getLogger("offline-f5-runner"))
    monkeypatch.setattr(trades, "time", SimpleNamespace(time=lambda: 1000.0))
    for name in ("PC_MODE", "USE_WEBHOOK", "WEBHOOK_URL", "PORT"):
        monkeypatch.delenv(name, raising=False)
    if mode == "webhook":
        monkeypatch.setenv("USE_WEBHOOK", "true")
        monkeypatch.setenv("WEBHOOK_URL", "https://offline.example")
    else:
        monkeypatch.setenv("PC_MODE", "true")
    user = User(999, "Offline bot", True, username="offline_bot")

    async def initialize(bot):
        bot._bot_user = user

    monkeypatch.setattr(ExtBot, "initialize", initialize)
    monkeypatch.setattr(ExtBot, "shutdown", AsyncMock())
    monkeypatch.setattr(ExtBot, "get_me", AsyncMock(return_value=user))
    captured, order = {}, []
    build = main.build_application

    def capture_build(config):
        database, application = build(config)
        captured.update(db=database, app=application, state=database.snapshot(),
                        disk=database.path.read_bytes())
        assert application.post_init is main.post_init
        assert application.post_shutdown is main.post_shutdown
        assert application.job_queue.jobs() == ()
        return database, application

    monkeypatch.setattr(main, "build_application", capture_build)

    async def start_updater(**kwargs):
        app = captured["app"]
        assert app._initialized and not app.job_queue.scheduler.running
        job, = _jobs(app).values()
        assert job.data == {"trade_id": trade.trade_id, "database_generation": 0}
        assert job.callback is trades.trade_timeout_job
        assert captured["db"].snapshot() == captured["state"]
        assert path.read_bytes() == captured["disk"]
        assert captured["db"].snapshot()["trades"][trade.trade_id]["expires_at"] == 1200
        order.append("updater")

    selected = AsyncMock(side_effect=start_updater)
    other = AsyncMock(side_effect=AssertionError("wrong startup runner"))
    monkeypatch.setattr(Updater, "start_" + mode, selected)
    monkeypatch.setattr(Updater, "start_" + ("webhook" if mode == "polling" else "polling"), other)
    run_once = JobQueue.run_once

    def schedule(queue, callback, when, data=None, **kwargs):
        assert when == 200
        order.append("schedule")
        return run_once(queue, callback, when, data=data, **kwargs)

    monkeypatch.setattr(JobQueue, "run_once", schedule)
    start, stop = Application.start, Application.stop

    async def start_and_exit(app):
        await start(app)
        assert app.job_queue.scheduler.running
        order.append("start")

    async def stopped(app):
        await stop(app)
        assert not app.job_queue.scheduler.running
        order.append("stop")

    monkeypatch.setattr(Application, "start", start_and_exit)
    monkeypatch.setattr(Application, "stop", stopped)
    shutdown = main.post_shutdown

    async def drained(app):
        assert not app.running and not app._initialized
        order.append("post_shutdown")
        await shutdown(app)

    monkeypatch.setattr(main, "post_shutdown", drained)
    loop = asyncio.new_event_loop()
    run_forever = loop.run_forever
    exit_requested = False

    def run_forever_and_exit():
        nonlocal exit_requested
        # Wait until PTB has finished run_until_complete(start), then exit its
        # serving loop deterministically without a signal or a wall-clock sleep.
        if captured["app"].running and not exit_requested:
            exit_requested = True
            loop.call_soon(loop.stop)
        run_forever()

    monkeypatch.setattr(loop, "run_forever", run_forever_and_exit)
    asyncio.set_event_loop(loop)
    try:
        main.main()
        assert loop.is_closed()
    finally:
        if not loop.is_closed():
            loop.close()
        asyncio.set_event_loop(None)
    assert order == ["schedule", "updater", "start", "stop", "post_shutdown"]
    selected.assert_awaited_once()
    other.assert_not_awaited()
    assert captured["db"].snapshot() == captured["state"]
    assert path.read_bytes() == captured["disk"]


@pytest.mark.anyio
@pytest.mark.parametrize("remaining,startup_delay", [(-150, 0), (-150, 5), (2, 5)])
async def test_job_queue_processes_overdue_trade_when_application_starts(
    startup, remaining, startup_delay
):
    env = startup
    env.db.upsert_trade("invalid", {})
    trade = _pending(env.db, created=800, duration=200 + remaining)
    db, app = await env.build()
    await app.post_init(app)
    job = _jobs(app)[trade.trade_id]
    assert env.scheduled[-1][1] == max(0, remaining)
    # Model time spent bootstrapping the updater before PTB starts the queue.
    # APScheduler's default one-second misfire grace would drop these late jobs.
    env.now[0] += startup_delay
    job.job.modify(next_run_time=job.job.trigger.run_date - timedelta(seconds=startup_delay))
    notified = asyncio.Event()

    async def edited(**kwargs):
        if env.edits.await_count == 2:
            notified.set()

    env.edits.side_effect = edited
    await app.start()
    await asyncio.wait_for(notified.wait(), timeout=2)
    assert trade.trade_id not in db.snapshot()["trades"]
    assert env.edits.await_count == 2
    await app.post_init(app)
    assert _jobs(app) == {}
    await app.stop()


@pytest.mark.anyio
@pytest.mark.parametrize("action,actor", [("reject", 12), ("withdraw", 11)])
@pytest.mark.parametrize("white_peace", [False, True])
async def test_terminal_peace_not_restored_or_expired_after_restart(startup, action, actor, white_peace):
    env = startup
    trade = _pending(env.db, trade_type="peace", white_peace=white_peace)
    await env.app.post_init(env.app)
    old_job = _jobs(env.app)[trade.trade_id]
    context = env.app.context_types.context(env.app, user_id=actor)
    query = _query()
    query.from_user.id = actor
    await trades.handle_trade_actions(query, [action, trade.trade_id], context,
                                     env.app.bot_data["config"], env.db)
    assert env.edits.await_count == 2
    expected, disk = env.db.snapshot(), env.db.path.read_bytes()
    env.now[0] = trade.expires_at + 1
    await old_job.run(env.app)
    assert env.db.snapshot() == expected and env.edits.await_count == 2
    db, restarted = await env.build()
    await restarted.post_init(restarted)
    assert _jobs(restarted) == {}
    assert db.snapshot() == expected and db.path.read_bytes() == disk
    assert env.edits.await_count == 2 and env.sends.await_count == 0
