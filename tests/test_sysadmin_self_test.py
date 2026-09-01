import asyncio
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import threading
from unittest.mock import AsyncMock

import pytest

from bot import database as database_module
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
from bot.telegram import sysadmin_router, sysadmin_self_test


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
            "e55a80495b8fac715419291233fb3986a915548c3382f94c7e8ac914fbc85ae7"
        ),
        stable_projection={},
    )


def _context(config: BotConfig, db: Database):
    manager = I18nManager(config)
    runtime_config = object()
    return SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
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
async def test_worker_is_off_loop_duplicate_is_rejected_and_success_clears_guard(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    config = BotConfig(bot_token="123:test", sysadmins=[200])
    db = Database(path=tmp_path / "live.json", remote_mirror=None)
    db.add_sysadmin(200)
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
    first_handler = asyncio.create_task(
        sysadmin_router.handle_sysadmin_actions(
            first_query, "self_test:confirm", context, config, db
        )
    )
    try:
        while not started.is_set():
            await asyncio.sleep(0)

        responsive = asyncio.Event()

        async def mark_responsive() -> None:
            responsive.set()

        asyncio.create_task(mark_responsive())
        await asyncio.wait_for(responsive.wait(), timeout=1)
        assert not first_handler.done()
        assert len(worker_threads) == 1
        assert worker_threads[0] != main_thread

        duplicate_query = _query(201, "sysadmin:self_test:confirm")
        config.sysadmins.append(201)
        await sysadmin_router.handle_sysadmin_actions(
            duplicate_query, "self_test:confirm", context, config, db
        )
        assert len(worker_threads) == 1
        duplicate_query.answer.assert_awaited_once()
        assert duplicate_query.answer.await_args.kwargs["show_alert"] is True
        assert "already running" in duplicate_query.answer.await_args.args[0]
    finally:
        release.set()
        await _await_controlled_task(first_handler)

    assert "PASS" in first_query.edit_message_text.await_args.args[0]
    assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data

    rerun_query = _query(200, "sysadmin:self_test:confirm")
    rerun_handler = asyncio.create_task(
        sysadmin_router.handle_sysadmin_actions(
            rerun_query, "self_test:confirm", context, config, db
        )
    )
    await _await_controlled_task(rerun_handler)
    assert len(worker_threads) == 2
    assert "PASS" in rerun_query.edit_message_text.await_args.args[0]
    assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data


@pytest.mark.anyio
async def test_timeout_keeps_guard_until_the_actual_worker_finishes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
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
        return _report()

    monkeypatch.setattr(sysadmin_self_test, "_run_self_test_worker", blocked_worker)
    monkeypatch.setattr(sysadmin_self_test, "SELF_TEST_TIMEOUT_SECONDS", 0.0)
    timeout_query = _query(200, "sysadmin:self_test:confirm")

    worker_task = None
    try:
        await sysadmin_router.handle_sysadmin_actions(
            timeout_query, "self_test:confirm", context, config, db
        )
        while not started.is_set():
            await asyncio.sleep(0)

        worker_task = context.application.bot_data[sysadmin_self_test._SELF_TEST_TASK_KEY]
        assert not worker_task.done()
        assert "did not finish" in timeout_query.edit_message_text.await_args.args[0]

        duplicate_query = _query(201, "sysadmin:self_test:confirm")
        await sysadmin_router.handle_sysadmin_actions(
            duplicate_query, "self_test:confirm", context, config, db
        )
        assert calls == 1
        assert "already running" in duplicate_query.answer.await_args.args[0]
    finally:
        release.set()
        if worker_task is None:
            worker_task = context.application.bot_data.get(
                sysadmin_self_test._SELF_TEST_TASK_KEY
            )
        if worker_task is not None:
            await _await_controlled_task(worker_task)

    await asyncio.sleep(0)
    assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data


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
    remote_calls = {"discovery": 0, "upload": 0, "download": 0}

    def forbidden_discovery(cls):
        remote_calls["discovery"] += 1
        raise AssertionError("self-test must not discover R2")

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

    result = confirm_query.edit_message_text.await_args.args[0]
    if worker_fails:
        assert "FAIL" in result
        assert "SimulationInvariantError" in result
        assert "Controlled invariant failure" in result
        assert "SysAdmin self-test worker failed" in caplog.text
    else:
        assert "PASS" in result
        assert "25 countries / 50 players" in result
        assert "3 moves" in result
        assert "19 local saves" in result
        assert "remote uploads/downloads 0/0" in result
        assert "e55a80495b8fac7" in result

    assert live_path.read_bytes() == live_bytes
    assert live_db.snapshot() == live_state
    assert remote_calls == {"discovery": 0, "upload": 0, "download": 0}
    assert context.application.bot_data["runtime_config"] is runtime_before
    assert context.application.bot_data["db"] is live_db
    assert context.application.bot_data["i18n"].available_translations() == i18n_before
    assert sysadmin_self_test._SELF_TEST_TASK_KEY not in context.application.bot_data


def test_self_test_pass_summary_is_localized_in_ukrainian() -> None:
    manager = I18nManager(BotConfig(bot_token="123:test", enable_i18n=True))
    translate = manager.get_translator("uk")

    result = sysadmin_self_test._pass_message(_report(), translate)

    assert "самоперевірка" in result
    assert "25 країн / 50 гравців" in result
    assert "локальних збережень — 19" in result
    assert "e55a80495b8fac7" in result
