import asyncio
import importlib
import json
import logging
import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig
from bot.database import Database, R2_DB_KEY
from bot.i18n import I18nManager
from bot.logging_utils import R2LogHandler, configure_game_logger


main = importlib.import_module("bot.main")


class BlockingMirror:
    def __init__(self) -> None:
        self.gate = threading.Event()
        self.started = threading.Event()
        self.payloads = []

    def download_to_file(self, key: str, path: Path) -> bool:
        return False

    def upload_file(self, path: Path, key: str) -> bool:
        payload = path.read_bytes()
        self.started.set()
        self.gate.wait()
        self.payloads.append((key, payload))
        return True


class FirstUploadBlockedMirror:
    def __init__(self) -> None:
        self.release_first = threading.Event()
        self.first_started = threading.Event()
        self.payloads = []
        self.remote_payload = None
        self._lock = threading.Lock()

    def download_to_file(self, key: str, path: Path) -> bool:
        return False

    def upload_file(self, path: Path, key: str) -> bool:
        payload = path.read_bytes()
        with self._lock:
            call_number = len(self.payloads) + 1
            self.payloads.append(payload)
        if call_number == 1:
            self.first_started.set()
            self.release_first.wait()
        self.remote_payload = payload
        return True


class RecoveringMirror:
    def __init__(self, *, raise_during_outage: bool = False) -> None:
        self.available = threading.Event()
        self.failure_observed = threading.Event()
        self.raise_during_outage = raise_during_outage
        self.remote_payload = None
        self.calls = 0
        self.active = 0
        self.max_active = 0
        self._lock = threading.Lock()

    def download_to_file(self, key: str, path: Path) -> bool:
        return False

    def upload_file(self, path: Path, key: str) -> bool:
        payload = path.read_bytes()
        with self._lock:
            self.calls += 1
            self.active += 1
            self.max_active = max(self.max_active, self.active)
        try:
            if not self.available.is_set():
                self.failure_observed.set()
                if self.raise_during_outage:
                    raise RuntimeError("controlled R2 outage")
                return False
            self.remote_payload = payload
            return True
        finally:
            with self._lock:
                self.active -= 1


class CaptureMirror:
    def __init__(self) -> None:
        self.remote_payload = None

    def download_to_file(self, key: str, path: Path) -> bool:
        return False

    def upload_file(self, path: Path, key: str) -> bool:
        self.remote_payload = path.read_bytes()
        return True


class DummyMessage:
    def __init__(self) -> None:
        self.replies = []
        self.text = ""
        self.entities = None
        self.caption_entities = None

    async def reply_text(self, text: str, **kwargs) -> None:
        self.replies.append((text, kwargs))


@pytest.mark.anyio
async def test_persisted_handler_and_next_route_do_not_wait_for_remote_upload(
    tmp_path: Path,
) -> None:
    mirror = BlockingMirror()
    database = Database(path=tmp_path / "database.json", remote_mirror=mirror)
    config = BotConfig(bot_token="123:test", admins=[99], enable_i18n=True)
    message = DummyMessage()
    user = SimpleNamespace(id=99, full_name="Admin User")
    update = SimpleNamespace(
        effective_user=user,
        effective_message=message,
        message=message,
        callback_query=None,
    )
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": database,
                "i18n": I18nManager(config),
            }
        ),
        user_data={},
        args=[],
    )

    await main.start(update, context)

    assert database.snapshot()["players"]["99"]["name"] == "Admin User"
    assert json.loads(database.path.read_text(encoding="utf-8"))["players"]["99"]
    assert mirror.started.wait(1)
    assert not mirror.gate.is_set()

    query = SimpleNamespace(from_user=user, edit_message_text=AsyncMock())
    await asyncio.wait_for(
        main.handle_menu_actions(query, "main", context, config, database),
        timeout=1,
    )
    query.edit_message_text.assert_awaited_once()
    assert not mirror.gate.is_set()

    mirror.gate.set()
    assert database.shutdown_remote(1)


