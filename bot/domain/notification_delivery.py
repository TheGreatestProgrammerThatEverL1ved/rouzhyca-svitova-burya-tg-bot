"""Pure finite delivery transitions. No Telegram, clocks, storage or gameplay."""
from __future__ import annotations

from copy import deepcopy
from enum import Enum
from typing import Any

from .private_notifications import ATTEMPT_ERROR_CODES, valid_timestamp


# Delivery admission is separate from capture: new captured families need an
# explicit renderer/worker rollout before they can use a runtime send permit.
DELIVERY_FAMILIES = frozenset({"wt", "production", "trigger", "resolution"})


class DeliveryConflict(ValueError):
    """A stale expectation, illegal transition or ineligible operation; no write."""


class DeliveryClockError(ValueError):
    """Clock is invalid or behind durable chronology; wait for correction."""


class DeliveryOperation(Enum):
    CLAIM = "claim"
    RENEW = "renew"
    CONFIRM = "confirm"
    TEMPORARY = "temporary"
    AMBIGUOUS = "ambiguous"
    RATE_LIMIT = "rate_limit"
    PERMANENT = "permanent"
    SUSPEND = "suspend"
    REVOKE = "revoke"
    RECOVER = "recover"
    RESUME = "resume"
    QUARANTINE = "quarantine"
    NOT_SENT = "not_sent"


ERRORS = {
    DeliveryOperation.TEMPORARY: ATTEMPT_ERROR_CODES["temporary"],
    DeliveryOperation.AMBIGUOUS: ATTEMPT_ERROR_CODES["ambiguous"],
    DeliveryOperation.RATE_LIMIT: ATTEMPT_ERROR_CODES["rate_limited"],
    DeliveryOperation.PERMANENT: ATTEMPT_ERROR_CODES["permanent_failed"],
    DeliveryOperation.SUSPEND: ATTEMPT_ERROR_CODES["suspended"],
    DeliveryOperation.REVOKE: ATTEMPT_ERROR_CODES["revoked"],
    DeliveryOperation.RECOVER: ATTEMPT_ERROR_CODES["abandoned"],
    DeliveryOperation.QUARANTINE: frozenset({"invalid_record"}),
}
ALLOWED = {
    DeliveryOperation.CLAIM: {"pending", "retry_wait"},
    DeliveryOperation.RENEW: {"claimed"},
    DeliveryOperation.CONFIRM: {"claimed"},
    DeliveryOperation.TEMPORARY: {"claimed"},
    DeliveryOperation.AMBIGUOUS: {"claimed"},
    DeliveryOperation.RATE_LIMIT: {"claimed"},
    DeliveryOperation.PERMANENT: {"claimed"},
    DeliveryOperation.SUSPEND: {"pending", "retry_wait", "claimed"},
    DeliveryOperation.REVOKE: {"pending", "retry_wait", "claimed", "suspended", "permanent_failed"},
    DeliveryOperation.RECOVER: {"claimed"},
    DeliveryOperation.RESUME: {"suspended", "permanent_failed"},
    DeliveryOperation.QUARANTINE: {"pending", "retry_wait", "suspended", "permanent_failed"},
    DeliveryOperation.NOT_SENT: {"claimed"},
}


