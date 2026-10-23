"""G10b2: real durable state + deterministic fake requests, never live services."""
import asyncio
from copy import deepcopy
from dataclasses import replace
import importlib
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from telegram.error import BadRequest, Forbidden, InvalidToken, NetworkError, RetryAfter, TimedOut, TelegramError

from bot.application.notification_delivery import DeliveryExpectation, NotificationDeliveryService
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.application.notification_worker import NotificationWorker, SendFailure, WorkerSettings
from bot.config import BotConfig
from bot.database import Database
from bot.domain.notification_delivery import DeliveryConflict
from bot.domain.private_notifications import validate_extension
from bot.i18n import I18nManager
from bot.notification_runtime import NotificationBusy
from bot.process_ownership import DatabaseSetOwnership, ProcessOwnershipError
from bot.runtime_config import RuntimeConfig
from bot.runtime_database import RuntimeDatabaseManager, serialized_database_update
from bot.telegram.private_wt_notifications import PrivateWtTelegramAdapter

pytestmark = pytest.mark.core


class Clock:
    def __init__(self, now):
        self.now = now
    def __call__(self):
        return self.now


@pytest.fixture
def world(tmp_path):
    db = Database(path=tmp_path / "normal.json", remote_mirror=None, process_owned=True)
    for name in ("A", "B"):
        db.create_country(name, {"resources": {"money": 30, "divisions": 10, "ships": 3},
                                  "cap_exempt": {"divisions": 5}, "players": [], "modifiers": {}})
    db.add_sysadmin(900)
    db.add_admin(901)
    for user, country in ((101, "A"), (102, "B")):
        db.register_player(user)
        db.add_player_country(user, country)
    config = BotConfig(bot_token="123:offline", enable_i18n=True, sysadmins=[900])
    db.set_enable_i18n(True)
    runtime = RuntimeConfig(config, db, I18nManager(config))
    manager = RuntimeDatabaseManager(db, config, runtime)
    app = SimpleNamespace(bot_data={"db": db, "database_manager": manager}, user_data={},
                          bot=SimpleNamespace(send_message=AsyncMock()))
    activate(db)
    db.update_global({"tension": 25})
    now = max(row["created_at"] for _, _, row in rows(db))
    clock, mono = Clock(now), Clock(100.)
    adapter = PrivateWtTelegramAdapter(app, config)
    calls = []
    async def send(**kwargs):
        calls.append(kwargs)
        return len(calls)
    worker = NotificationWorker(manager, send=send, render=adapter.render, clock=clock,
                                monotonic=mono, random_source=lambda: 0)
    env = SimpleNamespace(db=db, manager=manager, app=app, adapter=adapter, worker=worker,
                          clock=clock, mono=mono, calls=calls)
    yield env
    assert not env.manager.notifications.tasks, "test left a request alive"
    env.db._process_ownership.close()


def activate(db):
    ext = db.snapshot().get("private_notifications")
    NotificationMaintenanceService(db).activate_wt(actor_user_id=900, target_path=db.path,
        target_mode=db.database_mode, expected_instance_id=ext["instance_id"] if ext else None,
        expected_cutover=None)


def rows(db):
    ext = db.snapshot().get("private_notifications", {})
    return [(group["content"], int(user), row) for group in ext.get("groups", {}).values()
            for user, row in group["transport"]["recipients"].items()]


def row(env, country="A", user=101):
    return next(row for content, actor, row in rows(env.db)
                if content["country"] == country and actor == user)


async def settle(env):
    tasks = [task for _, task in env.manager.notifications.tasks.values()]
    if tasks:
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=2)
    await asyncio.sleep(0)  # task deregistration callbacks


async def tick(env):
    await env.worker.scan()
    await settle(env)


@pytest.mark.anyio
async def test_one_page_success_reload_never_repeats_or_replays_gameplay(world):
    env = world
    before = env.db.snapshot()
    await tick(env)
    assert row(env)["status"] == "confirmed"
    assert env.calls[0]["chat_id"] == 101
    assert "-30" in env.calls[0]["text"] and "-100" not in env.calls[0]["text"]
    for _ in range(4):
        env.clock.now += 1000
        env.mono.now += 1000
        await tick(env)
    assert [call["chat_id"] for call in env.calls] == [101, 102]
    after = env.db.snapshot()
    before.pop("private_notifications"); after.pop("private_notifications")
    assert before == after
    assert all(row["status"] == "confirmed" for _, _, row in rows(Database(path=env.db.path, remote_mirror=None)))


@pytest.mark.anyio
@pytest.mark.parametrize("failure", [SendFailure("ambiguous", "timeout"), SendFailure("ambiguous", "connection_lost"),
                                      SendFailure("temporary", "service_unavailable"),
                                      SendFailure("temporary", "network_unavailable"), RuntimeError("secret payload")])
