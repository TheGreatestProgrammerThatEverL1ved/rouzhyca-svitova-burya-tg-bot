"""Runtime send permits and two-stage control-operation fencing.

Lock order: control guard -> runtime lock -> Database RLock. Network and task
termination waits occur outside both runtime and aggregate locks.
"""
from __future__ import annotations

import asyncio
import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from uuid import uuid4

from .application.notification_delivery import DeliveryExpectation
from .domain.notification_delivery import DELIVERY_FAMILIES, DeliveryConflict, DeliveryOperation, transition_delivery
from .domain.ownership import player_controls_country
from .domain.private_notifications import NotificationValidationError, validate_extension


class NotificationBusy(RuntimeError):
    """A synchronous mutation cannot drain an admitted asynchronous request."""


@dataclass(frozen=True)
class SendPermit:
    database: object
    instance_id: str
    mode: str
    generation: int
    country: str
    recipient_id: int
    claim_token: str


class NotificationCoordinator:
    def __init__(self, manager, *, ownership=None, drain_timeout=35.0) -> None:
        self.manager = manager
        self.ownership = ownership
        self.drain_timeout = drain_timeout
        self.boot_id = f"boot:{uuid4().hex}"
        self.admission_open = True
        self.stopping = False
        self.suspended = False
        self.control_lock = asyncio.Lock()
        self.tasks: dict[str, tuple[SendPermit, asyncio.Task]] = {}
        self.worker = None

    @property
    def owns_process(self):
        return self.ownership is not None and self.ownership.held

    def is_active(self, *, worker_boot_id, claim_token):
        if worker_boot_id != self.boot_id:
            return False if self.owns_process else None
        entry = self.tasks.get(claim_token)
        return entry is not None and not entry[1].done()

    def can_admit(self):
        return self.admission_open and not self.stopping and not self.suspended and self.owns_process

    def register(self, permit, task):
        if (not self.can_admit() or self.tasks or permit.claim_token in self.tasks):
            raise DeliveryConflict("notification sender already occupied or closed")
        self.tasks[permit.claim_token] = (permit, task)

    def validate(self, permit, expected: DeliveryExpectation, *, task=None):
        manager, db = self.manager, permit.database
        entry = self.tasks.get(permit.claim_token)
        if (not self.can_admit() or entry is None or entry[0] is not permit
                or entry[1] is not (task or asyncio.current_task())
                or manager.active is not db or manager.generation != permit.generation
                or manager.mode != permit.mode or db.database_mode != permit.mode
                or expected.claim_token != permit.claim_token or expected.recipient_id != permit.recipient_id
                or type(permit.recipient_id) is not int or permit.recipient_id <= 0):
            raise DeliveryConflict("send permit is no longer current")
        ext = db._data.get("private_notifications")
        if not ext or ext["instance_id"] != permit.instance_id:
            raise DeliveryConflict("send instance changed")
        group = ext["groups"].get(expected.group_id)
        if (group is None or group["content"]["country"] != permit.country
                or group["content"]["family"] not in DELIVERY_FAMILIES
                or group["content"]["family"] not in ext["cutovers"]):
            raise DeliveryConflict("send group changed")
        row = group["transport"]["recipients"].get(str(permit.recipient_id))
        if (permit.recipient_id not in group["content"]["recipient_ids"] or not row
                or row["status"] != "claimed" or row["lease"]["token"] != permit.claim_token
                or row["lease"]["worker_boot_id"] != self.boot_id
                or row["lease"]["claimed_generation"] != permit.generation):
            raise DeliveryConflict("send claim changed")
        if not player_controls_country(db._data, permit.recipient_id, permit.country):
            raise PermissionError("send authorization removed")

    async def drain(self):
        tasks = [task for _, task in self.tasks.values() if not task.done()]
        for task in tasks:
            task.cancel()
        if tasks:
            _, pending = await asyncio.wait(tasks, timeout=self.drain_timeout)
            if pending:
                raise NotificationBusy("Cannot prove notification send termination")

    @asynccontextmanager
    async def control(self):
        """Caller rechecks its live authority/expected state inside the final lock."""
        async with self.control_lock:
            async with self.manager.lock:
                self.admission_open = False
                expected = (self.manager.active, self.manager.generation)
            drained = False
            try:
                await self.drain()
                drained = True
                async with self.manager.lock:
                    if expected != (self.manager.active, self.manager.generation):
                        raise NotificationBusy("Control-operation expectation changed")
                    yield
            finally:
                # A timeout is NOT evidence of termination. Leave admission closed.
                if drained and not self.stopping:
                    self.admission_open = True

    def require_quiescent(self, database=None):
        if any(not task.done() and (database is None or permit.database is database)
               for permit, task in self.tasks.values()):
            raise NotificationBusy("Drain notification requests before identity mutation")

    def guard_mutation(self, db, previous, candidate, *, replacing=False, retired=(), revoked=(), apply=True):
        """Called under Database RLock before publication, including direct commits.

        Standalone databases retain their original contract. Runtime-bound identity
        losses become terminal in the SAME save, so remove/re-add cannot revive a
        historical electorate even when no scheduler scan ran in between.
        """
        old_countries, new_countries = previous.get("countries", {}), candidate.get("countries", {})
        changed = (replacing or bool(retired) or bool(revoked) or old_countries.keys() != new_countries.keys()
                   or any(old_countries[key].get("name") != new_countries[key].get("name")
                          for key in old_countries.keys() & new_countries.keys())
                   or self._edges(previous) != self._edges(candidate))
        if not changed:
            return
        self.require_quiescent(db)
        if replacing:
            return
        if not apply:
            retired = set(retired) | (old_countries.keys() - new_countries.keys()) | {
                key for key in old_countries.keys() & new_countries.keys()
                if old_countries[key].get("name") != new_countries[key].get("name")}
            lost = set()
            for key, entry in previous.get("players", {}).items():
                for country in entry.get("countries", ()):
                    if (player_controls_country(previous, int(key), country)
                            and not player_controls_country(candidate, int(key), country)):
                        lost.add((country, int(key)))
            return retired, lost
        ext = candidate.get("private_notifications")
        if ext is None:
            return
        try:
            validate_extension(candidate, mode=db.database_mode)
        except NotificationValidationError:
            return  # Unsupported evidence is inert; do not repair it implicitly.
        now = int(time.time())
        historical = previous.get("private_notifications", {}).get("groups", {})
        for group_id, group in ext["groups"].items():
            if group_id not in historical:
                continue  # New outer-commit capture freezes today's final owners.
            country = group["content"]["country"]
            for key, row in group["transport"]["recipients"].items():
                if row["status"] not in {"pending", "retry_wait", "claimed", "suspended", "permanent_failed"}:
                    continue
                if (country not in retired and (country, int(key)) not in revoked
                        and player_controls_country(candidate, int(key), country)):
                    continue
                lease = row.get("lease") or {}
                group["transport"]["recipients"][key] = transition_delivery(
                    row, operation=DeliveryOperation.REVOKE, now=now,
                    worker_boot_id=lease.get("worker_boot_id", self.boot_id),
                    generation=lease.get("claimed_generation", self.manager.generation),
                    instance_id=ext["instance_id"], mode=db.database_mode, error_code="ownership_revoked")
        validate_extension(candidate, mode=db.database_mode)

    @staticmethod
    def _edges(state):
        return {key: (row.get("registered"), tuple(row.get("countries", ())))
                for key, row in state.get("players", {}).items()}