def test_latest_database_generation_wins_after_slow_upload(tmp_path: Path) -> None:
    mirror = FirstUploadBlockedMirror()
    database = Database(path=tmp_path / "database.json", remote_mirror=mirror)

    database.update_global({"generation_marker": 1})
    assert mirror.first_started.wait(1)
    database.update_global({"generation_marker": 2})
    database.update_global({"generation_marker": 3})

    worker = database._store._remote_worker
    assert worker is not None
    assert worker.pending_snapshot_count <= 2
    mirror.release_first.set()
    assert database.wait_for_remote(2)
    assert json.loads(mirror.remote_payload)["global_variables"]["generation_marker"] == 3
    assert json.loads(mirror.payloads[0])["global_variables"]["generation_marker"] == 1
    assert len(mirror.payloads) == 2

    assert database.shutdown_remote(1)
    assert len(mirror.payloads) == 2
    assert json.loads(mirror.remote_payload)["global_variables"]["generation_marker"] == 3


@pytest.mark.parametrize("raise_during_outage", [False, True])
def test_failed_upload_recovers_to_newest_later_mutation(
    tmp_path: Path,
    raise_during_outage: bool,
) -> None:
    mirror = RecoveringMirror(raise_during_outage=raise_during_outage)
    database = Database(path=tmp_path / "database.json", remote_mirror=mirror)

    database.update_global({"generation_marker": 1})
    assert mirror.failure_observed.wait(1)
    assert json.loads(database.path.read_text(encoding="utf-8"))["global_variables"][
        "generation_marker"
    ] == 1

    database.update_global({"generation_marker": 2})
    mirror.available.set()
    assert database.wait_for_remote(3)
    assert json.loads(mirror.remote_payload)["global_variables"]["generation_marker"] == 2
    assert mirror.max_active == 1
    assert database.shutdown_remote(1)


def test_outage_coalesces_many_mutations_on_one_bounded_worker(tmp_path: Path) -> None:
    mirror = RecoveringMirror()
    database = Database(path=tmp_path / "database.json", remote_mirror=mirror)

    for marker in range(75):
        database.update_global({"generation_marker": marker})

    assert mirror.failure_observed.wait(1)
    worker = database._store._remote_worker
    assert worker is not None
    assert worker.generation == 75
    assert worker.pending_snapshot_count <= 2
    assert worker.thread is not None and worker.thread.is_alive()
    assert sum(thread is worker.thread for thread in threading.enumerate()) == 1
    if worker._snapshot_directory is not None:
        assert len(list(worker._snapshot_directory.iterdir())) <= 2
    assert mirror.max_active == 1

    mirror.available.set()
    assert database.wait_for_remote(3)
    assert json.loads(mirror.remote_payload)["global_variables"]["generation_marker"] == 74
    assert database.shutdown_remote(1)


def test_shutdown_flushes_pending_latest_database_state(tmp_path: Path) -> None:
    mirror = FirstUploadBlockedMirror()
    database = Database(path=tmp_path / "database.json", remote_mirror=mirror)
    database.update_global({"generation_marker": 1})
    assert mirror.first_started.wait(1)
    database.update_global({"generation_marker": 2})

    result = []
    shutdown = threading.Thread(
        target=lambda: result.append(database.shutdown_remote(2)),
    )
    shutdown.start()
    assert shutdown.is_alive()
    mirror.release_first.set()
    shutdown.join(2)

    assert result == [True]
    assert json.loads(mirror.remote_payload)["global_variables"]["generation_marker"] == 2


def test_shutdown_timeout_does_not_wait_for_blocked_remote(tmp_path: Path) -> None:
    mirror = BlockingMirror()
    database = Database(path=tmp_path / "database.json", remote_mirror=mirror)
    database.update_global({"generation_marker": 1})
    assert mirror.started.wait(1)
    worker = database._store._remote_worker
    assert worker is not None
    upload_thread = worker.thread

    result = []
    shutdown = threading.Thread(
        target=lambda: result.append(database.shutdown_remote(0.02)),
    )
    shutdown.start()
    shutdown.join(0.5)

    assert not shutdown.is_alive()
    assert result == [False]
    mirror.gate.set()
    if upload_thread is not None:
        upload_thread.join(1)