async def test_failures_retry_indefinitely_without_gameplay_changes(world, failure, caplog):
    env = world
    baseline = env.db.snapshot()
    async def fail(**kwargs):
        env.calls.append(kwargs)
        raise failure
    env.worker.send = fail
    for attempt in range(1, 13):
        await tick(env)
        current = row(env)
        assert current["status"] == "retry_wait"
        assert current["attempt_count"] == attempt
        assert current["next_attempt_at"] - env.clock.now == min(3600, 5 * 2 ** min(attempt-1, 10))
        # B is suppressed here only by its own authorization, not by actor fallback.
        if attempt == 1:
            env.db.unassign_player(102)
        env.clock.now = current["next_attempt_at"]
        env.mono.now += 3601
    assert "secret payload" not in caplog.text
    assert env.worker.diagnostics["retry_backlog"]
    assert len([line for line in caplog.text.splitlines() if "code=retry_backlog" in line]) <= 12
    after = env.db.snapshot()
    for key in ("event_facts", "wt_threshold_receipts", "global_variables", "countries"):
        if key == "countries":
            assert after[key]["A"] == baseline[key]["A"]
        else:
            assert after[key] == baseline[key]


@pytest.mark.anyio
async def test_multipage_partial_failure_retries_whole_group_with_page_ids(world):
    env = world
    env.worker.render = lambda *args: ["first", "second", "third"]
    env.worker.settings = replace(env.worker.settings, pace_seconds=0)
    async def send(**kwargs):
        env.calls.append(kwargs)
        if len(env.calls) == 2:
            raise SendFailure("ambiguous", "timeout")
        return len(env.calls)
    env.worker.send = send
    await tick(env)
    assert row(env)["status"] == "retry_wait" and row(env)["message_ids"] == [1]
    env.clock.now += 5
    env.db.unassign_player(102)
    await tick(env)
    assert [call["text"] for call in env.calls] == ["first", "second", "first", "second", "third"]
    assert row(env)["message_ids"] == [1, 3, 4, 5]
    assert row(env)["ambiguous_delivery"] and row(env)["status"] == "confirmed"


@pytest.mark.anyio
@pytest.mark.parametrize("accepted", [False, True])
async def test_timeout_before_or_after_hypothetical_acceptance(world, accepted):
    env = world
    delivered = []
    async def send(**kwargs):
        if accepted:
            delivered.append(kwargs)
        raise SendFailure("ambiguous", "timeout")
    env.worker.send = send
    await tick(env)
    assert bool(delivered) is accepted
    assert row(env)["status"] == "retry_wait" and row(env)["ambiguous_delivery"]


@pytest.mark.anyio
async def test_rate_limit_long_cooldown_persisted_and_shared(world):
    env = world
    async def send(**kwargs):
        raise SendFailure("rate", "rate_limited", 7200.5)
    env.worker.send = send
    await tick(env)
    assert row(env)["next_attempt_at"] == env.clock.now + 7201
    before = env.db.path.read_bytes()
    env.clock.now += 3601
    await tick(env)
    assert row(env, "B", 102)["attempt_count"] == 0
    assert env.db.path.read_bytes() == before


@pytest.mark.anyio
@pytest.mark.parametrize("kind,code,status", [("permanent", "bot_blocked", "permanent_failed"),
    ("permanent", "invalid_destination", "permanent_failed"), ("rendering", "rendering_invalid", "suspended"),
    ("global", "unknown_acceptance", "retry_wait")])
async def test_terminal_and_global_classifications(world, kind, code, status):
    env = world
    async def send(**kwargs):
        raise SendFailure(kind, code)
    env.worker.send = send
    await tick(env)
    assert row(env)["status"] == status
    if kind == "global":
        assert env.manager.notifications.suspended
        await tick(env)
        assert row(env, "B", 102)["attempt_count"] == 0


@pytest.mark.anyio
@pytest.mark.parametrize("bad", [[], [""], ["x"*4097], None])
async def test_invalid_renderer_never_sends(world, bad):
    env = world
    env.worker.render = lambda *args: bad
    await tick(env)
    assert row(env)["status"] == "suspended" and not env.calls


@pytest.mark.anyio
@pytest.mark.parametrize("stage", ["claim", "ack", "recovery"])
async def test_save_failure_no_send_or_false_ack_and_restart(world, monkeypatch, stage):
    env = world
    save = env.db._store.save
    count = 0
    def failing(data, **kwargs):
        nonlocal count
        count += 1
        if stage == "claim" or (stage == "ack" and count == 2) or stage == "recovery":
            raise OSError("private details")
        return save(data, **kwargs)
    if stage == "recovery":
        expected = expectation(env)
        service = env.worker._service(env.db, 0)
        service.claim(expected, lease_seconds=120)
        env.clock.now += 121
    monkeypatch.setattr(env.db._store, "save", failing)
    before = env.db.path.read_bytes()
    await tick(env)
    if stage == "claim":
        assert not env.calls and row(env)["status"] == "pending"
    elif stage == "ack":
        assert len(env.calls) == 1 and row(env)["status"] == "claimed"
    else:
        assert not env.calls and row(env)["status"] == "claimed"
    if stage != "ack":
        assert env.db.path.read_bytes() == before
    monkeypatch.setattr(env.db._store, "save", save)
    env.db.unassign_player(102)
    env.clock.now += 121
    env.mono.now += 121
    if stage != "claim":
        await tick(env)  # recovery can also send B, never immediately resends A
        env.clock.now += 5
    await tick(env)
    assert row(env)["status"] == "confirmed"


def expectation(env):
    content, user, current = next(item for item in rows(env.db) if item[0]["country"] == "A")
    return DeliveryExpectation(content["instance_id"], env.db.database_mode, env.manager.generation,
        content["id"], user, current["status"], current["attempt_count"],
        current["lease"]["token"] if current["lease"] else None)


