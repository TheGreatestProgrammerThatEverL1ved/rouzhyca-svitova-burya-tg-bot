"""Internal transport-only CAS service. No Telegram I/O or gameplay dispatch.

One Database object/writer is required. A bound generation is an explicit caller
contract, not a runtime-manager admission/drain fence. The G10b2 coordinator
supplies those fences, process ownership and a trustworthy live-task registry.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, replace
from time import time
from typing import TYPE_CHECKING, Any, Callable, Protocol
from uuid import uuid4

from ..domain.notification_delivery import (
    ALLOWED, DELIVERY_FAMILIES, DeliveryClockError, DeliveryConflict, DeliveryOperation, transition_delivery,
)
from ..domain.ownership import player_controls_country
from ..domain.private_notifications import DELIVERY_STATES, _identity, valid_timestamp, validate_extension
from ..roles import role_ids_from_state

if TYPE_CHECKING:
    from ..database import Database


class LiveTaskOwnership(Protocol):
    def is_active(self, *, worker_boot_id: str, claim_token: str) -> bool | None:
        """False proves no task survives; True/unknown forbid recovery.

        G10b2 must synchronize registration with claim/admission and cancellation
        with task termination. Foreign boots are dead only after exclusive writer
        ownership is established. Do not infer death from lease expiry alone.
        This query runs under the aggregate lock and must not block or mutate DB.
        """
        ...


@dataclass(frozen=True)
class DeliveryExpectation:
    instance_id: str
    mode: str
    generation: int
    group_id: str
    recipient_id: int
    status: str
    attempt_count: int
    claim_token: str | None


@dataclass(frozen=True)
class DeliveryResult:
    """Detached durable row and the exact expectation for its next operation."""
    expectation: DeliveryExpectation
    delivery: dict[str, Any]


class NotificationDeliveryService:
    def __init__(self, database: Database, *, worker_boot_id: str, generation: int,
                 live_tasks: LiveTaskOwnership, clock: Callable[[], int] | None = None,
                 config: Any = None) -> None:
        if not _identity(worker_boot_id, "boot") or type(generation) is not int or generation < 0:
            raise ValueError("invalid delivery worker identity")
        self._database = database
        self.worker_boot_id = worker_boot_id
        self.generation = generation
        self._live_tasks = live_tasks
        self._clock = clock if clock is not None else lambda: int(time())
        self._config = config

    def _lookup(self, expected: DeliveryExpectation) -> tuple[dict, dict]:
        db = self._database
        if (db._batch_depth or db._gameplay_commit_depth
                or db._pending_transaction_original is not None):
            raise DeliveryConflict("delivery requires a durable database boundary")
        if (type(expected.generation) is not int or expected.generation != self.generation
                or expected.mode != db.database_mode or type(expected.recipient_id) is not int
                or expected.recipient_id < 1 or expected.status not in DELIVERY_STATES
                or type(expected.attempt_count) is not int or expected.attempt_count < 0):
            raise DeliveryConflict("delivery target mismatch")
        validate_extension(db._data, mode=expected.mode)
        ext = db._data.get("private_notifications")
        if ext is None or ext["instance_id"] != expected.instance_id:
            raise DeliveryConflict("delivery instance mismatch")
        group = ext["groups"].get(expected.group_id)
        if group is None or expected.recipient_id not in group["content"]["recipient_ids"]:
            raise DeliveryConflict("delivery group or frozen recipient mismatch")
        row = group["transport"]["recipients"][str(expected.recipient_id)]
        token = row["lease"]["token"] if row["lease"] else None
        if (row["status"] != expected.status or row["attempt_count"] != expected.attempt_count
                or token != expected.claim_token):
            raise DeliveryConflict("stale delivery state or claim token")
        return group, row

    def is_currently_authorized(self, expected: DeliveryExpectation) -> bool:
        """Frozen electorate intersected with today's registered canonical owner.

        No content is returned. This is a point-in-time check, NOT a send permit.
        The worker must recheck under runtime admission before EVERY actual
        Telegram request/page and use the frozen positive user ID as destination.
        """
        with self._database._lock:
            group, _ = self._lookup(expected)
            return player_controls_country(self._database._data, expected.recipient_id,
                                           group["content"]["country"])

    def _apply(self, expected: DeliveryExpectation, operation: DeliveryOperation, *,
               duration: int = 0, error_code: str | None = None,
               message_ids: tuple[int, ...] = (), actor_user_id: int | None = None) -> DeliveryResult:
        db = self._database
        with db._lock:
            db._assert_process_ownership()
            group, row = self._lookup(expected)
            if operation == DeliveryOperation.CLAIM and group["content"]["family"] not in DELIVERY_FAMILIES:
                raise DeliveryConflict("notification family is capture-only")
            if row["status"] not in ALLOWED[operation]:
                raise DeliveryConflict("illegal delivery transition")
            if row["status"] == "claimed" and operation != DeliveryOperation.RECOVER:
                lease = row["lease"]
                if (lease["worker_boot_id"] != self.worker_boot_id
                        or lease["claimed_generation"] != self.generation):
                    raise DeliveryConflict("claim belongs to another worker or generation")
            authorized = player_controls_country(db._data, expected.recipient_id,
                                                 group["content"]["country"])
            if operation in {DeliveryOperation.CLAIM, DeliveryOperation.RESUME} and not authorized:
                raise PermissionError("current registered ownership required")
            if operation == DeliveryOperation.REVOKE and authorized:
                raise DeliveryConflict("recipient retains current ownership")
            worker_suspension = (operation == DeliveryOperation.SUSPEND and row["status"] == "claimed"
                                 and actor_user_id is None and error_code in {"rendering_invalid", "unknown_error"})
            if (operation in {DeliveryOperation.SUSPEND, DeliveryOperation.RESUME, DeliveryOperation.QUARANTINE}
                    and not worker_suspension):
                if (type(actor_user_id) is not int
                        or actor_user_id not in role_ids_from_state("sysadmin", self._config, db._data)):
                    raise PermissionError("SysAdmin authority required")
            now = self._clock()
            if not valid_timestamp(now) or now < row["updated_at"]:
                raise DeliveryClockError("delivery clock precedes durable state or is invalid")
            if operation == DeliveryOperation.RECOVER:
                lease = row["lease"]
                if self._live_tasks.is_active(worker_boot_id=lease["worker_boot_id"],
                                              claim_token=lease["token"]) is not False:
                    raise DeliveryConflict("claim task is active or unknown")
                if now < lease["expires_at"]:
                    raise DeliveryConflict("claim lease has not expired")
            token = f"attempt:{uuid4().hex}" if operation == DeliveryOperation.CLAIM else None
            updated = transition_delivery(
                row, operation=operation, now=now, worker_boot_id=self.worker_boot_id,
                generation=self.generation, instance_id=expected.instance_id, mode=expected.mode,
                token=token, duration=duration, error_code=error_code, message_ids=message_ids,
                actor_user_id=actor_user_id,
            )
            # No unrestricted mutator: only the finite reducer's detached recipient
            # row can enter the candidate. Content, archives and all gameplay keys
            # remain exact copies; no commit/projector/Trigger/WT hook is invoked.
            candidate = deepcopy(db._data)
            candidate["private_notifications"]["groups"][expected.group_id]["transport"]["recipients"][
                str(expected.recipient_id)] = updated
            validate_extension(candidate, mode=expected.mode)
            db._store.save(candidate)
            db._data = candidate
            next_expected = replace(expected, status=updated["status"],
                                    attempt_count=updated["attempt_count"],
                                    claim_token=updated["lease"]["token"] if updated["lease"] else None)
            return DeliveryResult(next_expected, deepcopy(updated))

    def claim(self, expected: DeliveryExpectation, *, lease_seconds: int) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.CLAIM, duration=lease_seconds)

    def renew(self, expected: DeliveryExpectation, *, lease_seconds: int) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.RENEW, duration=lease_seconds)

    def confirm(self, expected: DeliveryExpectation, *, message_ids: tuple[int, ...]) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.CONFIRM, message_ids=message_ids)

    def temporary_failure(self, expected: DeliveryExpectation, *, retry_seconds: int,
                          error_code: str = "network_unavailable",
                          message_ids: tuple[int, ...] = ()) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.TEMPORARY, duration=retry_seconds,
                           error_code=error_code, message_ids=message_ids)

    def ambiguous_failure(self, expected: DeliveryExpectation, *, retry_seconds: int,
                          error_code: str = "unknown_acceptance",
                          message_ids: tuple[int, ...] = ()) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.AMBIGUOUS, duration=retry_seconds,
                           error_code=error_code, message_ids=message_ids)

    def rate_limit(self, expected: DeliveryExpectation, *, retry_after_seconds: int,
                   message_ids: tuple[int, ...] = ()) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.RATE_LIMIT, duration=retry_after_seconds,
                           error_code="rate_limited", message_ids=message_ids)

    def permanent_failure(self, expected: DeliveryExpectation, *, error_code: str,
                          message_ids: tuple[int, ...] = ()) -> DeliveryResult:
        """Caller supplies a proven blocked/invalid-destination classification."""
        return self._apply(expected, DeliveryOperation.PERMANENT, error_code=error_code,
                           message_ids=message_ids)

    def suspend(self, expected: DeliveryExpectation, *, actor_user_id: int | None = None,
                reason: str = "operator_hold", message_ids: tuple[int, ...] = ()) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.SUSPEND, error_code=reason,
                           actor_user_id=actor_user_id, message_ids=message_ids)

    def revoke(self, expected: DeliveryExpectation) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.REVOKE, error_code="ownership_revoked")

    def recover_abandoned(self, expected: DeliveryExpectation, *, retry_seconds: int) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.RECOVER, duration=retry_seconds,
                           error_code="lease_abandoned")

    def resume(self, expected: DeliveryExpectation, *, actor_user_id: int,
               retry_seconds: int) -> DeliveryResult:
        return self._apply(expected, DeliveryOperation.RESUME, duration=retry_seconds,
                           actor_user_id=actor_user_id)

    def quarantine(self, expected: DeliveryExpectation, *, actor_user_id: int) -> DeliveryResult:
        """Hold a supported envelope; never normalize/repair malformed evidence."""
        return self._apply(expected, DeliveryOperation.QUARANTINE, error_code="invalid_record",
                           actor_user_id=actor_user_id)

    def release_not_sent(self, expected: DeliveryExpectation) -> DeliveryResult:
        """Owning caller guarantees no request began; reserved attempt is retained."""
        return self._apply(expected, DeliveryOperation.NOT_SENT)
