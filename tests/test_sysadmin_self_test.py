import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
import threading
from unittest.mock import AsyncMock

import pytest

from bot import database as database_module
from bot import persistence as persistence_module
from bot.config import BotConfig
from bot.database import Database
from bot.diagnostics import (
    DEFAULT_GAME_SIMULATION_FIXTURE,
    MoveSimulationTiming,
    SimulationInvariantError,
    SimulationReport,
)
from bot.i18n import I18nManager
from bot.main import handle_callback
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager
from bot.telegram import sysadmin_self_test


R2_ENVIRONMENT = {
    "R2_ACCOUNT_ID": "phase5-production-account",
    "R2_ACCESS_KEY_ID": "phase5-production-access-key",
    "R2_SECRET_ACCESS_KEY": "phase5-production-secret-key",
    "R2_BUCKET": "phase5-production-bucket",
    "R2_ENDPOINT_URL": "https://production-r2.invalid",
    "R2_REGION": "auto",
    "R2_PREFIX": "live/game",
}


async def _joined_test_thread(function, /, *args, **kwargs):
    result = []
    errors = []

    def invoke() -> None:
        try:
            result.append(function(*args, **kwargs))
        except BaseException as error:
            errors.append(error)

    worker = threading.Thread(target=invoke)
    worker.start()
    while worker.is_alive():
        await asyncio.sleep(0)
    worker.join()
    if errors:
        raise errors[0]
    return result[0]


@pytest.fixture(autouse=True)
def joined_test_thread(monkeypatch: pytest.MonkeyPatch) -> None:
    # The managed test sandbox suppresses default-executor wakeups. This keeps a
    # real worker-thread boundary while joining it before the test loop closes.
    monkeypatch.setattr(sysadmin_self_test.asyncio, "to_thread", _joined_test_thread)


def _report() -> SimulationReport:
    return SimulationReport(
        scenario_countries=25,
        scenario_players=50,
        moves_simulated=3,
        total_duration_ns=150_000_000,
        initialization_load_ns=3_000_000,
        telegram_routing_ns=80_000_000,
        admin_operation_ns=15_000_000,
        purchase_ns=8_000_000,
        deal_purchase_ns=5_000_000,
        trade_ns=20_000_000,
        persistence_reload_ns=2_000_000,
        persistence_save_ns=10_000_000,
        move_timings=(
            MoveSimulationTiming(1, 10_000_000, 1, 0, 20, 25),
            MoveSimulationTiming(2, 11_000_000, 0, 0, 20, 25),
            MoveSimulationTiming(3, 12_000_000, 0, 0, 20, 25),
        ),
        operation_counts={
            "local_database_saves": 19,
            "remote_uploads": 0,
            "remote_downloads": 0,
        },
        fixture_sha256="f" * 64,
        final_state_sha256=(
            "5bdf89ad4da6fd2cc3f1f2115f23550f90a3de1ebfe9cc91f23469f9395ed1e0"
        ),
        stable_projection={},
        phase7_projection={
            "stages": [{}] * 9,
            "wt_threshold_receipts": {key: {} for key in ("25", "50", "75", "100")},
            "long_war_penalty_receipts": {"4": [], "5": []},
        },
    )


class _ManagedApplication:
    def __init__(self, bot_data):
        self.bot_data = bot_data
        self.created_tasks: list[asyncio.Task] = []

    def create_task(self, coroutine, *, name=None):
        task = asyncio.create_task(coroutine, name=name)
        self.created_tasks.append(task)
        return task


def _context(config: BotConfig, db: Database):
    manager = I18nManager(config)
    runtime_config = object()
    return SimpleNamespace(
        application=_ManagedApplication(
            {
                "config": config,
                "db": db,
                "i18n": manager,
                "runtime_config": runtime_config,
            }
        ),
        user_data={},
        bot=SimpleNamespace(),
    )