@pytest.mark.anyio
@pytest.mark.parametrize("accepted", [False, True])
async def test_restart_recovers_only_expired_dead_boot_claim(world, accepted):
    env = world
    old = env.worker._service(env.db, 0).claim(expectation(env), lease_seconds=120).expectation
    if accepted:
        env.calls.append({"chat_id": 101, "text": "hypothetically accepted"})
    # Simulate process restart from disk, retaining only the OS ownership proof.
    env.db._process_ownership.close()
    db = Database(path=env.db.path, remote_mirror=None, process_owned=True)
    manager = RuntimeDatabaseManager(db, env.manager.bootstrap_config, RuntimeConfig(
        env.manager.runtime.config, db, I18nManager(env.manager.runtime.config)))
    worker = NotificationWorker(manager, send=env.worker.send, render=env.adapter.render,
        clock=env.clock, monotonic=env.mono, random_source=lambda: 0)
    assert manager.notifications.boot_id != env.manager.notifications.boot_id
    assert manager.notifications.is_active(worker_boot_id=old.claim_token, claim_token="unknown") is False
    env.db, env.manager, env.worker = db, manager, worker
    await tick(env)  # unexpired A held; B may send
    assert row(env)["status"] == "claimed"
    env.clock.now += 120
    env.mono.now += 120
    await tick(env)
    assert row(env)["status"] == "retry_wait"
    with pytest.raises(DeliveryConflict):
        worker._service(db, 0).confirm(old, message_ids=(999,))
    env.clock.now += 5
    await tick(env)
    assert row(env)["status"] == "confirmed"


class BlockedSend:
    def __init__(self, *, resistant=False):
        self.entered, self.cancelled, self.release = asyncio.Event(), asyncio.Event(), asyncio.Event()
        self.resistant = resistant
        self.calls = []
    async def __call__(self, **kwargs):
        self.calls.append(kwargs)
        self.entered.set()
        try:
            await self.release.wait()
        except asyncio.CancelledError:
            self.cancelled.set()
            if not self.resistant:
                raise
            await self.release.wait()
        return len(self.calls)


@pytest.mark.anyio
@pytest.mark.parametrize("operation", ["switch", "replace", "delete", "unregister", "transfer", "overwrite", "shutdown"])
async def test_blocked_send_controls_drain_before_conflicting_publication(world, operation):
    env = world
    send = BlockedSend()
    env.worker.send = send
    await env.worker.scan()
    await send.entered.wait()
    # Gameplay and lock acquisition remain available throughout network waits.
    async with asyncio.timeout(1):
        async with env.manager.lock:
            env.db.update_global({"temperature": 2})
    before = env.db.path.read_bytes()
    def mutate():
        if operation == "switch":
            env.manager.switch(env.app, actor_user_id=900, mode="testing")
        elif operation == "replace":
            env.db.replace_data(env.db.snapshot(), event_mode="recovery")
        elif operation == "delete":
            env.db.delete_country("A")
        elif operation == "unregister":
            env.db.commit(lambda state: state["players"]["101"].update(registered=False))
        elif operation == "transfer":
            env.db.replace_player_countries(101, ["B"])
        elif operation == "overwrite":
            replacement = env.db.snapshot()["countries"]["A"]
            replacement["players"] = []
            env.db.create_country("A", replacement)
    if operation != "shutdown":
        with pytest.raises(NotificationBusy):
            mutate()
        assert env.db.path.read_bytes() == before
        async with env.manager.notifications.control():
            assert send.cancelled.is_set()
            assert not env.manager.notifications.tasks
            mutate()
    else:
        await env.worker.stop()
        assert send.cancelled.is_set() and env.manager.notifications.stopping
    if operation not in {"switch", "replace", "shutdown"}:
        assert row(env)["status"] == "revoked"
    if operation == "replace":
        ext = env.db.snapshot()["private_notifications"]
        assert not ext["groups"] and not ext["cutovers"]
        assert env.db.snapshot()["private_notification_archives"]
    if operation == "switch":
        assert env.manager.mode == "testing"
        assert row(env)["status"] == "retry_wait"
    assert len(send.calls) == 1


@pytest.mark.anyio
async def test_resistant_request_repeated_drain_timeout_never_publishes_or_recovers(world):
    env = world
    send = BlockedSend(resistant=True)
    env.worker.send = send
    env.manager.notifications.drain_timeout = .02
    await env.worker.scan()
    await send.entered.wait()
    for _ in range(2):
        with pytest.raises(NotificationBusy):
            async with env.manager.notifications.control():
                pytest.fail("drain did not prove termination")
        assert env.manager.active is env.db
        assert not env.manager.notifications.admission_open
        env.clock.now += 1000
        await env.worker.scan()
        assert row(env)["status"] == "claimed"
        assert len(send.calls) == 1
    send.release.set()
    await settle(env)
    assert row(env)["status"] == "retry_wait"
    assert not env.manager.notifications.tasks


