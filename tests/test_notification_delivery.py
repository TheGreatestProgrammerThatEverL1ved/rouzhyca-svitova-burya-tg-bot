"""G10b1 transport state only. Every outcome is synthetic; no Telegram requests."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path
from threading import Barrier
from unittest.mock import AsyncMock, Mock

import pytest

from bot.application.notification_delivery import DeliveryExpectation, NotificationDeliveryService
from bot.application.notification_maintenance import NotificationMaintenanceService
from bot.database import Database
from bot.domain.notification_delivery import ALLOWED, DeliveryClockError, DeliveryConflict, DeliveryOperation
from bot.domain.private_notifications import DELIVERY_STATES, NotificationValidationError, validate_extension

BOOT = "boot:" + "a" * 32
NEW_BOOT = "boot:" + "b" * 32


class Clock:
    def __init__(self, now):
        self.now = now

    def __call__(self):
        return self.now


class Tasks:
    def __init__(self):
        self.active = False
        self.queries = []

    def is_active(self, **identity):
        self.queries.append(identity)
        return self.active


@pytest.fixture(autouse=True)
def no_telegram(monkeypatch):
    send = AsyncMock(side_effect=AssertionError("Telegram must never be called"))
    request = AsyncMock(side_effect=AssertionError("Telegram network API must never be called"))
    monkeypatch.setattr("telegram.Bot.send_message", send)
    monkeypatch.setattr("telegram.Bot._do_post", request)
    yield
    send.assert_not_called()
    request.assert_not_called()


@pytest.fixture
def world(tmp_path):
    return make_world(tmp_path)


def make_world(tmp_path, mode="normal"):
    db = Database(path=tmp_path / (mode + ".json"), database_mode=mode, remote_mirror=None)
    for country in ("A", "B"):
        db.create_country(country, {"resources": {"money": 40}, "players": [], "modifiers": {},
                                    "extra_resources": {}, "disabled_resources": [], "deals": []})
    db.commit(lambda state: state.update(sysadmins=[900], admins=[901]))
    for user, country in ((101, "A"), (102, "B")):
        db.register_player(user)
        db.add_player_country(user, country)
    NotificationMaintenanceService(db).activate_wt(
        actor_user_id=900, target_path=db.path, target_mode=mode,
        expected_instance_id=None, expected_cutover=None)
    db.update_global({"tension": 25})
    ext = db.snapshot()["private_notifications"]
    group = next(group for group in ext["groups"].values() if group["content"]["country"] == "A")
    clock, tasks = Clock(group["content"]["created_at"]), Tasks()
    service = NotificationDeliveryService(db, worker_boot_id=BOOT, generation=7, live_tasks=tasks, clock=clock)
    expected = DeliveryExpectation(ext["instance_id"], mode, 7, group["content"]["id"], 101, "pending", 0, None)
    return db, service, clock, tasks, expected


def row(db, expected):
    return db.snapshot()["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"][str(expected.recipient_id)]


def preserved(db):
    return db.snapshot(), db.path.read_bytes()


def unchanged(db, before):
    assert preserved(db) == before


def invoke(service, expected, operation):
    return {
        DeliveryOperation.CLAIM: lambda: service.claim(expected, lease_seconds=120),
        DeliveryOperation.RENEW: lambda: service.renew(expected, lease_seconds=120),
        DeliveryOperation.CONFIRM: lambda: service.confirm(expected, message_ids=(41, 42)),
        DeliveryOperation.TEMPORARY: lambda: service.temporary_failure(expected, retry_seconds=10),
        DeliveryOperation.AMBIGUOUS: lambda: service.ambiguous_failure(expected, retry_seconds=10),
        DeliveryOperation.RATE_LIMIT: lambda: service.rate_limit(expected, retry_after_seconds=10),
        DeliveryOperation.PERMANENT: lambda: service.permanent_failure(expected, error_code="bot_blocked"),
        DeliveryOperation.SUSPEND: lambda: service.suspend(expected, actor_user_id=900),
        DeliveryOperation.REVOKE: lambda: service.revoke(expected),
        DeliveryOperation.RECOVER: lambda: service.recover_abandoned(expected, retry_seconds=10),
        DeliveryOperation.RESUME: lambda: service.resume(expected, actor_user_id=900, retry_seconds=10),
        DeliveryOperation.QUARANTINE: lambda: service.quarantine(expected, actor_user_id=900),
        DeliveryOperation.NOT_SENT: lambda: service.release_not_sent(expected),
    }[operation]()


def reach(world, status):
    db, service, clock, tasks, expected = world
    if status in {"claimed", "confirmed", "retry_wait", "permanent_failed"}:
        expected = service.claim(expected, lease_seconds=120).expectation
        if status != "claimed":
            operation = {"confirmed": DeliveryOperation.CONFIRM, "retry_wait": DeliveryOperation.TEMPORARY,
                         "permanent_failed": DeliveryOperation.PERMANENT}[status]
            expected = invoke(service, expected, operation).expectation
    elif status == "suspended":
        expected = service.suspend(expected, actor_user_id=900).expectation
    elif status == "quarantined":
        expected = service.quarantine(expected, actor_user_id=900).expectation
    elif status == "revoked":
        db.commit(lambda state: state["players"]["101"].update(registered=False))
        expected = service.revoke(expected).expectation
    return expected


# Fixed specification matrix, independent of the implementation's ALLOWED table.
LEGAL = {
    "claim": {"pending", "retry_wait"}, "renew": {"claimed"}, "confirm": {"claimed"},
    "temporary": {"claimed"}, "ambiguous": {"claimed"}, "rate_limit": {"claimed"},
    "permanent": {"claimed"}, "suspend": {"pending", "retry_wait", "claimed"},
    "revoke": {"pending", "retry_wait", "claimed", "suspended", "permanent_failed"},
    "recover": {"claimed"}, "resume": {"suspended", "permanent_failed"},
    "quarantine": {"pending", "retry_wait", "suspended", "permanent_failed"}, "not_sent": {"claimed"},
}


@pytest.mark.parametrize("status", sorted(DELIVERY_STATES))
@pytest.mark.parametrize("operation", list(DeliveryOperation), ids=lambda op: op.value)
def test_transition_matrix_is_atomic_durable_and_gameplay_independent(world, monkeypatch, status, operation):
    db, service, clock, tasks, _ = world
    expected = reach(world, status)
    clock.now += 200
    if operation == DeliveryOperation.REVOKE:
        db.commit(lambda state: state["players"]["101"].update(registered=False))
    before = preserved(db)
    for method in ("commit", "_write", "_flush_outer_transaction"):
        monkeypatch.setattr(db, method, Mock(side_effect=AssertionError("gameplay path")))
    monkeypatch.setattr("bot.application.private_notifications.project_wt_notifications", Mock(side_effect=AssertionError("capture")))
    monkeypatch.setattr("bot.application.triggers.dispatch_committed_sources", Mock(side_effect=AssertionError("Trigger")))
    monkeypatch.setattr("bot.database.apply_wt_transition", Mock(side_effect=AssertionError("WT")))
    assert ALLOWED[operation] == LEGAL[operation.value]
    if status not in LEGAL[operation.value]:
        with pytest.raises(DeliveryConflict):
            invoke(service, expected, operation)
        unchanged(db, before)
        return
    result = invoke(service, expected, operation)
    validate_extension(db.snapshot(), mode=expected.mode)
    # The ENTIRE aggregate is identical except the one addressed transport row.
    candidate = before[0]
    candidate["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"]["101"] = result.delivery
    assert db.snapshot() == candidate
    reloaded = Database(path=db.path, remote_mirror=None, database_mode=expected.mode)
    assert reloaded.snapshot() == db.snapshot()
    result.delivery["status"] = "external mutation"
    assert row(db, expected)["status"] != "external mutation"


def test_two_concurrent_claims_and_duplicate_attempts_have_one_durable_winner(world):
    db, service, clock, tasks, expected = world
    gate = Barrier(2)
    def claim():
        gate.wait(timeout=10)
        try:
            return service.claim(expected, lease_seconds=120)
        except DeliveryConflict:
            return None
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: claim(), range(2)))
    winner, = [result for result in results if result is not None]
    assert winner.delivery["attempt_count"] == 1
    assert row(db, expected) == winner.delivery
    before = preserved(db)
    with pytest.raises(DeliveryConflict):
        service.claim(expected, lease_seconds=120)
    unchanged(db, before)


def test_stale_ack_cannot_overwrite_new_claim_even_after_restart(world):
    db, service, clock, tasks, expected = world
    first = service.claim(expected, lease_seconds=10)
    clock.now += 10
    recovered = service.recover_abandoned(first.expectation, retry_seconds=5)
    clock.now += 5
    second = service.claim(recovered.expectation, lease_seconds=10)
    assert second.expectation.claim_token != first.expectation.claim_token
    assert second.delivery["attempt_count"] == 2
    before = preserved(db)
    for stale in (first.expectation, replace(second.expectation, claim_token=first.expectation.claim_token)):
        with pytest.raises(DeliveryConflict):
            service.confirm(stale, message_ids=(999,))
    unchanged(db, before)
    done = service.confirm(second.expectation, message_ids=(1000,))
    assert done.delivery["message_ids"] == [1000]
    with pytest.raises(DeliveryConflict):
        service.confirm(second.expectation, message_ids=(1000,))


@pytest.mark.parametrize("task_active", [True, None, False])
@pytest.mark.parametrize("new_boot", [False, True])
def test_lease_expiration_never_steals_known_live_or_unknown_task(world, task_active, new_boot):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    if new_boot:
        db = Database(path=db.path, remote_mirror=None)
        service = NotificationDeliveryService(db, worker_boot_id=NEW_BOOT, generation=8,
                                              live_tasks=tasks, clock=clock)
        expected = replace(claimed.expectation, generation=8)
    else:
        expected = claimed.expectation
    tasks.active = task_active
    clock.now += 9
    before = preserved(db)
    with pytest.raises(DeliveryConflict):
        service.recover_abandoned(expected, retry_seconds=5)
    unchanged(db, before)
    clock.now += 1
    if task_active is False:
        result = service.recover_abandoned(expected, retry_seconds=5)
        assert result.delivery["status"] == "retry_wait"
        assert result.delivery["ambiguous_delivery"] is True
        assert result.delivery["attempt_history"][-1]["outcome"] == "abandoned"
        assert result.delivery["attempt_count"] == 1
    else:
        with pytest.raises(DeliveryConflict, match="active or unknown"):
            service.recover_abandoned(expected, retry_seconds=5)
        unchanged(db, before)
    assert tasks.queries[-1] == {"worker_boot_id": BOOT, "claim_token": claimed.expectation.claim_token}


def test_lease_renewal_retains_token_and_extends_from_current_time_even_after_expiry(world):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    clock.now += 9
    renewed = service.renew(claimed.expectation, lease_seconds=10)
    assert renewed.expectation == claimed.expectation
    assert renewed.delivery["lease"]["expires_at"] == clock.now + 10
    shorter = service.renew(renewed.expectation, lease_seconds=1)
    assert shorter.delivery["lease"] == renewed.delivery["lease"]
    clock.now += 100
    tasks.active = True
    extended = service.renew(shorter.expectation, lease_seconds=10)
    assert extended.delivery["lease"]["expires_at"] == clock.now + 10
    assert extended.delivery["attempt_count"] == 1


@pytest.mark.parametrize("crash_point", ["before_send", "after_acceptance", "ack_save_failure"])
def test_restart_retries_unconfirmed_claims_without_inventing_success(world, monkeypatch, crash_point):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    hypothetical_ids = (78, 79) if crash_point != "before_send" else ()
    if crash_point == "ack_save_failure":
        with monkeypatch.context() as patch:
            patch.setattr(db._store, "save", Mock(side_effect=OSError("ack save")))
            before = preserved(db)
            with pytest.raises(OSError):
                service.confirm(claimed.expectation, message_ids=hypothetical_ids)
            unchanged(db, before)
    db = Database(path=db.path, remote_mirror=None)
    restarted = NotificationDeliveryService(db, worker_boot_id=NEW_BOOT, generation=0,
                                           live_tasks=tasks, clock=clock)
    expected = replace(claimed.expectation, generation=0)
    before = preserved(db)
    with pytest.raises(DeliveryConflict):
        restarted.confirm(expected, message_ids=(999,))
    unchanged(db, before)
    clock.now += 10
    recovered = restarted.recover_abandoned(expected, retry_seconds=5)
    assert recovered.delivery["confirmed_at"] is None
    assert recovered.delivery["message_ids"] == []
    clock.now += 5
    retried = restarted.claim(recovered.expectation, lease_seconds=10)
    done = restarted.confirm(retried.expectation, message_ids=(80, 81))
    assert done.delivery["message_ids"] == [80, 81]
    assert done.delivery["ambiguous_delivery"] is True  # Uncertainty remains historical evidence.
    assert [entry["outcome"] for entry in done.delivery["attempt_history"]] == ["abandoned", "confirmed"]


@pytest.mark.parametrize("failure,code,ambiguous", [
    ("temporary_failure", "service_unavailable", False),
    ("ambiguous_failure", "timeout", True),
])
def test_error_classification_due_schedule_and_later_success(world, failure, code, ambiguous):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    failed = getattr(service, failure)(claimed.expectation, retry_seconds=20, error_code=code)
    assert failed.delivery["last_error"] == {"code": code, "ambiguous": ambiguous, "at": clock.now}
    assert failed.delivery["ambiguous_delivery"] is ambiguous
    assert failed.delivery["lease"] is None
    clock.now += 19
    before = preserved(db)
    with pytest.raises(DeliveryConflict, match="not due"):
        service.claim(failed.expectation, lease_seconds=10)
    unchanged(db, before)
    clock.now += 1
    retried = service.claim(failed.expectation, lease_seconds=10)
    assert retried.delivery["attempt_count"] == 2
    confirmed = service.confirm(retried.expectation, message_ids=(50, 51))
    assert confirmed.delivery["confirmed_at"] == clock.now
    assert confirmed.delivery["last_error"] is None


def test_rate_limit_and_partial_page_evidence_are_durable(world):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    failed = service.rate_limit(claimed.expectation, retry_after_seconds=3600, message_ids=(31, 32))
    assert failed.delivery["next_attempt_at"] == clock.now + 3600
    assert failed.delivery["ambiguous_delivery"]
    assert failed.delivery["message_ids"] == [31, 32]
    clock.now += 3600
    retried = service.claim(failed.expectation, lease_seconds=10)
    confirmed = service.confirm(retried.expectation, message_ids=(33, 34))
    assert confirmed.delivery["message_ids"] == [31, 32, 33, 34]
    assert [item["message_ids"] for item in confirmed.delivery["attempt_history"]] == [[31, 32], [33, 34]]
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


@pytest.mark.parametrize("status", ["confirmed", "revoked", "quarantined"])
def test_no_automatic_or_operator_retry_of_terminal_records(world, status):
    db, service, clock, tasks, _ = world
    expected = reach(world, status)
    clock.now += 1000000
    before = preserved(db)
    for operation in (DeliveryOperation.CLAIM, DeliveryOperation.RECOVER, DeliveryOperation.RESUME):
        with pytest.raises(DeliveryConflict):
            invoke(service, expected, operation)
    unchanged(db, before)


@pytest.mark.parametrize("status", ["suspended", "permanent_failed"])
def test_audited_operator_recovery_preserves_attempts_and_requires_current_sysadmin_owner(world, status):
    db, service, clock, tasks, _ = world
    expected = reach(world, status)
    initial = row(db, expected)
    before = preserved(db)
    for actor in (101, 901, True):
        with pytest.raises(PermissionError):
            service.resume(expected, actor_user_id=actor, retry_seconds=5)
    unchanged(db, before)
    db.commit(lambda state: state["players"]["101"].update(registered=False))
    with pytest.raises(PermissionError):
        service.resume(expected, actor_user_id=900, retry_seconds=5)
    db.commit(lambda state: state["players"]["101"].update(registered=True))
    result = service.resume(expected, actor_user_id=900, retry_seconds=5)
    assert result.delivery["attempt_history"] == initial["attempt_history"]
    assert result.delivery["operator_actions"][:-1] == initial["operator_actions"]
    assert result.delivery["operator_actions"][-1] == {
        "action": "resume", "actor_user_id": 900, "at": clock.now,
        "reason": initial["last_error"]["code"], "expected_status": status,
        "expected_attempt_count": initial["attempt_count"],
    }


@pytest.mark.parametrize("mutation", ["unregister", "remove", "delete_country", "admin_only"])
def test_frozen_electorate_and_live_registered_ownership_without_privilege_fallback(world, mutation):
    db, service, clock, tasks, expected = world
    assert service.is_currently_authorized(expected)
    def change(state):
        if mutation == "unregister":
            state["players"]["101"]["registered"] = False
        elif mutation == "delete_country":
            state["countries"].pop("A")
            state["players"]["101"]["countries"] = []
        else:
            state["players"]["101"]["countries"] = ["B"]
            if mutation == "admin_only":
                state["admins"].append(101)
    db.commit(change)
    assert not service.is_currently_authorized(expected)
    before = preserved(db)
    with pytest.raises(PermissionError):
        service.claim(expected, lease_seconds=10)
    for recipient in (102, 900, 901, True, -1):
        with pytest.raises(DeliveryConflict):
            service.claim(replace(expected, recipient_id=recipient), lease_seconds=10)
    other_group = next(key for key in db.snapshot()["private_notifications"]["groups"] if key != expected.group_id)
    with pytest.raises(DeliveryConflict):
        service.claim(replace(expected, group_id=other_group), lease_seconds=10)
    unchanged(db, before)
    revoked = service.revoke(expected)
    assert revoked.delivery["status"] == "revoked"
    assert db.snapshot()["private_notifications"]["groups"][expected.group_id]["content"]["recipient_ids"] == [101]


@pytest.mark.parametrize("field,value", [
    ("instance_id", "db:" + "f" * 32), ("mode", "testing"), ("generation", 8),
    ("generation", True), ("group_id", "notice:unknown:1"),
    ("status", "retry_wait"), ("claim_token", "attempt:" + "c" * 32), ("attempt_count", 1),
])
def test_exact_target_identity_state_and_token_required(world, field, value):
    db, service, clock, tasks, expected = world
    before = preserved(db)
    with pytest.raises(DeliveryConflict):
        service.claim(replace(expected, **{field: value}), lease_seconds=10)
    unchanged(db, before)


@pytest.mark.parametrize("pending", ["batch", "deferred", "inside_mutator"])
def test_transport_rejects_unflushed_gameplay_and_active_batches(world, pending):
    db, service, clock, tasks, expected = world
    if pending == "deferred":
        db.commit(lambda state: state["settings"].update(default_language="uk"), defer_sync=True)
        before = preserved(db)
        with pytest.raises(DeliveryConflict):
            service.claim(expected, lease_seconds=10)
        unchanged(db, before)
    elif pending == "batch":
        with db.batch_update():
            before = preserved(db)
            with pytest.raises(DeliveryConflict):
                service.claim(expected, lease_seconds=10)
            unchanged(db, before)
    else:
        # A reentrant call during mutator execution must not publish state behind
        # the outer candidate's back, before pending_transaction_original exists.
        before = preserved(db)
        with pytest.raises(DeliveryConflict):
            db.commit(lambda _: service.claim(expected, lease_seconds=10))
        unchanged(db, before)


@pytest.mark.parametrize("operation", ["claim", "confirm", "recover"])
@pytest.mark.parametrize("failure", ["save", "validation", "serialization", "fsync", "replace"])
def test_injected_failures_leave_memory_and_exact_file_bytes_unchanged(world, monkeypatch, operation, failure):
    db, service, clock, tasks, expected = world
    if operation != "claim":
        expected = service.claim(expected, lease_seconds=10).expectation
    if operation == "recover":
        clock.now += 10
    before = preserved(db)
    with monkeypatch.context() as patch:
        if failure == "save":
            patch.setattr(db._store, "save", Mock(side_effect=OSError("save")))
        elif failure == "validation":
            from bot.application import notification_delivery
            original = notification_delivery.validate_extension
            calls = []
            def validate(state, **kwargs):
                calls.append(True)
                original(state, **kwargs)
                if len(calls) == 2:
                    raise NotificationValidationError("candidate rejected")
            patch.setattr(notification_delivery, "validate_extension", validate)
        elif failure == "serialization":
            patch.setattr("bot.persistence.json.dump", Mock(side_effect=TypeError("json")))
        elif failure == "fsync":
            patch.setattr("bot.persistence.os.fsync", Mock(side_effect=OSError("fsync")))
        else:
            patch.setattr(Path, "replace", Mock(side_effect=OSError("replace")))
        with pytest.raises((OSError, TypeError, NotificationValidationError)):
            invoke(service, expected, DeliveryOperation(operation))
        unchanged(db, before)
        assert not list(db.path.parent.glob(".*.tmp"))
    # The same expectation remains usable after failed persistence.
    invoke(service, expected, DeliveryOperation(operation))


@pytest.mark.parametrize("status", ["pending", "claimed", "retry_wait"])
@pytest.mark.parametrize("clock_value", ["backward", -1, True, float("nan"), 253402300800])
def test_clock_anomalies_fail_closed_without_rewriting_history(world, status, clock_value):
    db, service, clock, tasks, _ = world
    expected = reach(world, status)
    clock.now = clock.now - 1 if clock_value == "backward" else clock_value
    before = preserved(db)
    with pytest.raises(DeliveryClockError):
        if status == "claimed":
            service.renew(expected, lease_seconds=10)
        else:
            service.claim(expected, lease_seconds=10)
    unchanged(db, before)


@pytest.mark.parametrize("duration", [0, -1, True, 1.5, 253402300800])
def test_invalid_intervals_are_rejected_atomically(world, duration):
    db, service, clock, tasks, expected = world
    before = preserved(db)
    with pytest.raises(ValueError):
        service.claim(expected, lease_seconds=duration)
    unchanged(db, before)


@pytest.mark.parametrize("message_ids", [(), (True,), (-1,), (0,), (1, 1), [1], ("1",)])
def test_confirmation_requires_positive_unique_success_evidence(world, message_ids):
    db, service, clock, tasks, expected = world
    expected = service.claim(expected, lease_seconds=10).expectation
    before = preserved(db)
    with pytest.raises(ValueError):
        service.confirm(expected, message_ids=message_ids)
    unchanged(db, before)


@pytest.mark.parametrize("method", ["temporary_failure", "ambiguous_failure", "permanent_failure"])
def test_raw_private_transport_exception_cannot_enter_safe_error_status(world, caplog, method):
    db, service, clock, tasks, expected = world
    expected = service.claim(expected, lease_seconds=10).expectation
    before = preserved(db)
    arguments = {"error_code": "private exception with hidden country balances and message body"}
    if method != "permanent_failure":
        arguments["retry_seconds"] = 5
    with pytest.raises(ValueError, match="safe delivery error"):
        getattr(service, method)(expected, **arguments)
    unchanged(db, before)
    assert arguments["error_code"] not in caplog.text


@pytest.mark.parametrize("mode", ["normal", "testing", "showcase"])
@pytest.mark.parametrize("status", sorted(DELIVERY_STATES))
def test_import_archives_every_delivery_state_and_disables_new_instance(tmp_path, mode, status):
    world = make_world(tmp_path, mode)
    db, service, clock, tasks, _ = world
    expected = reach(world, status)
    before = db.snapshot()
    reloaded = Database(path=db.path, database_mode=mode, remote_mirror=None)
    assert reloaded.snapshot() == before
    imported = reloaded.replace_data(before, event_mode="recovery")
    ext = imported["private_notifications"]
    assert ext["instance_id"] != expected.instance_id
    assert ext["mode"] == mode and ext["cutovers"] == {} and ext["groups"] == {}
    assert len(imported["private_notification_archives"]) == 2
    assert all(archive["original_extension"] == before["private_notifications"]
               for archive in imported["private_notification_archives"])
    restarted = NotificationDeliveryService(reloaded, worker_boot_id=BOOT, generation=7,
                                           live_tasks=tasks, clock=clock)
    snapshot = preserved(reloaded)
    with pytest.raises(DeliveryConflict):
        restarted.claim(expected, lease_seconds=10)
    unchanged(reloaded, snapshot)
    assert Database(path=db.path, database_mode=mode, remote_mirror=None).snapshot() == imported


DAMAGE = [
    lambda row: row.update(status="unknown"),
    lambda row: row.update(status="pending"),  # A claimed history cannot be pending.
    lambda row: row.update(attempt_count=True),
    lambda row: row.update(attempt_count=0),
    lambda row: row.update(retry_eligible=True),
    lambda row: row.update(next_attempt_at=1),
    lambda row: row.update(last_attempt_at=None),
    lambda row: row.update(updated_at=row["created_at"] - 1),
    lambda row: row.update(lease=None),
    lambda row: row["lease"].update(token="attempt:" + "f" * 32),
    lambda row: row["lease"].update(worker_boot_id="boot:" + "f" * 32),
    lambda row: row["lease"].update(claimed_generation=8),
    lambda row: row["lease"].update(instance_id="db:" + "f" * 32),
    lambda row: row["lease"].update(mode="testing"),
    lambda row: row["lease"].update(expires_at=True),
    lambda row: row.update(message_ids=[33]),
    lambda row: row.update(confirmed_at=row["updated_at"]),
    lambda row: row.update(ambiguous_delivery=True),
    lambda row: row.update(last_error={"code": "raw private exception", "at": 1, "ambiguous": False}),
    lambda row: row["attempt_history"][0].update(outcome="confirmed", finished_at=row["updated_at"]),
    lambda row: row["attempt_history"][0].update(started_at=row["updated_at"] + 1),
    lambda row: row["attempt_history"][0].update(claimed_generation=True),
    lambda row: row["attempt_history"][0].update(worker_boot_id="bad"),
    lambda row: row.update(operator_actions=[{"actor_user_id": True}]),
]


@pytest.mark.parametrize("damage", DAMAGE)
def test_inconsistent_records_are_preserved_inert_on_reload_and_reject_transport(world, damage, caplog):
    db, service, clock, tasks, expected = world
    expected = service.claim(expected, lease_seconds=10).expectation
    damaged = db.snapshot()
    damage(damaged["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"]["101"])
    db.path.write_text(json.dumps(damaged), encoding="utf-8")
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot()["private_notifications"] == damaged["private_notifications"]
    assert "capture unavailable" in caplog.text
    restarted = NotificationDeliveryService(reloaded, worker_boot_id=BOOT, generation=7,
                                           live_tasks=tasks, clock=clock)
    before = preserved(reloaded)
    with pytest.raises(NotificationValidationError):
        restarted.confirm(expected, message_ids=(1,))
    unchanged(reloaded, before)


def test_unknown_compatible_fields_survive_transitions_history_audit_and_reload(world):
    db, service, clock, tasks, expected = world
    state = db.snapshot()
    ext = state["private_notifications"]
    ext["future_extension"] = {"preserved": True}
    group = ext["groups"][expected.group_id]
    group["content"]["future_content"] = ["opaque"]
    group["transport"]["future_transport"] = {"opaque": 1}
    group["transport"]["recipients"]["101"]["future_recipient"] = "opaque"
    db._store.save(state)
    db = Database(path=db.path, remote_mirror=None)
    service = NotificationDeliveryService(db, worker_boot_id=BOOT, generation=7, live_tasks=tasks, clock=clock)
    claimed = service.claim(expected, lease_seconds=10)
    state = db.snapshot()
    transport = state["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"]["101"]
    transport["lease"]["future_lease"] = "opaque"
    transport["attempt_history"][0]["future_attempt"] = "opaque"
    db._store.save(state)
    db = Database(path=db.path, remote_mirror=None)
    service = NotificationDeliveryService(db, worker_boot_id=BOOT, generation=7, live_tasks=tasks, clock=clock)
    renewed = service.renew(claimed.expectation, lease_seconds=20)
    assert renewed.delivery["lease"]["future_lease"] == "opaque"
    held = service.suspend(renewed.expectation, actor_user_id=900)
    resumed = service.resume(held.expectation, actor_user_id=900, retry_seconds=10)
    assert resumed.delivery["future_recipient"] == "opaque"
    assert resumed.delivery["attempt_history"][0]["future_attempt"] == "opaque"
    ext = db.snapshot()["private_notifications"]
    assert ext["future_extension"] == {"preserved": True}
    assert ext["groups"][expected.group_id]["content"] == group["content"]
    assert ext["groups"][expected.group_id]["transport"]["future_transport"] == {"opaque": 1}
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()


def test_claimed_operations_are_boot_and_generation_bound(world):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    before = preserved(db)
    for boot, generation in ((NEW_BOOT, 7), (BOOT, 8)):
        other = NotificationDeliveryService(db, worker_boot_id=boot, generation=generation, live_tasks=tasks, clock=clock)
        for operation in (DeliveryOperation.CONFIRM, DeliveryOperation.RENEW, DeliveryOperation.NOT_SENT):
            with pytest.raises(DeliveryConflict):
                invoke(other, replace(claimed.expectation, generation=generation), operation)
    unchanged(db, before)


def test_revocation_is_permanent_even_if_ownership_returns_and_admin_cannot_suspend(world):
    db, service, clock, tasks, expected = world
    before = preserved(db)
    for actor in (101, 901, True):
        with pytest.raises(PermissionError):
            service.suspend(expected, actor_user_id=actor)
    with pytest.raises(DeliveryConflict):
        service.revoke(expected)
    unchanged(db, before)
    db.commit(lambda state: state["players"]["101"].update(registered=False))
    revoked = service.revoke(expected)
    db.commit(lambda state: state["players"]["101"].update(registered=True))
    assert service.is_currently_authorized(revoked.expectation)
    before = preserved(db)
    with pytest.raises(DeliveryConflict):
        service.claim(revoked.expectation, lease_seconds=10)
    with pytest.raises(DeliveryConflict):
        service.resume(revoked.expectation, actor_user_id=900, retry_seconds=10)
    unchanged(db, before)


@pytest.mark.parametrize("operation", [DeliveryOperation.RECOVER, DeliveryOperation.CONFIRM])
def test_completion_and_recovery_reject_clock_regression(world, operation):
    db, service, clock, tasks, expected = world
    expected = service.claim(expected, lease_seconds=10).expectation
    clock.now -= 1
    before = preserved(db)
    with pytest.raises(DeliveryClockError):
        invoke(service, expected, operation)
    unchanged(db, before)


def test_unknown_error_and_operator_audit_fields_are_retained(world):
    db, service, clock, tasks, expected = world
    held = service.suspend(expected, actor_user_id=900)
    state = db.snapshot()
    transport = state["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"]["101"]
    transport["operator_actions"][0]["future_audit"] = ["opaque"]
    transport["last_error"]["future_error"] = {"opaque": True}
    db._store.save(state)
    db = Database(path=db.path, remote_mirror=None)
    service = NotificationDeliveryService(db, worker_boot_id=BOOT, generation=7, live_tasks=tasks, clock=clock)
    resumed = service.resume(held.expectation, actor_user_id=900, retry_seconds=10)
    clock.now += 10
    claimed = service.claim(resumed.expectation, lease_seconds=10)
    failed = service.temporary_failure(claimed.expectation, retry_seconds=10)
    assert failed.delivery["operator_actions"][0]["future_audit"] == ["opaque"]
    assert failed.delivery["last_error"]["future_error"] == {"opaque": True}
    assert failed.delivery["attempt_history"][-1]["error"]["future_error"] == {"opaque": True}
    clock.now += 10
    retried = service.claim(failed.expectation, lease_seconds=10)
    done = service.confirm(retried.expectation, message_ids=(72,))
    assert done.delivery["last_error"] is None
    assert done.delivery["attempt_history"][-1]["previous_error"]["future_error"] == {"opaque": True}


@pytest.mark.parametrize("mode", ["testing", "showcase"])
def test_foreign_mode_claimed_state_is_inert_and_never_repaired(world, mode, caplog):
    db, service, clock, tasks, expected = world
    service.claim(expected, lease_seconds=10)
    original = db.snapshot()["private_notifications"]
    other = Database(path=db.path, database_mode=mode, remote_mirror=None)
    assert other.snapshot()["private_notifications"] == original
    assert "capture unavailable" in caplog.text
    transport = NotificationDeliveryService(other, worker_boot_id=BOOT, generation=7, live_tasks=tasks, clock=clock)
    before = preserved(other)
    with pytest.raises(NotificationValidationError):
        transport.claim(replace(expected, mode=mode), lease_seconds=10)
    unchanged(other, before)


def test_ordinary_gameplay_cannot_edit_delivery_content_or_archives_through_service(world):
    db, service, clock, tasks, expected = world
    original = preserved(db)
    with pytest.raises(NotificationValidationError):
        db.commit(lambda state: state["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"]["101"].update(status="confirmed"))
    unchanged(db, original)
    assert not hasattr(service, "update") and not hasattr(service, "mutate")
    with pytest.raises(TypeError):
        service.confirm(expected, message_ids=(1,), content={"country": "B"})
    unchanged(db, original)


def test_claim_after_not_sent_preserves_reserved_attempt_and_lease_evidence(world):
    db, service, clock, tasks, expected = world
    first = service.claim(expected, lease_seconds=10)
    released = service.release_not_sent(first.expectation)
    assert released.delivery["attempt_count"] == 1
    assert released.delivery["attempt_history"][0]["outcome"] == "not_sent"
    assert released.delivery["attempt_history"][0]["lease_evidence"] == first.delivery["lease"]
    second = service.claim(released.expectation, lease_seconds=10)
    assert second.delivery["attempt_count"] == 2
    assert second.expectation.claim_token != first.expectation.claim_token
    assert second.delivery["ambiguous_delivery"] is False


@pytest.mark.parametrize("reason", ["rendering_invalid", "unknown_error"])
def test_owning_claim_can_suspend_classified_errors_without_fabricated_operator(world, reason):
    db, service, clock, tasks, expected = world
    before = preserved(db)
    with pytest.raises(PermissionError):
        service.suspend(expected, reason=reason)
    unchanged(db, before)
    claimed = service.claim(expected, lease_seconds=10)
    before = preserved(db)
    with pytest.raises(PermissionError):
        service.suspend(claimed.expectation, reason="operator_hold")
    unchanged(db, before)
    held = service.suspend(claimed.expectation, reason=reason)
    assert held.delivery["status"] == "suspended"
    assert held.delivery["operator_actions"] == []
    assert held.delivery["attempt_history"][-1]["outcome"] == "suspended"
    assert held.delivery["last_error"]["code"] == reason
    assert Database(path=db.path, remote_mirror=None).snapshot() == db.snapshot()
    resumed = service.resume(held.expectation, actor_user_id=900, retry_seconds=5)
    assert resumed.delivery["operator_actions"][-1]["actor_user_id"] == 900


@pytest.mark.parametrize("damage", [
    lambda row: row.update(last_error={"code": "timeout", "at": row["created_at"] - 1, "ambiguous": True}),
    lambda row: row["attempt_history"][-1]["lease_evidence"].update(token="attempt:" + "f" * 32),
    lambda row: row["attempt_history"][-1].update(outcome="rate_limited"),
    lambda row: row.update(next_attempt_at=row["updated_at"]),
    lambda row: row.update(status="suspended", next_attempt_at=None, retry_eligible=False),
])
def test_closed_attempt_and_retry_provenance_cannot_be_inconsistent(world, damage):
    db, service, clock, tasks, expected = world
    claimed = service.claim(expected, lease_seconds=10)
    service.temporary_failure(claimed.expectation, retry_seconds=10)
    snapshot = db.snapshot()
    damage(snapshot["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"]["101"])
    with pytest.raises(NotificationValidationError):
        validate_extension(snapshot, mode="normal")