def _query(user_id: int, data: str):
    return SimpleNamespace(
        data=data,
        from_user=SimpleNamespace(id=user_id, full_name=str(user_id), username=None),
        message=SimpleNamespace(chat_id=user_id, message_id=10),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


async def _dispatch(context, query) -> None:
    await handle_callback(SimpleNamespace(callback_query=query), context)


async def _await_controlled_task(task):
    while not task.done():
        await asyncio.sleep(0)
    return await task


async def _await_guard_clear(context) -> None:
    while sysadmin_self_test._SELF_TEST_TASK_KEY in context.application.bot_data:
        await asyncio.sleep(0)


@pytest.mark.anyio
async def test_self_test_requires_confirmation_before_starting(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = BotConfig(bot_token="123:test", sysadmins=[200])
    db = Database(path=tmp_path / "live.json", remote_mirror=None)
    db.add_sysadmin(200)
    context = _context(config, db)
    worker_calls = 0

    def forbidden_worker():
        nonlocal worker_calls
        worker_calls += 1
        raise AssertionError("confirmation screen must not run the worker")

    monkeypatch.setattr(sysadmin_self_test, "_run_self_test_worker", forbidden_worker)
    query = _query(200, "sysadmin:self_test")

    await _dispatch(context, query)

    assert worker_calls == 0
    text = query.edit_message_text.await_args.args[0]
    assert "25-country / 50-player" in text
    assert "active game database" in text
    assert "Cloudflare R2" in text
    assert "CPU" in text
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    assert [
        button.callback_data
        for row in markup.inline_keyboard
        for button in row
    ] == ["sysadmin:self_test:confirm", "sysadmin:panel"]


@pytest.mark.anyio
@pytest.mark.parametrize("configured_admin", [False, True])
@pytest.mark.parametrize(
    "callback_data",
    ["sysadmin:self_test", "sysadmin:self_test:confirm"],
)
async def test_player_and_ordinary_admin_cannot_invoke_self_test(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured_admin: bool,
    callback_data: str,
) -> None:
    user_id = 100
    config = BotConfig(
        bot_token="123:test",
        admins=[user_id] if configured_admin else [],
    )
    db = Database(path=tmp_path / "live.json", remote_mirror=None)
    if configured_admin:
        db.add_admin(user_id)
    context = _context(config, db)
    worker_calls = 0

    def forbidden_worker():
        nonlocal worker_calls
        worker_calls += 1
        return _report()

    monkeypatch.setattr(sysadmin_self_test, "_run_self_test_worker", forbidden_worker)
    query = _query(user_id, callback_data)

    await _dispatch(context, query)

    assert worker_calls == 0
    assert "administrator" in query.edit_message_text.await_args.args[0]
    assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data


@pytest.mark.anyio
async def test_running_message_reserves_guard_and_failure_cleans_it(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = BotConfig(bot_token="123:test", sysadmins=[200, 201])
    db = Database(path=tmp_path / "live.json", remote_mirror=None)
    db.add_sysadmin(200)
    db.add_sysadmin(201)
    context = _context(config, db)
    running_edit_started = asyncio.Event()
    fail_running_edit = asyncio.Event()
    worker_calls = 0

    def forbidden_worker():
        nonlocal worker_calls
        worker_calls += 1
        return _report()

    async def controlled_running_edit(*_args, **_kwargs) -> None:
        running_edit_started.set()
        await fail_running_edit.wait()
        raise RuntimeError("controlled running-message failure")

    monkeypatch.setattr(sysadmin_self_test, "_run_self_test_worker", forbidden_worker)
    first_query = _query(200, "sysadmin:self_test:confirm")
    first_query.edit_message_text.side_effect = controlled_running_edit
    first_handler = asyncio.create_task(_dispatch(context, first_query))

    await running_edit_started.wait()
    assert (
        context.application.bot_data[sysadmin_self_test._SELF_TEST_TASK_KEY]
        is sysadmin_self_test._SELF_TEST_STARTING
    )

    duplicate_query = _query(201, "sysadmin:self_test:confirm")
    await _dispatch(context, duplicate_query)
    assert "already running" in duplicate_query.answer.await_args_list[-1].args[0]
    assert worker_calls == 0

    fail_running_edit.set()
    with pytest.raises(RuntimeError, match="controlled running-message failure"):
        await first_handler

    assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data
    assert context.application.created_tasks == []
    assert worker_calls == 0


@pytest.mark.parametrize("worker_fails", [False, True])
def test_self_test_worker_owns_fixture_and_cleans_temporary_directory(
    monkeypatch: pytest.MonkeyPatch,
    worker_fails: bool,
) -> None:
    captured: dict[str, Path] = {}
    expected_report = _report()

    def fake_simulation(fixture_path, work_directory):
        captured["fixture"] = Path(fixture_path)
        captured["work_directory"] = Path(work_directory)
        assert captured["work_directory"].is_dir()
        if worker_fails:
            raise SimulationInvariantError("Controlled cleanup failure")
        return expected_report

    monkeypatch.setattr(sysadmin_self_test, "run_game_simulation", fake_simulation)

    if worker_fails:
        with pytest.raises(SimulationInvariantError, match="Controlled cleanup failure"):
            sysadmin_self_test._run_self_test_worker()
    else:
        assert sysadmin_self_test._run_self_test_worker() is expected_report
    assert captured["fixture"] == DEFAULT_GAME_SIMULATION_FIXTURE
    assert not captured["work_directory"].exists()


@pytest.mark.anyio
async def test_callback_returns_while_worker_runs_and_other_updates_remain_responsive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = BotConfig(bot_token="123:test", sysadmins=[200, 201])
    db = Database(path=tmp_path / "live.json", remote_mirror=None)
    db.add_sysadmin(200)
    db.add_sysadmin(201)
    context = _context(config, db)
    main_thread = threading.get_ident()
    started = threading.Event()
    release = threading.Event()
    worker_threads: list[int] = []

    def controlled_worker():
        worker_threads.append(threading.get_ident())
        started.set()
        assert release.wait(timeout=2)
        return _report()

    monkeypatch.setattr(sysadmin_self_test, "_run_self_test_worker", controlled_worker)
    first_query = _query(200, "sysadmin:self_test:confirm")
    first_handler = asyncio.create_task(_dispatch(context, first_query))
    lifecycle_task = None
    try:
        await _await_controlled_task(first_handler)
        while not started.is_set():
            await asyncio.sleep(0)

        assert first_handler.done()
        lifecycle_task = context.application.bot_data[
            sysadmin_self_test._SELF_TEST_TASK_KEY
        ]
        assert not lifecycle_task.done()
        assert context.application.created_tasks == [lifecycle_task]
        assert "is running" in first_query.edit_message_text.await_args.args[0]
        assert len(worker_threads) == 1
        assert worker_threads[0] != main_thread

        ordinary_query = _query(100, "menu:main")
        ordinary_handler = asyncio.create_task(_dispatch(context, ordinary_query))
        await _await_controlled_task(ordinary_handler)
        ordinary_query.edit_message_text.assert_awaited_once()
        assert ordinary_query.edit_message_text.await_args.kwargs["reply_markup"]

        duplicate_query = _query(201, "sysadmin:self_test:confirm")
        await _dispatch(context, duplicate_query)
        assert len(worker_threads) == 1
        busy_answer = duplicate_query.answer.await_args_list[-1]
        assert busy_answer.kwargs["show_alert"] is True
        assert "already running" in busy_answer.args[0]
    finally:
        release.set()
        if lifecycle_task is not None:
            await _await_controlled_task(lifecycle_task)

    assert "PASS" in first_query.edit_message_text.await_args.args[0]
    await _await_guard_clear(context)

    rerun_query = _query(200, "sysadmin:self_test:confirm")
    rerun_handler = asyncio.create_task(_dispatch(context, rerun_query))
    await _await_controlled_task(rerun_handler)
    rerun_lifecycle = context.application.bot_data[
        sysadmin_self_test._SELF_TEST_TASK_KEY
    ]
    await _await_controlled_task(rerun_lifecycle)
    assert len(worker_threads) == 2
    assert "PASS" in rerun_query.edit_message_text.await_args.args[0]
    await _await_guard_clear(context)


@pytest.mark.anyio
@pytest.mark.parametrize("worker_fails_after_timeout", [False, True])
async def test_timeout_keeps_guard_until_the_actual_worker_finishes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    worker_fails_after_timeout: bool,
) -> None:
    config = BotConfig(bot_token="123:test", sysadmins=[200, 201])
    db = Database(path=tmp_path / "live.json", remote_mirror=None)
    db.add_sysadmin(200)
    db.add_sysadmin(201)
    context = _context(config, db)
    started = threading.Event()
    release = threading.Event()
    calls = 0

    def blocked_worker():
        nonlocal calls
        calls += 1
        started.set()
        assert release.wait(timeout=2)
        if worker_fails_after_timeout:
            raise RuntimeError("controlled post-timeout failure")
        return _report()

    monkeypatch.setattr(sysadmin_self_test, "_run_self_test_worker", blocked_worker)
    monkeypatch.setattr(sysadmin_self_test, "SELF_TEST_TIMEOUT_SECONDS", 0.0)
    timeout_query = _query(200, "sysadmin:self_test:confirm")
    timeout_delivery_started = asyncio.Event()
    allow_timeout_delivery = asyncio.Event()
    timeout_delivered = asyncio.Event()

    async def controlled_result_edit(text, **_kwargs) -> None:
        if "did not finish" not in text:
            return
        timeout_delivery_started.set()
        await allow_timeout_delivery.wait()
        timeout_delivered.set()

    timeout_query.edit_message_text.side_effect = controlled_result_edit

    lifecycle_task = None
    try:
        callback_handler = asyncio.create_task(_dispatch(context, timeout_query))
        await _await_controlled_task(callback_handler)
        assert callback_handler.done()

        await timeout_delivery_started.wait()
        while not started.is_set():
            await asyncio.sleep(0)

        lifecycle_task = context.application.bot_data[
            sysadmin_self_test._SELF_TEST_TASK_KEY
        ]
        assert not lifecycle_task.done()
        assert calls == 1

        duplicate_query = _query(201, "sysadmin:self_test:confirm")
        await _dispatch(context, duplicate_query)
        assert calls == 1
        assert "already running" in duplicate_query.answer.await_args_list[-1].args[0]

        allow_timeout_delivery.set()
        await timeout_delivered.wait()
        assert "did not finish" in timeout_query.edit_message_text.await_args.args[0]
        assert not lifecycle_task.done()
    finally:
        allow_timeout_delivery.set()
        release.set()
        if lifecycle_task is None:
            lifecycle_task = context.application.bot_data.get(
                sysadmin_self_test._SELF_TEST_TASK_KEY
            )
        if isinstance(lifecycle_task, asyncio.Future):
            await _await_controlled_task(lifecycle_task)

    await _await_guard_clear(context)
    if worker_fails_after_timeout:
        assert "SysAdmin self-test worker failed" in caplog.text
        assert "controlled post-timeout failure" in caplog.text
    else:
        assert "SysAdmin self-test worker failed" not in caplog.text


@pytest.mark.anyio
@pytest.mark.parametrize("worker_fails", [False, True])
async def test_callback_self_test_never_touches_live_database_or_r2(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
    worker_fails: bool,
) -> None:
    live_path = tmp_path / "live" / "database.json"
    live_db = Database(path=live_path, remote_mirror=None)
    live_db.create_country(
        "Sentinel",
        {"name": "Sentinel", "resources": {"money": 777}, "players": []},
    )
    live_db.add_sysadmin(200)
    config = BotConfig(bot_token="123:test", sysadmins=[200])
    context = _context(config, live_db)
    live_bytes = live_path.read_bytes()
    live_state = live_db.snapshot()
    i18n_before = deepcopy(
        context.application.bot_data["i18n"].available_translations()
    )
    runtime_before = context.application.bot_data["runtime_config"]

    for name, value in R2_ENVIRONMENT.items():
        monkeypatch.setenv(name, value)
    remote_calls = {"discovery": 0, "worker": 0, "upload": 0, "download": 0}

    def forbidden_discovery(cls):
        remote_calls["discovery"] += 1
        raise AssertionError("self-test must not discover R2")

    def forbidden_worker(*args, **kwargs):
        remote_calls["worker"] += 1
        raise AssertionError("self-test must not create a remote upload worker")

    def forbidden_upload(self, path, key):
        remote_calls["upload"] += 1
        raise AssertionError("self-test must not upload to R2")

    def forbidden_download(self, key, path):
        remote_calls["download"] += 1
        raise AssertionError("self-test must not download from R2")

    monkeypatch.setattr(
        database_module.R2Storage,
        "from_env",
        classmethod(forbidden_discovery),
    )
    monkeypatch.setattr(
        persistence_module.RemoteUploadWorker,
        "__init__",
        forbidden_worker,
    )
    monkeypatch.setattr(database_module.R2Storage, "upload_file", forbidden_upload)
    monkeypatch.setattr(
        database_module.R2Storage,
        "download_to_file",
        forbidden_download,
    )
    if worker_fails:
        monkeypatch.setattr(
            sysadmin_self_test,
            "run_game_simulation",
            lambda *_args, **_kwargs: (_ for _ in ()).throw(
                SimulationInvariantError("Controlled invariant failure")
            ),
        )

    open_query = _query(200, "sysadmin:self_test")
    await _dispatch(context, open_query)
    confirm_query = _query(200, "sysadmin:self_test:confirm")
    await _dispatch(context, confirm_query)
    assert "is running" in confirm_query.edit_message_text.await_args.args[0]
    lifecycle_task = context.application.bot_data[
        sysadmin_self_test._SELF_TEST_TASK_KEY
    ]
    await _await_controlled_task(lifecycle_task)
    await _await_guard_clear(context)

    result = confirm_query.edit_message_text.await_args.args[0]
    if worker_fails:
        assert "FAIL" in result
        assert "SimulationInvariantError" in result
        assert "Controlled invariant failure" in result
        assert "SysAdmin self-test worker failed" in caplog.text
    else:
        assert "PASS" in result
        assert "25 countries / 50 players" in result
        assert "15 moves" in result
        # Rejected building purchases no longer produce four no-op saves.
        assert "120 local saves" in result
        assert "remote uploads/downloads 0/0" in result
        # The full-happiness factory rule changes the diagnostic campaign state.
        assert "d5e7684127255a" in result
        assert "Modern campaign: 4 countries / 5 players" in result
        assert len(result) <= 4096

    assert live_path.read_bytes() == live_bytes
    assert live_db.snapshot() == live_state
    assert remote_calls == {
        "discovery": 0,
        "worker": 0,
        "upload": 0,
        "download": 0,
    }
    assert context.application.bot_data["runtime_config"] is runtime_before
    assert context.application.bot_data["db"] is live_db
    assert context.application.bot_data["i18n"].available_translations() == i18n_before
    edits = [call.args[0] for call in confirm_query.edit_message_text.await_args_list]
    assert "is running" in edits[0]
    assert ("FAIL" if worker_fails else "PASS") in edits[-1]


def test_self_test_pass_summary_is_localized_in_ukrainian() -> None:
    manager = I18nManager(BotConfig(bot_token="123:test", enable_i18n=True))
    translate = manager.get_translator("uk")

    result = sysadmin_self_test._pass_message(_report(), translate)

    assert "Перевірка продуктивності" in result
    assert "25 країн / 50 гравців" in result
    assert "локальних збережень — 19" in result
    assert "5bdf89ad4da6fd2" in result


@pytest.mark.parametrize("language", ["en", "uk"])
def test_modern_summary_has_all_timings_and_fits_telegram(language):
    from dataclasses import replace
    report = replace(_report(), modern_projection={"checkpoints": ["check"] * 7},
                     operation_counts={"local_database_saves": 122, "remote_uploads": 0,
                         "remote_downloads": 0, "modern_countries": 4, "modern_players": 5,
                         "trigger_occurrences": 27, "resolutions_created": 7, "trade_executions": 2},
                     trigger_processing_ns=6_000_000, resolution_processing_ns=7_000_000)
    translate = I18nManager(BotConfig(bot_token="123:test", enable_i18n=True)).get_translator(language)
    result = sysadmin_self_test._pass_message(report, translate)
    assert "6.00" in result and "7.00" in result
    assert "10.00" in result and "2.00" in result
    assert "{" not in result
    assert "27" in result
    assert len(result) <= 4096


@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
async def test_real_performance_callback_is_isolated_in_both_modes(tmp_path, monkeypatch, language, mode):
    config = BotConfig(bot_token="123:test", sysadmins=[200], enable_i18n=True,
                       default_language=language)
    db = Database(path=tmp_path / "normal.json", remote_mirror=None,
                  default_language=language, enable_i18n=True)
    db.add_sysadmin(200)
    context = _context(config, db)
    runtime = RuntimeConfig(config, db, context.application.bot_data["i18n"])
    runtime.initialise()
    manager = RuntimeDatabaseManager(db, config, runtime)
    context.application.bot_data.update(runtime_config=runtime, database_manager=manager)
    normal_bytes = db.path.read_bytes()
    if mode != "normal":
        manager.switch(context.application, mode=mode, actor_user_id=200)
        manager.active.register_player(200)
        manager.active.set_player_language(200, language)
    active_bytes = manager.active.path.read_bytes()
    monkeypatch.setattr(database_module.R2Storage, "from_env",
                        lambda: (_ for _ in ()).throw(AssertionError("live R2 discovery")))
    query = _query(200, "sysadmin:self_test")
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
    await _dispatch(context, query)
    query.data = "sysadmin:self_test:confirm"
    await _dispatch(context, query)
    await _await_controlled_task(context.application.created_tasks[-1])
    assert "PASS" in query.edit_message_text.await_args.args[0]
    assert db.path.read_bytes() == normal_bytes
    assert manager.active.path.read_bytes() == active_bytes
    assert manager.mode == mode
    query.data = "sysadmin:group:diagnostics"
    await _dispatch(context, query)
    labels = [button.text for row in query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
              for button in row]
    translate = context.application.bot_data["i18n"].get_translator(language)
    assert translate("test_mode", "status_on" if mode == "testing" else "status_off") in labels


@pytest.mark.anyio
async def test_performance_result_refreshes_mode_and_language_after_switch(tmp_path, monkeypatch):
    config = BotConfig(bot_token="123:test", sysadmins=[200], enable_i18n=True, default_language="uk")
    db = Database(path=tmp_path / "normal.json", remote_mirror=None,
                  enable_i18n=True, default_language="en")
    db.add_sysadmin(200)
    context = _context(config, db)
    runtime = RuntimeConfig(config, db, context.application.bot_data["i18n"])
    runtime.initialise()
    manager = RuntimeDatabaseManager(db, BotConfig(bot_token="123:test", enable_i18n=True,
                                                 default_language="uk"), runtime)
    context.application.bot_data.update(runtime_config=runtime, database_manager=manager)
    entered, release = asyncio.Event(), asyncio.Event()
    async def controlled_worker(function, *args, **kwargs):
        entered.set()
        await release.wait()
        return _report()
    monkeypatch.setattr(sysadmin_self_test.asyncio, "to_thread", controlled_worker)
    query = _query(200, "sysadmin:self_test:confirm")
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
    await _dispatch(context, query)
    await entered.wait()
    manager.switch(context.application, testing=True, actor_user_id=200)
    release.set()
    await _await_controlled_task(context.application.created_tasks[-1])
    translate = context.application.bot_data["i18n"].get_translator("uk")
    assert query.edit_message_text.await_args.args[0] == sysadmin_self_test._pass_message(_report(), translate)
    query.data = "sysadmin:group:diagnostics"
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
    await _dispatch(context, query)
    rows = query.edit_message_text.await_args.kwargs["reply_markup"].inline_keyboard
    mode_button = next(button for row in rows for button in row
                       if button.callback_data == "sysadmin:test_mode")
    assert mode_button.text == translate("test_mode", "status_on")


@pytest.mark.core
@pytest.mark.parametrize("language", ["en", "uk"])
def test_performance_name_across_all_visible_states_and_fallbacks(language):
    import ast
    from bot.keyboards import sysadmin_group_keyboard
    tr = I18nManager(BotConfig(bot_token="123:test", enable_i18n=True)).get_translator(language)
    name = "Test Performance" if language == "en" else "Перевірка продуктивності"
    values = dict(countries=25, players=50, moves=3, total_ms="150.00", load_ms="3.00",
        telegram_ms="80.00", admin_ms="15.00", purchase_ms="8.00", deal_ms="5.00",
        trade_ms="20.00", save_ms="10.00", reload_ms="2.00", trigger_ms="6.00",
        resolution_ms="7.00", move_timings="11.00", local_saves=19, remote_uploads=0,
        remote_downloads=0, digest="sample", error_type="Error", detail="safe", timeout_seconds=120)
    for key in ("self_test", "self_test_confirmation", "self_test_running", "self_test_busy",
                "self_test_pass", "self_test_fail", "self_test_timeout"):
        text = tr("sysadmin_panel", key, **values)
        assert name in text
        assert "self-test" not in text.lower() and "самоперевір" not in text.lower()
        assert len(text.encode("utf-16-le")) // 2 <= (200 if key == "self_test_busy" else 4096)
    confirmation = tr("sysadmin_panel", "self_test_confirmation")
    assert "Cloudflare R2" in confirmation
    assert ("does not use or modify" if language == "en" else "не використовує й не змінює") in confirmation
    menu = sysadmin_group_keyboard("diagnostics", tr, registration_password_required=True)
    button = next(b for row in menu.inline_keyboard for b in row if b.callback_data == "sysadmin:self_test")
    assert button.text == "🧪 " + name
    for row in menu.inline_keyboard:
        for button in row:
            assert len(button.callback_data.encode()) <= 64
    # Every hard-coded fallback for a main diagnostic state uses the same name.
    tree = ast.parse(Path(sysadmin_self_test.__file__).read_text())
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or len(node.args) < 2:
            continue
        if not isinstance(node.args[1], ast.Constant) or node.args[1].value not in {
            "self_test_confirmation", "self_test_running", "self_test_busy", "self_test_pass", "self_test_fail", "self_test_timeout"}:
            continue
        fallback = next(kw.value.value for kw in node.keywords if kw.arg == "default")
        assert "Test Performance" in fallback


@pytest.mark.core
@pytest.mark.anyio
@pytest.mark.parametrize("language", ["en", "uk"])
@pytest.mark.parametrize("source,target", [(a,b) for a in ("normal","testing","showcase")
                                           for b in ("normal","testing","showcase") if a != b])
async def test_performance_busy_guard_and_completion_survive_all_mode_switches(tmp_path, monkeypatch, language, source, target):
    config = BotConfig(bot_token="123:test", sysadmins=[200], enable_i18n=True, default_language=language)
    db = Database(path=tmp_path / "normal.json", remote_mirror=None, enable_i18n=True, default_language=language)
    db.add_sysadmin(200)
    context = _context(config, db)
    runtime = RuntimeConfig(config, db, context.application.bot_data["i18n"])
    runtime.initialise()
    manager = RuntimeDatabaseManager(db, config, runtime)
    context.application.bot_data.update(runtime_config=runtime, database_manager=manager)
    if source != "normal":
        manager.switch(context.application, mode=source, actor_user_id=200)
    entered, release = asyncio.Event(), asyncio.Event()
    calls = 0
    async def worker(function, *args, **kwargs):
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return _report()
    monkeypatch.setattr(sysadmin_self_test.asyncio, "to_thread", worker)
    query = _query(200, "sysadmin:self_test:confirm")
    query.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
    await _dispatch(context, query)
    await entered.wait()
    task = context.application.created_tasks[-1]
    try:
        manager.switch(context.application, mode=target, actor_user_id=200)
        active = manager.active
        active.register_player(200)
        active.set_player_language(200, language)
        before = active.path.read_bytes(), db.path.read_bytes()
        busy = _query(200, "sysadmin:self_test:confirm")
        busy.message.date = datetime.now(timezone.utc) + timedelta(seconds=1)
        await _dispatch(context, busy)
        tr = context.application.bot_data["i18n"].get_translator(language)
        assert busy.answer.await_args.args[0] == tr("sysadmin_panel", "self_test_busy")
        assert context.application.bot_data[sysadmin_self_test._SELF_TEST_TASK_KEY] is task
        release.set()
        await _await_controlled_task(task)
        await asyncio.sleep(0)
        assert query.edit_message_text.await_args.args[0] == sysadmin_self_test._pass_message(_report(), tr)
        assert calls == 1
        assert (active.path.read_bytes(), db.path.read_bytes()) == before
        assert manager.mode == target
        assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data
    finally:
        release.set()
        await _await_controlled_task(task)