@pytest.mark.anyio
async def test_authority_removed_between_pages_revoked_and_cannot_return(world):
    env = world
    between = asyncio.Event()
    env.worker.render = lambda *args: ["p1", "p2"]
    async def pace(seconds):
        if seconds < 2:
            between.set()
        await asyncio.Event().wait()
    env.worker.sleep = pace
    await env.worker.scan()
    await between.wait()
    async with env.manager.notifications.control():
        env.db.unassign_player(101)
        env.db.add_player_country(101, "A")
    assert len(env.calls) == 1
    assert row(env)["status"] == "revoked" and row(env)["message_ids"] == [1]
    env.worker.sleep = asyncio.sleep
    env.worker.settings = replace(env.worker.settings, pace_seconds=0)
    await tick(env)
    assert len([call for call in env.calls if call["chat_id"] == 101]) == 1


@pytest.mark.anyio
async def test_country_delete_recreate_same_key_before_scan_stays_revoked(world):
    env = world
    old = env.db.snapshot()["countries"]["A"]
    old["players"] = []
    with env.db.batch_update():
        env.db.delete_country("A")
        env.db.create_country("A", old)
        env.db.add_player_country(101, "A")
    await tick(env)
    assert row(env)["status"] == "revoked"
    assert all(call["chat_id"] != 101 for call in env.calls)


@pytest.mark.anyio
async def test_normal_testing_showcase_normal_dormancy_and_language_isolation(world):
    env = world
    normal_bytes = env.db.path.read_bytes()
    for mode in ("testing", "showcase"):
        async with env.manager.notifications.control():
            env.manager.switch(env.app, actor_user_id=900, mode=mode)
        await tick(env)
        assert env.db.path.read_bytes() == normal_bytes and not env.calls
        sandbox = env.manager.active
        # All activation and data here is synthetic temporary storage.
        sandbox.create_country("Synthetic", {"resources": {"money": 30}, "players": []})
        sandbox.register_player(103)
        sandbox.add_player_country(103, "Synthetic")
        sandbox.set_enable_i18n(True)
        sandbox.set_player_language(103, "uk")
        activate(sandbox)
        sandbox.update_global({"tension": 25})
        env.clock.now = max(env.clock.now, max(row["created_at"] for _, _, row in rows(sandbox)))
        await tick(env)
        assert env.calls[-1]["chat_id"] == 103 and "Спрацював" in env.calls[-1]["text"]
        env.calls.clear()
        env.mono.now += 1
    async with env.manager.notifications.control():
        env.manager.switch(env.app, actor_user_id=900, mode="normal")
    await tick(env)
    assert env.calls[-1]["chat_id"] == 101 and "threshold" in env.calls[-1]["text"]


@pytest.mark.anyio
async def test_claim_pending_switch_and_duplicate_worker_fences(world):
    env = world
    with pytest.raises(DeliveryConflict):
        NotificationWorker(env.manager, send=env.worker.send, render=env.worker.render)
    # Switch immediately after durable claim/registration, before task first runs.
    await env.worker.scan()
    async with env.manager.notifications.control():
        env.manager.switch(env.app, actor_user_id=900, mode="testing")
    assert not env.calls
    assert row(env)["status"] in {"claimed", "pending"}


@pytest.mark.anyio
async def test_deadline_lease_renewal_and_live_expired_claim_not_stolen(world):
    env = world
    send = BlockedSend()
    env.worker.send = send
    env.worker.settings = replace(env.worker.settings, request_seconds=.06, renewal_seconds=.01)
    await env.worker.scan()
    await send.entered.wait()
    env.clock.now += 121
    await asyncio.sleep(.025)
    assert row(env)["lease"]["expires_at"] >= env.clock.now + 120
    await env.worker.scan()
    await settle(env)
    assert send.cancelled.is_set() and len(send.calls) == 1
    assert row(env)["last_error"]["code"] == "timeout"


@pytest.mark.anyio
async def test_clock_regression_and_unsupported_extension_are_inert(world):
    env = world
    await tick(env)
    env.clock.now -= 1
    before = env.db.path.read_bytes()
    await tick(env)
    assert env.worker.diagnostics["clock_regression"] and env.db.path.read_bytes() == before
    env.clock.now += 1
    # Inject persisted malformed/unsupported extension, preserving its evidence.
    state = env.db.snapshot()
    state["private_notifications"]["schema_version"] = 99
    env.db._store.save(state); env.db._data = state
    before = env.db.path.read_bytes()
    await tick(env)
    assert env.worker.diagnostics["unsupported_or_malformed"] and env.db.path.read_bytes() == before
    assert env.worker.inspect()["states"] == {}


def test_foreign_boot_requires_ownership_proof_and_lock_path_safety(world, tmp_path):
    env = world
    coordinator = env.manager.notifications
    assert coordinator.is_active(worker_boot_id="boot:"+"f"*32, claim_token="missing") is False
    coordinator.ownership = None
    assert coordinator.is_active(worker_boot_id="boot:"+"f"*32, claim_token="missing") is None
    with pytest.raises(RuntimeError):
        env.worker.start()
    with pytest.raises(ProcessOwnershipError):
        DatabaseSetOwnership(env.db.path.parent)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / ".bot-instance.lock")
    link_directory = tmp_path / "unsafe"
    link_directory.mkdir()
    (link_directory / ".bot-instance.lock").symlink_to(link)
    with pytest.raises(OSError):
        DatabaseSetOwnership(link_directory)