@pytest.mark.anyio
async def test_blocked_audit_upload_does_not_block_logger_or_event_loop(
    tmp_path: Path,
) -> None:
    mirror = BlockingMirror()
    audit_logger = logging.getLogger("test.nonblocking-remote-audit")
    audit_logger.handlers.clear()
    log_path = tmp_path / "audit.log"
    configure_game_logger(
        log_path=log_path,
        logger=audit_logger,
        remote_mirror=mirror,
        upload_interval_seconds=1,
    )
    handler = next(
        item for item in audit_logger.handlers if isinstance(item, R2LogHandler)
    )

    audit_logger.info("persisted audit event")

    assert mirror.started.wait(1)
    assert not mirror.gate.is_set()
    await asyncio.wait_for(asyncio.sleep(0), timeout=1)
    assert "persisted audit event" in log_path.read_text(encoding="utf-8")

    mirror.gate.set()
    assert handler.wait_for_remote(2)
    assert b"persisted audit event" in mirror.payloads[-1][1]
    assert handler.shutdown_remote(1)
    audit_logger.removeHandler(handler)
    handler.close()


def test_audit_rollover_mirrors_a_coherent_current_log_snapshot(
    tmp_path: Path,
) -> None:
    mirror = CaptureMirror()
    audit_logger = logging.getLogger("test.rotating-remote-audit")
    audit_logger.handlers.clear()
    log_path = tmp_path / "audit.log"
    configure_game_logger(
        log_path=log_path,
        logger=audit_logger,
        remote_mirror=mirror,
        max_bytes=240,
        backup_count=1,
        upload_interval_seconds=30,
    )
    handler = next(
        item for item in audit_logger.handlers if isinstance(item, R2LogHandler)
    )

    for number in range(8):
        audit_logger.info("rotation event %s %s", number, "x" * 80)

    assert log_path.with_suffix(".log.1").exists()
    assert handler.shutdown_remote(2)
    assert mirror.remote_payload == log_path.read_bytes()
    for line in mirror.remote_payload.decode("utf-8").splitlines():
        json.loads(line)
    audit_logger.removeHandler(handler)
    handler.close()


@pytest.mark.anyio
async def test_ptb_post_shutdown_drains_database_and_audit_latest_state(
    tmp_path: Path,
) -> None:
    database_mirror = CaptureMirror()
    database = Database(
        path=tmp_path / "database.json",
        remote_mirror=database_mirror,
    )
    database.update_global({"generation_marker": 7})

    audit_mirror = CaptureMirror()
    audit_logger = logging.getLogger("test.post-shutdown-audit")
    audit_logger.handlers.clear()
    log_path = tmp_path / "audit.log"
    configure_game_logger(
        log_path=log_path,
        logger=audit_logger,
        remote_mirror=audit_mirror,
        upload_interval_seconds=30,
    )
    audit_logger.info("shutdown audit event")
    application = SimpleNamespace(
        bot_data={"db": database, "game_logger": audit_logger}
    )

    await main.post_shutdown(application)

    assert json.loads(database_mirror.remote_payload)["global_variables"][
        "generation_marker"
    ] == 7
    assert audit_mirror.remote_payload == log_path.read_bytes()
    handler = next(
        item for item in audit_logger.handlers if isinstance(item, R2LogHandler)
    )
    audit_logger.removeHandler(handler)
    handler.close()


@pytest.mark.anyio
async def test_ptb_post_shutdown_is_bounded_when_remotes_stay_blocked(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    database_mirror = BlockingMirror()
    database = Database(
        path=tmp_path / "database.json",
        remote_mirror=database_mirror,
    )
    database.update_global({"generation_marker": 9})
    assert database_mirror.started.wait(1)
    database_worker = database._store._remote_worker
    assert database_worker is not None
    database_thread = database_worker.thread

    audit_mirror = BlockingMirror()
    audit_logger = logging.getLogger("test.blocked-post-shutdown-audit")
    audit_logger.handlers.clear()
    configure_game_logger(
        log_path=tmp_path / "audit.log",
        logger=audit_logger,
        remote_mirror=audit_mirror,
        upload_interval_seconds=30,
    )
    audit_logger.info("blocked shutdown event")
    assert audit_mirror.started.wait(1)
    handler = next(
        item for item in audit_logger.handlers if isinstance(item, R2LogHandler)
    )
    audit_thread = handler._remote_worker.thread
    monkeypatch.setattr(main, "DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS", 0.02)
    application = SimpleNamespace(
        bot_data={"db": database, "game_logger": audit_logger}
    )

    await asyncio.wait_for(main.post_shutdown(application), timeout=0.5)

    assert "before all remote mirrors were fully drained" in caplog.text
    database_mirror.gate.set()
    audit_mirror.gate.set()
    if database_thread is not None:
        database_thread.join(1)
    if audit_thread is not None:
        audit_thread.join(1)
    audit_logger.removeHandler(handler)
    handler.close()