def transition_delivery(row: dict[str, Any], *, operation: DeliveryOperation, now: int,
                        worker_boot_id: str, generation: int, instance_id: str, mode: str,
                        token: str | None = None, duration: int = 0,
                        error_code: str | None = None, message_ids: tuple[int, ...] = (),
                        actor_user_id: int | None = None) -> dict[str, Any]:
    """Build a new row. Authority, CAS and live-task proofs belong to the service.

    `duration` is an explicit lease or retry interval, not a scheduler default.
    Regressed clocks fail closed without changing history. Forward jumps never
    override the service's proof that a claim has no known live local task.
    """
    if row["status"] not in ALLOWED[operation]:
        raise DeliveryConflict("illegal delivery transition")
    if not valid_timestamp(now) or now < row["updated_at"]:
        raise DeliveryClockError("delivery clock precedes durable state or is invalid")
    timed = operation in {DeliveryOperation.CLAIM, DeliveryOperation.RENEW,
                          DeliveryOperation.TEMPORARY, DeliveryOperation.AMBIGUOUS,
                          DeliveryOperation.RATE_LIMIT, DeliveryOperation.RECOVER,
                          DeliveryOperation.RESUME}
    if timed and (type(duration) is not int or duration < 1 or not valid_timestamp(now + duration)):
        raise ValueError("invalid delivery interval")
    if operation in ERRORS and error_code not in ERRORS[operation]:
        raise ValueError("unsupported safe delivery error code")
    if (not isinstance(message_ids, tuple) or any(type(item) is not int or item < 1 for item in message_ids)
            or len(set(message_ids)) != len(message_ids)):
        raise ValueError("invalid successful message IDs")
    if operation == DeliveryOperation.CONFIRM and not message_ids:
        raise ValueError("confirmation requires successful message IDs")
    if message_ids and operation in {DeliveryOperation.CLAIM, DeliveryOperation.RENEW,
                                     DeliveryOperation.RECOVER, DeliveryOperation.RESUME,
                                     DeliveryOperation.QUARANTINE, DeliveryOperation.NOT_SENT}:
        raise ValueError("operation cannot add message evidence")
    result = deepcopy(row)
    result.setdefault("ambiguous_delivery", False)
    result["updated_at"] = now
    if operation == DeliveryOperation.CLAIM:
        if now < row["next_attempt_at"]:
            raise DeliveryConflict("delivery is not due")
        result["status"] = "claimed"
        result["attempt_count"] += 1
        result["last_attempt_at"] = now
        result["lease"] = {"token": token, "worker_boot_id": worker_boot_id,
                           "claimed_generation": generation, "instance_id": instance_id,
                           "mode": mode, "expires_at": now + duration}
        result["attempt_history"].append({
            "attempt": result["attempt_count"], "token": token,
            "worker_boot_id": worker_boot_id, "claimed_generation": generation,
            "instance_id": instance_id, "mode": mode, "started_at": now,
            "lease_expires_at": now + duration, "finished_at": None,
            "outcome": None, "message_ids": [], "error": None,
        })
    elif operation == DeliveryOperation.RENEW:
        expires = max(row["lease"]["expires_at"], now + duration)
        result["lease"]["expires_at"] = expires
        result["attempt_history"][-1]["lease_expires_at"] = expires
        return result
    else:
        target = {
            DeliveryOperation.CONFIRM: "confirmed", DeliveryOperation.TEMPORARY: "retry_wait",
            DeliveryOperation.AMBIGUOUS: "retry_wait", DeliveryOperation.RATE_LIMIT: "retry_wait",
            DeliveryOperation.PERMANENT: "permanent_failed", DeliveryOperation.SUSPEND: "suspended",
            DeliveryOperation.REVOKE: "revoked", DeliveryOperation.RECOVER: "retry_wait",
            DeliveryOperation.RESUME: "retry_wait", DeliveryOperation.QUARANTINE: "quarantined",
            DeliveryOperation.NOT_SENT: "pending",
        }[operation]
        result["status"] = target
        ambiguous = operation in {DeliveryOperation.AMBIGUOUS, DeliveryOperation.RECOVER} or (
            bool(message_ids) and operation != DeliveryOperation.CONFIRM)
        if operation in ERRORS:
            # Preserve compatible extension fields on the current error object.
            result["last_error"] = {**(row["last_error"] or {}), "code": error_code,
                                    "ambiguous": ambiguous, "at": now}
        elif operation == DeliveryOperation.CONFIRM:
            result["last_error"] = None
            result["confirmed_at"] = now
        if row["status"] == "claimed":
            attempt = result["attempt_history"][-1]
            attempt["lease_evidence"] = deepcopy(result["lease"])
            if row["last_error"] is not None:
                attempt["previous_error"] = deepcopy(row["last_error"])
            outcome = {DeliveryOperation.CONFIRM: "confirmed",
                       DeliveryOperation.SUSPEND: "suspended",
                       DeliveryOperation.REVOKE: "revoked",
                       DeliveryOperation.RATE_LIMIT: "rate_limited",
                       DeliveryOperation.PERMANENT: "permanent_failed",
                       DeliveryOperation.RECOVER: "abandoned"}.get(operation, operation.value)
            attempt.update(finished_at=now, outcome=outcome, message_ids=list(message_ids),
                           error=deepcopy(result["last_error"]) if operation in ERRORS else None)
        for message_id in message_ids:
            if message_id not in result["message_ids"]:
                result["message_ids"].append(message_id)
        result["ambiguous_delivery"] = result["ambiguous_delivery"] or ambiguous
        result["lease"] = None
        if (operation in {DeliveryOperation.SUSPEND, DeliveryOperation.RESUME, DeliveryOperation.QUARANTINE}
                and actor_user_id is not None):
            result["operator_actions"].append({
                "action": operation.value, "actor_user_id": actor_user_id, "at": now,
                "reason": error_code if operation != DeliveryOperation.RESUME else row["last_error"]["code"],
                "expected_status": row["status"], "expected_attempt_count": row["attempt_count"],
            })
    result["retry_eligible"] = result["status"] in {"pending", "retry_wait"}
    result["next_attempt_at"] = (now + duration if result["status"] == "retry_wait"
                                 else now if result["status"] == "pending" else None)
    return result