def test_second_process_fails_before_database_load_and_abnormal_exit_unlocks(tmp_path):
    directory = tmp_path / "owned"
    owner = DatabaseSetOwnership(directory)
    script = "from pathlib import Path; from bot.database import Database; Database(path=Path(__import__('sys').argv[1])/'normal.json',remote_mirror=None,process_owned=True)"
    result = subprocess.run([sys.executable, "-c", script, str(directory)], capture_output=True)
    assert result.returncode != 0 and not (directory / "normal.json").exists()
    owner.close()
    script = "from pathlib import Path; import os; from bot.process_ownership import DatabaseSetOwnership; lock=DatabaseSetOwnership(Path(__import__('sys').argv[1])); os._exit(7)"
    result = subprocess.run([sys.executable, "-c", script, str(directory)], capture_output=True)
    assert result.returncode == 7
    restarted = DatabaseSetOwnership(directory)
    assert restarted.held
    restarted.close()


@pytest.mark.anyio
@pytest.mark.parametrize("exception,kind,code", [
    (TimedOut("private"), "ambiguous", "timeout"), (NetworkError("private"), "ambiguous", "connection_lost"),
    (RetryAfter(8000), "rate", "rate_limited"),
    (Forbidden("Forbidden: bot was blocked by the user"), "permanent", "bot_blocked"),
    (Forbidden("user is deactivated"), "permanent", "invalid_destination"),
    (BadRequest("Chat not found"), "permanent", "invalid_destination"),
    (BadRequest("Can't parse entities: private"), "rendering", "rendering_invalid"),
    (BadRequest("unknown private"), "ambiguous", "unknown_acceptance"),
    (Forbidden("unknown private"), "global", "unknown_acceptance"),
    (InvalidToken("private"), "global", "unknown_acceptance"),
    (TelegramError("private"), "ambiguous", "unknown_acceptance"),
    (RuntimeError("private"), "ambiguous", "unknown_acceptance"),
])
async def test_actual_ptb_exception_classification_and_no_inner_retries(world, exception, kind, code):
    env = world
    env.app.bot.send_message.side_effect = exception
    with pytest.raises(SendFailure) as caught:
        await env.adapter.send(chat_id=101, text="private content")
    assert (caught.value.kind, caught.value.code) == (kind, code)
    assert "private" not in str(caught.value)
    env.app.bot.send_message.assert_awaited_once()
    assert env.app.bot.send_message.call_args.kwargs["rate_limit_args"] == 0


@pytest.mark.anyio
async def test_changed_language_retry_and_html_paging_do_not_disclose_sources(world):
    env = world
    env.worker.send = AsyncMock(side_effect=SendFailure("ambiguous", "timeout"))
    await tick(env)
    assert "threshold" in env.worker.send.call_args.kwargs["text"]
    env.db.set_player_language(101, "uk")
    env.db.unassign_player(102)
    env.clock.now += 5; env.mono.now += 5
    env.worker.send = AsyncMock(return_value=123)
    await tick(env)
    assert "Спрацював" in env.worker.send.call_args.kwargs["text"]
    content = next(content for content, user, _ in rows(env.db) if user == 101)
    content = deepcopy(content)
    content["country"] = "<b>Country & secret</b>"
    content["changes"] = content["changes"] * 200
    pages = env.adapter.render(content, env.db, 101)
    assert len(pages) > 1
    assert all("&lt;b&gt;" in page or index > 0 for index, page in enumerate(pages))
    for page in pages:
        assert len(page.encode("utf-16-le")) // 2 <= 4096
        assert "Частина" in page and "Сповіщення" in page
        assert "cause_id" not in page and "wt_threshold:" not in page
        assert "101" not in page and "requested_delta" not in page


@pytest.mark.anyio
async def test_wrapped_identity_update_drains_outside_lock_and_rechecks_authority(world):
    env = world
    send = BlockedSend()
    env.worker.send = send
    await env.worker.scan(); await send.entered.wait()
    context = SimpleNamespace(application=env.app, user_data={})
    @serialized_database_update
    async def handle_callback(update, context):
        assert env.manager.lock.locked()
        assert send.cancelled.is_set()
        env.manager.switch(env.app, actor_user_id=900, mode="testing")
    update = SimpleNamespace(callback_query=SimpleNamespace(data="sysadmin:test_mode:confirm"))
    await asyncio.wait_for(handle_callback(update, context), 1)
    assert env.manager.mode == "testing" and not env.manager.notifications.tasks


@pytest.mark.anyio
@pytest.mark.parametrize("change", ["unregister", "ownership", "delete", "transfer"])
async def test_pending_authorization_loss_is_terminal_new_owners_get_no_old_notice(world, change):
    env = world
    if change == "unregister":
        env.db.commit(lambda state: state["players"]["101"].update(registered=False))
    elif change == "ownership":
        env.db.unassign_player(101)
    elif change == "delete":
        env.db.delete_country("A")
    else:
        env.db.unassign_player(101)
        env.db.add_player_country(900, "A")  # privilege never inherits older content
    await tick(env)
    assert row(env)["status"] == "revoked" and row(env)["attempt_count"] == 0
    assert all(call["chat_id"] not in {101, 900, 901} for call in env.calls)


