"""One bounded durable WT/production/Trigger scheduler with injected transport/rendering.

No gameplay replay and no inner network retry. Every request has a persisted
claim and a manager permit; failure to persist an outcome leaves recovery work.
"""
from __future__ import annotations

import asyncio
from collections import Counter
from copy import deepcopy
from dataclasses import dataclass
import logging
import math
import random
import time
import weakref

from .notification_delivery import DeliveryExpectation, NotificationDeliveryService
from ..domain.notification_delivery import DELIVERY_FAMILIES, DeliveryClockError, DeliveryConflict
from ..domain.trigger_notifications import disclosed_spirit
from ..domain.ownership import player_controls_country
from ..domain.private_notifications import NotificationValidationError, validate_extension
from ..notification_runtime import SendPermit

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class WorkerSettings:
    scan_seconds: float = 2
    scan_limit: int = 50
    request_seconds: float = 30
    lease_seconds: int = 120
    renewal_seconds: float = 30
    pace_seconds: float = 1


class SendFailure(Exception):
    """Controlled classification only. Never attach a raw transport exception."""
    def __init__(self, kind, code, retry_after=0):
        self.kind, self.code, self.retry_after = kind, code, retry_after
        super().__init__(code)


class NotificationWorker:
    def __init__(self, manager, *, send, render, clock=None, monotonic=None,
                 random_source=None, sleep=None, settings=None):
        self.manager = manager
        self.coordinator = manager.notifications
        if manager.active._notification_guard != self.coordinator.guard_mutation:
            raise DeliveryConflict("database belongs to another runtime manager")
        if self.coordinator.worker is not None:
            raise DeliveryConflict("one notification worker per runtime manager")
        owner = self.coordinator.ownership
        existing = getattr(owner, "notification_worker", lambda: None)()
        if existing is not None and not existing.coordinator.stopping:
            raise DeliveryConflict("one notification worker per owned database set")
        if owner is not None:
            owner.notification_worker = weakref.ref(self)
        self.coordinator.worker = self
        self.send, self.render = send, render
        self.clock = clock or (lambda: int(time.time()))
        self.monotonic = monotonic or time.monotonic
        self.random = random_source or random.random
        self.sleep = sleep or asyncio.sleep
        self.settings = settings or WorkerSettings()
        self.runner = None
        self._last_wall = None
        self._paced_until = {}
        # A fixed vocabulary bounds diagnostics even with unbounded history.
        self._incidents = {}
        self.diagnostics = Counter()

    def incident(self, code):
        self.diagnostics[code] += 1
        now = self.monotonic()
        if now >= self._incidents.get(code, -math.inf) + 300:
            logger.warning("Private notification delivery incident code=%s", code)
            self._incidents[code] = now

    def retry_delay(self, attempt):
        base = min(3600, 5 * 2 ** min(max(attempt - 1, 0), 10))
        return min(3600, math.ceil(base * (1 + .2 * self.random())))

    def start(self):
        if not self.coordinator.owns_process:
            self.incident("process_ownership_missing")
            raise RuntimeError("Notification worker requires exclusive process ownership")
        if self.runner is not None:
            raise DeliveryConflict("notification worker already started")
        self.runner = asyncio.create_task(self.run(), name="private-wt-worker")

    async def run(self):
        try:
            while not self.coordinator.stopping:
                try:
                    await self.scan()
                except asyncio.CancelledError:
                    raise
                except Exception:
                    self.incident("scan_failed")
                await self.sleep(self.settings.scan_seconds)
        finally:
            self.incident("worker_stopped")

    async def stop(self):
        async with self.coordinator.control():
            self.coordinator.stopping = True
        if self.runner is not None:
            self.runner.cancel()
            await asyncio.gather(self.runner, return_exceptions=True)

    def _service(self, db, generation):
        return NotificationDeliveryService(db, worker_boot_id=self.coordinator.boot_id,
            generation=generation, live_tasks=self.coordinator, clock=self.clock,
            config=self.manager.runtime.config)

    def _extension(self, db):
        try:
            validate_extension(db._data, mode=db.database_mode)
        except NotificationValidationError:
            self.incident("unsupported_or_malformed")
            return None
        ext = db._data.get("private_notifications")
        return ext if ext is not None and DELIVERY_FAMILIES.intersection(ext["cutovers"]) else None

    def inspect(self):
        """Safe aggregate counters only, no names/content/conditions or exceptions."""
        db = self.manager.active
        with db._lock:
            ext = self._extension(db)
            counts, attempts, oldest, retry_age, pending_groups = Counter(), 0, 0, 0, 0
            if ext is not None:
                for group in ext["groups"].values():
                    if group["content"]["family"] not in DELIVERY_FAMILIES:
                        continue
                    pending_groups += any(row["status"] in {"pending", "claimed", "retry_wait"}
                                          for row in group["transport"]["recipients"].values())
                    for row in group["transport"]["recipients"].values():
                        counts[row["status"]] += 1
                        attempts = max(attempts, row["attempt_count"])
                        if row["status"] in {"pending", "claimed", "retry_wait"}:
                            oldest = max(oldest, self.clock() - row["created_at"])
                        if row["status"] == "retry_wait":
                            retry_age = max(retry_age, self.clock() - row["created_at"])
            return {"states": dict(counts), "oldest_pending_seconds": max(0, oldest),
                    "pending_groups": pending_groups, "oldest_retry_seconds": max(0, retry_age),
                    "maximum_attempts": attempts, "incidents": dict(self.diagnostics),
                    "running": self.runner is not None and not self.runner.done(),
                    "suspended": self.coordinator.suspended,
                    "process_owned": self.coordinator.owns_process,
                    "live_tasks": len(self.coordinator.tasks)}

    @staticmethod
    async def _run_sync(operation):
        # Keep the runtime lock until the actual thread has terminated, even if
        # its asyncio caller is cancelled. A shield alone would orphan the write.
        task = asyncio.create_task(asyncio.to_thread(operation))
        cancelled = False
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled = True
            except Exception:
                break
        if cancelled:
            if not task.cancelled():
                task.exception()
            raise asyncio.CancelledError
        return task.result()

    async def scan(self):
        async with self.manager.lock:
            coordinator = self.coordinator
            if not coordinator.owns_process and not coordinator.stopping:
                self.incident("process_ownership_lost")
            if not coordinator.can_admit() or coordinator.tasks:
                return
            prepared = await self._run_sync(self._prepare_claim)
            if prepared is None:
                return
            db, instance, claimed, content, service = prepared
            permit = SendPermit(db, instance, db.database_mode, self.manager.generation,
                                content["country"], claimed.recipient_id, claimed.claim_token)
            task = asyncio.create_task(self._deliver(permit, claimed, service, content), name="private-wt-send")
            coordinator.register(permit, task)
            task.add_done_callback(lambda done: coordinator.tasks.pop(permit.claim_token, None))

    def _prepare_claim(self):
        coordinator, db = self.coordinator, self.manager.active
        now = self.clock()
        if self._last_wall is not None and now < self._last_wall:
            self.incident("clock_regression")
            return
        self._last_wall = now
        with db._lock:
            if db._batch_depth or db._pending_transaction_original is not None:
                return
            ext = self._extension(db)
            if ext is None:
                return
            due = []
            rate_until = 0
            for group_id, group in ext["groups"].items():
                if group["content"]["family"] not in DELIVERY_FAMILIES:
                    continue
                for user, row in group["transport"]["recipients"].items():
                    status = row["status"]
                    if (status == "retry_wait" and row["last_error"]
                            and row["last_error"]["code"] == "rate_limited"):
                        rate_until = max(rate_until, row["next_attempt_at"])
                    if status in {"pending", "claimed", "retry_wait"}:
                        if row["attempt_count"] >= 10 or now - row["created_at"] >= 86400:
                            self.incident("retry_backlog")
                        if now < row["updated_at"]:
                            self.incident("clock_regression")
                            continue
                    when = (row["lease"]["expires_at"] if status == "claimed"
                            else row["next_attempt_at"] if row["retry_eligible"] else None)
                    if when is not None and when <= now:
                        due.append((when, group_id, int(user), row, group))
            # Sort due references only; no claim batches or history copies.
            due.sort(key=lambda item: (item[0], int(item[1].rsplit(":", 1)[1]), item[2]))
            self._paced_until = {user: until for user, until in self._paced_until.items()
                                 if until > self.monotonic()}
            service = self._service(db, self.manager.generation)
            for _, group_id, user, row, group in due[:self.settings.scan_limit]:
                expected = DeliveryExpectation(ext["instance_id"], db.database_mode,
                    self.manager.generation, group_id, user, row["status"], row["attempt_count"],
                    row["lease"]["token"] if row["lease"] else None)
                try:
                    if row["status"] == "claimed":
                        service.recover_abandoned(expected, retry_seconds=self.retry_delay(row["attempt_count"]))
                        return  # At most one full-snapshot write per scan.
                    if not player_controls_country(db._data, user, group["content"]["country"]):
                        service.revoke(expected)
                        return
                    if rate_until > now or self._paced_until.get(user, 0) > self.monotonic():
                        continue
                    claimed = service.claim(expected, lease_seconds=self.settings.lease_seconds).expectation
                except DeliveryClockError:
                    self.incident("clock_regression")
                    continue
                except (DeliveryConflict, PermissionError):
                    continue
                except Exception:
                    self.incident("claim_or_recovery_save_failed")
                    break
                return db, ext["instance_id"], claimed, deepcopy(group["content"]), service

    async def _request(self, permit, expected, page, message_ids, content, spirit_disclosed):
        # There is no suspension between final validation and the adapter's first
        # await. Control operations cannot publish until this entire task ends.
        owner = asyncio.current_task()
        async def request():
            async with self.manager.lock:
                self.coordinator.validate(permit, expected, task=owner)
                if spirit_disclosed and not disclosed_spirit(content, permit.database._data):
                    raise DeliveryConflict("source visibility changed")
            return await self.send(chat_id=permit.recipient_id, text=page)

        task = asyncio.create_task(request(), name="private-wt-request")
        try:
            done, _ = await asyncio.wait({task}, timeout=self.settings.request_seconds)
            if done:
                return task.result()
            task.cancel()
            # A cancellation-resistant transport remains live and blocks controls
            # and recovery. Timeout alone is never proof of request termination.
            await self._terminated(task)
            self._retain_late_id(task, message_ids)
            raise SendFailure("ambiguous", "timeout")
        except asyncio.CancelledError:
            task.cancel()
            await self._terminated(task)
            self._retain_late_id(task, message_ids)
            raise

    @staticmethod
    def _retain_late_id(task, message_ids):
        if task.done() and not task.cancelled() and task.exception() is None:
            result = task.result()
            if type(result) is int and result > 0:
                message_ids.append(result)

    @staticmethod
    async def _terminated(task):
        # Repeated control-operation cancellation must not orphan a request.
        while not task.done():
            try:
                await asyncio.shield(task)
            except asyncio.CancelledError:
                continue
            except Exception:
                break
        if task.done() and not task.cancelled():
            task.exception()  # Consume it without logging payloads.

    async def _renew(self, permit, expected, service):
        while True:
            await self.sleep(self.settings.renewal_seconds)
            try:
                async with self.manager.lock:
                    await self._run_sync(lambda: service.renew(expected, lease_seconds=self.settings.lease_seconds))
            except DeliveryClockError:
                self.incident("clock_regression")
            except Exception:
                self.incident("lease_renewal_failed")
                # Live registry continues to forbid stealing an expired lease.

    async def _deliver(self, permit, expected, service, content):
        message_ids, started, renewal = [], False, None
        outcome = None
        try:
            async with self.manager.lock:
                self.coordinator.validate(permit, expected)
                try:
                    def render_pages():
                        # Bind the disclosure guard to the same state rendered by
                        # the adapter, including synchronous aggregate writers.
                        with permit.database._lock:
                            disclosure = (content["family"] == "trigger"
                                          and disclosed_spirit(content, permit.database._data))
                            return self.render(content, permit.database, permit.recipient_id), disclosure
                    pages, spirit_disclosed = await self._run_sync(render_pages)
                    if (not pages or any(not isinstance(page, str) or not page
                        or len(page.encode("utf-16-le")) // 2 > 4096 for page in pages)):
                        raise ValueError("invalid notification pages")
                except Exception:
                    raise SendFailure("rendering", "rendering_invalid") from None
            renewal = asyncio.create_task(self._renew(permit, expected, service))
            for page in pages:
                delay = self._paced_until.get(permit.recipient_id, 0) - self.monotonic()
                if delay > 0:
                    await self.sleep(delay)
                # Validate in the group task as well as inside the request.
                async with self.manager.lock:
                    self.coordinator.validate(permit, expected)
                started = True
                self._paced_until[permit.recipient_id] = self.monotonic() + self.settings.pace_seconds
                message_id = await self._request(permit, expected, page, message_ids, content, spirit_disclosed)
                if type(message_id) is not int or message_id < 1:
                    raise SendFailure("ambiguous", "unknown_acceptance")
                message_ids.append(message_id)
            outcome = "confirmed"
        except asyncio.CancelledError:
            outcome = SendFailure("ambiguous", "unknown_acceptance") if started else "not_sent"
        except (DeliveryConflict, PermissionError):
            outcome = SendFailure("ambiguous", "unknown_acceptance") if started else "not_sent"
        except SendFailure as failure:
            outcome = failure
            if failure.code == "unknown_acceptance":
                self.incident("unexpected_transport")
        except Exception:
            outcome = SendFailure("ambiguous", "unknown_acceptance")
            self.incident("unexpected_transport")
        finally:
            if renewal is not None:
                renewal.cancel()
                await asyncio.gather(renewal, return_exceptions=True)
            try:
                async with self.manager.lock:
                    def persist_outcome():
                        ids = tuple(dict.fromkeys(message_ids))
                        if outcome == "confirmed":
                            service.confirm(expected, message_ids=ids)
                        elif outcome == "not_sent":
                            service.release_not_sent(expected)
                        elif isinstance(outcome, SendFailure):
                            delay = self.retry_delay(expected.attempt_count)
                            if outcome.kind == "global":
                                self.coordinator.suspended = True
                                self.incident("global_configuration")
                                service.ambiguous_failure(expected, retry_seconds=delay, message_ids=ids)
                            elif outcome.kind == "permanent":
                                service.permanent_failure(expected, error_code=outcome.code, message_ids=ids)
                            elif outcome.kind == "rate":
                                service.rate_limit(expected, retry_after_seconds=max(delay, math.ceil(outcome.retry_after)),
                                                   message_ids=ids)
                            elif outcome.kind == "rendering":
                                self.incident("rendering_invalid")
                                service.suspend(expected, reason="rendering_invalid", message_ids=ids)
                            elif outcome.kind == "temporary":
                                service.temporary_failure(expected, retry_seconds=delay,
                                                          error_code=outcome.code, message_ids=ids)
                            else:
                                service.ambiguous_failure(expected, retry_seconds=delay,
                                                          error_code=outcome.code, message_ids=ids)
                    await self._run_sync(persist_outcome)
            except DeliveryClockError:
                self.incident("clock_regression")
            except Exception:
                self.incident("acknowledgement_save_failed")