@pytest.mark.anyio
async def test_multi_country_controllers_only_frozen_electorate_and_exact_countries(world):
    env = world
    env.db.add_player_country(101, "B")
    env.db.update_global({"tension": 75})
    env.clock.now = max(row["created_at"] for _, _, row in rows(env.db))
    for _ in range(12):
        await tick(env)
        env.mono.now += 1
    assert all(row["status"] == "confirmed" for _, _, row in rows(env.db))
    messages = [call["text"] for call in env.calls if call["chat_id"] == 101]
    assert any("Country: B" in message and "75" in message for message in messages)
    assert not any("Country: B" in message and "threshold 25 fired" in message for message in messages)
    assert all(call["chat_id"] in {101, 102} for call in env.calls)


@pytest.mark.anyio
async def test_reset_active_sandbox_drains_and_disables_imported_notifications(world):
    env = world
    env.manager.switch(env.app, actor_user_id=900, mode="testing")
    sandbox = env.manager.active
    sandbox.replace_data(env.db.snapshot())
    activate(sandbox)
    sandbox.update_global({"tension": 75})
    env.clock.now = max(row["created_at"] for _, _, row in rows(sandbox))
    send = BlockedSend()
    env.worker.send = send
    await env.worker.scan(); await send.entered.wait()
    before = sandbox.path.read_bytes()
    with pytest.raises(NotificationBusy):
        env.manager.reset_sandbox(env.app, mode="testing", actor_user_id=900)
    assert sandbox.path.read_bytes() == before
    async with env.manager.notifications.control():
        backup = env.manager.reset_sandbox(env.app, mode="testing", actor_user_id=900)
    assert backup.exists() and "private_notifications" in json.loads(backup.read_text())
    assert not sandbox.snapshot()["private_notifications"]["cutovers"]
    assert not sandbox.snapshot()["private_notifications"]["groups"]
    assert len(send.calls) == 1


@pytest.mark.anyio
async def test_current_boot_live_task_unknown_foreign_and_duplicate_manager_fail_closed(world):
    env = world
    send = BlockedSend()
    env.worker.send = send
    await env.worker.scan(); await send.entered.wait()
    expected = expectation(env)
    coordinator = env.manager.notifications
    assert coordinator.is_active(worker_boot_id=coordinator.boot_id, claim_token=expected.claim_token) is True
    env.clock.now += 200
    with pytest.raises(DeliveryConflict):
        env.worker._service(env.db, 0).recover_abandoned(expected, retry_seconds=5)
    with pytest.raises(ValueError):
        RuntimeDatabaseManager(env.db, env.manager.bootstrap_config, env.manager.runtime)
    async with coordinator.control():
        pass
    assert coordinator.is_active(worker_boot_id=coordinator.boot_id, claim_token=expected.claim_token) is False


@pytest.mark.anyio
async def test_request_returns_success_id_after_cancellation_keeps_ambiguous_evidence(world):
    env = world
    send = BlockedSend(resistant=True)
    env.worker.send = send
    await env.worker.scan(); await send.entered.wait()
    async def control():
        async with env.manager.notifications.control():
            env.db.unassign_player(101)
    operation = asyncio.create_task(control())
    await send.cancelled.wait()
    assert env.db.is_player_registered(101) and env.db.get_player_countries(101) == ["A"]
    send.release.set()
    await operation
    assert row(env)["status"] == "revoked"
    assert row(env)["message_ids"] == [1] and row(env)["ambiguous_delivery"]


@pytest.mark.anyio
async def test_legacy_no_cutover_start_stop_and_no_historical_backfill(world):
    env = world
    state = env.db.snapshot()
    state.pop("private_notifications")
    env.db.replace_data(state)  # prior queue is archived; fresh cutover disabled
    before = env.db.path.read_bytes()
    env.worker.start()
    await asyncio.sleep(.01)
    assert not env.calls and env.db.path.read_bytes() == before
    assert env.worker.inspect()["running"]
    await env.worker.stop()
    assert not env.worker.inspect()["running"]
    assert env.db.path.read_bytes() == before


@pytest.mark.anyio
async def test_mutation_save_failure_rolls_back_revocation_and_batch_scratch(world, monkeypatch):
    env = world
    original, disk = env.db.snapshot(), env.db.path.read_bytes()
    save = env.db._store.save
    monkeypatch.setattr(env.db._store, "save", lambda *a, **k: (_ for _ in ()).throw(OSError("secret")))
    with pytest.raises(OSError):
        with env.db.batch_update():
            env.db.unassign_player(101)
            env.db.add_player_country(101, "A")
    assert env.db.snapshot() == original and env.db.path.read_bytes() == disk
    assert not any(key.startswith("_notification_") for key in env.db.snapshot())
    monkeypatch.setattr(env.db._store, "save", save)
    await tick(env)
    assert row(env)["status"] == "confirmed"


def test_renderer_truthful_deltas_pools_thresholds_manual_and_live_pricing(world):
    env = world
    content = deepcopy(next(content for content, _, _ in rows(env.db) if content["country"] == "A"))
    content["changes"] = [dict(content["changes"][0], resource="divisions", pool="aggregate", applied_delta=20,
                              requested_delta=20),
                          dict(content["changes"][0], resource="money", applied_delta=20, requested_delta=20),
                          dict(content["changes"][0], resource="money", applied_delta=-20, requested_delta=-20),
                          dict(content["changes"][0], resource="money", applied_delta=0, requested_delta=-100)]
    content["source_metadata"]["building_base_increment_at_firing"] = 99999
    content["source_metadata"]["firing"] = "manual"
    state = env.db.snapshot()
    state["global_variables"]["tension"] = 50
    env.db._data = state  # presentation-only synthetic state, never gameplay replay
    english = "\n".join(env.adapter.render(content, env.db, 101))
    assert english.count("Divisions") == 1 and "counted once" in english
    assert "+20" in english and "-20" in english and "-100" not in english
    assert "manually" in english and "+50" in english and "99999" not in english
    assert "World War state" in english
    env.db._data["world_war"] = 1
    assert english == "\n".join(env.adapter.render(content, env.db, 101))
    env.db.set_player_language(101, "uk")
    ukrainian = "\n".join(env.adapter.render(content, env.db, 101))
    assert "Дивізії" in ukrainian and "вручну" in ukrainian and "поза лімітом" in ukrainian
    assert "🪖" in ukrainian and "+50" in ukrainian


def test_retry_jitter_bounds_and_approved_defaults(world):
    worker = world.worker
    assert worker.settings == WorkerSettings(2, 50, 30, 120, 30, 1)
    worker.random = lambda: 1
    assert worker.retry_delay(1) == 6 and worker.retry_delay(2) == 12
    assert worker.retry_delay(11) == 3600 and worker.retry_delay(1000000) == 3600


@pytest.mark.anyio
async def test_no_writes_for_ineligible_backlog_and_one_admitted_task(world, monkeypatch):
    env = world
    env.db.unassign_player(102)
    env.worker.send = AsyncMock(side_effect=SendFailure("temporary", "network_unavailable"))
    await tick(env)
    before = env.db.path.read_bytes()
    save = AsyncMock()  # must never be invoked, not even as a coroutine
    monkeypatch.setattr(env.db._store, "save", save)
    for _ in range(4):
        await env.worker.scan()
    save.assert_not_called()
    assert env.db.path.read_bytes() == before


@pytest.mark.anyio
async def test_failed_control_does_not_reopen_unsafe_gate_or_mutate_on_stale_authority(world):
    env = world
    send = BlockedSend()
    env.worker.send = send
    await env.worker.scan(); await send.entered.wait()
    generation = env.manager.generation
    with pytest.raises(ValueError):
        async with env.manager.notifications.control():
            env.manager.switch(env.app, actor_user_id=101, mode="testing")
    assert env.manager.active is env.db and env.manager.generation == generation
    assert env.manager.notifications.admission_open and not env.manager.notifications.tasks
    assert send.cancelled.is_set()


@pytest.mark.anyio
async def test_slow_claim_write_keeps_event_loop_live_and_cancel_waits_for_real_write(world, monkeypatch):
    from threading import Event
    env = world
    entered, release = Event(), Event()
    save = env.db._store.save
    def slow(data, **kwargs):
        entered.set()
        assert release.wait(2)
        return save(data, **kwargs)
    monkeypatch.setattr(env.db._store, "save", slow)
    scan = asyncio.create_task(env.worker.scan())
    assert await asyncio.to_thread(entered.wait, 1)
    scan.cancel()
    await asyncio.sleep(.01)
    assert not scan.done() and env.manager.lock.locked()
    assert not env.calls
    release.set()
    with pytest.raises(asyncio.CancelledError):
        await scan
    assert row(env)["status"] == "claimed"  # recoverable crash-before-send audit
    assert not env.calls and not env.manager.notifications.tasks


@pytest.mark.anyio
async def test_slow_ack_write_cannot_be_overtaken_by_mode_publication(world, monkeypatch):
    from threading import Event
    env = world
    entered, release = Event(), Event()
    save = env.db._store.save
    def slow(data, **kwargs):
        ext = data["private_notifications"]
        confirmed = any(row["status"] == "confirmed" for group in ext["groups"].values()
                        for row in group["transport"]["recipients"].values())
        if confirmed:
            entered.set()
            assert release.wait(2)
        return save(data, **kwargs)
    monkeypatch.setattr(env.db._store, "save", slow)
    await env.worker.scan()
    assert await asyncio.to_thread(entered.wait, 1)
    async def switch():
        async with env.manager.notifications.control():
            env.manager.switch(env.app, actor_user_id=900, mode="testing")
    operation = asyncio.create_task(switch())
    await asyncio.sleep(.01)
    assert not operation.done() and env.manager.active is env.db
    release.set()
    await asyncio.wait_for(operation, 1)
    assert row(env)["status"] == "confirmed" and env.manager.mode == "testing"
    assert len(env.calls) == 1


def test_failed_constructor_releases_lock_even_while_exception_traceback_is_alive(tmp_path, monkeypatch):
    from bot.persistence import JsonStore
    monkeypatch.setattr(JsonStore, "restore", lambda *a, **k: (_ for _ in ()).throw(ValueError("synthetic")))
    try:
        Database(path=tmp_path / "normal.json", remote_mirror=None, process_owned=True)
    except ValueError:
        owner = DatabaseSetOwnership(tmp_path)
        assert owner.held
        owner.close()
    else:
        pytest.fail("failure injection was not reached")


def test_competing_composition_fails_before_audit_remote_restore_or_telegram(tmp_path, monkeypatch):
    main = importlib.import_module("bot.main")
    owner = DatabaseSetOwnership(tmp_path)
    monkeypatch.setattr("bot.database.DATA_PATH", tmp_path / "normal.json")
    forbidden = lambda *a, **k: (_ for _ in ()).throw(AssertionError("must fail before startup effects"))
    monkeypatch.setattr(main, "configure_game_logger", forbidden)
    monkeypatch.setattr("bot.database.R2Storage.from_env", forbidden)
    try:
        with pytest.raises(ProcessOwnershipError):
            main.build_application(BotConfig(bot_token="123:offline"))
        assert not (tmp_path / "normal.json").exists()
    finally:
        owner.close()


def test_composition_failure_releases_database_set_ownership(tmp_path, monkeypatch):
    main = importlib.import_module("bot.main")
    monkeypatch.setattr(main, "Database", lambda **kwargs: Database(
        path=tmp_path / "normal.json", remote_mirror=None, **kwargs))
    monkeypatch.setattr(main, "_ensure_app_log_handler", lambda: None)
    monkeypatch.setattr(main, "configure_game_logger", lambda: (_ for _ in ()).throw(ValueError("synthetic")))
    with pytest.raises(ValueError):
        main.build_application(BotConfig(bot_token="123:offline"))
    owner = DatabaseSetOwnership(tmp_path)
    assert owner.held
    owner.close()


@pytest.mark.anyio
async def test_returned_controller_gets_new_same_transaction_notices_but_never_old_ones(world):
    env = world
    with env.db.batch_update():
        env.db.unassign_player(101)
        env.db.add_player_country(101, "A")
        env.db.update_global({"tension": 75})
    group_rows = [(content, current) for content, user, current in rows(env.db)
                  if user == 101 and content["country"] == "A"]
    assert any(content["source_metadata"]["threshold"] == 25 and current["status"] == "revoked"
               for content, current in group_rows)
    assert any(content["source_metadata"]["threshold"] == 75 and current["status"] == "pending"
               for content, current in group_rows)
    env.clock.now = max(current["created_at"] for _, _, current in rows(env.db))
    for _ in range(8):
        await tick(env)
        env.mono.now += 1
    notices = [call["text"] for call in env.calls if call["chat_id"] == 101]
    assert any("threshold 75 fired" in notice for notice in notices)
    assert not any("threshold 25 fired" in notice for notice in notices)


def test_retirement_evidence_never_consumes_unknown_persisted_root_fields(world):
    env = world
    unknown = {"_notification_retired_countries": {"future": "opaque"},
               "_notification_revoked_edges": "unrelated legacy data"}
    env.db.commit(lambda state: state.update(deepcopy(unknown)))
    with env.db.batch_update():
        env.db.unassign_player(101)
        env.db.add_player_country(101, "A")
    assert all(env.db.snapshot()[key] == value for key, value in unknown.items())
    restored = Database(path=env.db.path, remote_mirror=None).snapshot()
    assert all(restored[key] == value for key, value in unknown.items())
    assert row(env)["status"] == "revoked"


@pytest.mark.anyio
async def test_deferred_identity_loss_is_fenced_without_persisting_scratch_or_early_send(world):
    env = world
    before = env.db.path.read_bytes()
    env.db.commit(lambda state: state["players"]["101"].update(countries=[]), defer_sync=True)
    await env.worker.scan()
    assert env.db.path.read_bytes() == before and not env.calls
    assert env.db._notification_changes[1] == {("A", 101)}
    env.db.commit(lambda state: state["players"]["101"].update(countries=["A"]))
    assert row(env)["status"] == "revoked"
    assert env.db._notification_changes == (set(), set())
    await tick(env)
    assert all(call["chat_id"] != 101 for call in env.calls)


@pytest.mark.anyio
async def test_rate_cooldown_survives_restart_clock_regression_for_other_recipients(world):
    env = world
    env.clock.now += 100
    env.worker.send = AsyncMock(side_effect=SendFailure("rate", "rate_limited", 7200))
    await tick(env)
    assert row(env)["status"] == "retry_wait"
    env.clock.now -= 100
    env.worker._last_wall = None  # Fresh process has no monotonic/wall observations.
    before = env.db.path.read_bytes()
    await tick(env)
    assert env.worker.diagnostics["clock_regression"]
    assert env.worker.send.await_count == 1
    assert row(env, "B", 102)["attempt_count"] == 0
    assert env.db.path.read_bytes() == before


def test_runner_failure_does_not_release_ownership_while_worker_is_still_live(world, monkeypatch):
    env = world
    main = importlib.import_module("bot.main")
    env.worker.runner = SimpleNamespace(done=lambda: False)
    env.app.run_polling = lambda **kwargs: (_ for _ in ()).throw(RuntimeError("synthetic runner failure"))
    monkeypatch.setattr(main, "load_config", lambda path: env.manager.bootstrap_config)
    monkeypatch.setattr(main, "build_application", lambda config: (env.db, env.app))
    monkeypatch.setenv("PC_MODE", "true")
    try:
        with pytest.raises(RuntimeError):
            main.main()
        assert env.db._process_ownership.held
    finally:
        env.worker.runner = None
