"""Versioned private notification content; no transport or gameplay execution.

Unknown fields are compatible. Invalid/unsupported extensions are evidence, not
empty queues: callers retain them and expose the validation diagnostic.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from .event_facts import valid_fact
from .resources import MILITARY_RESOURCES
from .resolutions import has_public_decision_outcome
from .resolution_notifications import applied_resolution, resolution_metadata, resolution_source
from .trigger_notifications import applied_occurrence, trigger_timing, verifies_spirit

MODES = {"normal", "testing", "showcase"}
RECEIPT_FIELDS = ("threshold", "revision", "move", "wt", "source")


class NotificationValidationError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise NotificationValidationError(message)


def _integer(value: Any, minimum: int = 0) -> bool:
    return type(value) is int and value >= minimum


def _identity(value: Any, prefix: str) -> bool:
    return isinstance(value, str) and re.fullmatch(prefix + r":[0-9a-f]{32}", value) is not None


def initial_transport(now: int) -> dict[str, Any]:
    return {"status": "pending", "attempt_count": 0, "created_at": now,
            "updated_at": now, "last_attempt_at": None, "next_attempt_at": now,
            "retry_eligible": True, "lease": None, "confirmed_at": None,
            "message_ids": [], "last_error": None, "attempt_history": [],
            "operator_actions": []}


DELIVERY_STATES = frozenset({"pending", "claimed", "retry_wait", "confirmed",
                             "permanent_failed", "suspended", "revoked", "quarantined"})
ATTEMPT_ERROR_CODES = {
    "temporary": frozenset({"network_unavailable", "service_unavailable"}),
    "ambiguous": frozenset({"timeout", "connection_lost", "unknown_acceptance"}),
    "rate_limited": frozenset({"rate_limited"}),
    "permanent_failed": frozenset({"bot_blocked", "invalid_destination"}),
    "suspended": frozenset({"operator_hold", "rendering_invalid", "unknown_error"}),
    "revoked": frozenset({"ownership_revoked"}), "abandoned": frozenset({"lease_abandoned"}),
}
ERROR_CODES = frozenset().union(*ATTEMPT_ERROR_CODES.values(), {"invalid_record"})
ATTEMPT_OUTCOMES = frozenset(ATTEMPT_ERROR_CODES) | {"confirmed", "not_sent"}
MAX_TIMESTAMP = 253402300799  # Last representable UTC second in year 9999.


def valid_timestamp(value: Any) -> bool:
    return _integer(value) and value <= MAX_TIMESTAMP


def _message_ids(value: Any) -> bool:
    return (isinstance(value, list) and all(_integer(item, 1) for item in value)
            and len(value) == len(set(value)))


def _safe_error(value: Any, *, at_most: int) -> bool:
    return (isinstance(value, dict) and value.get("code") in ERROR_CODES
            and type(value.get("ambiguous")) is bool and valid_timestamp(value.get("at"))
            and value["at"] <= at_most)


def validate_transport(row: Any, *, created_at: int, instance_id: str, mode: str) -> None:
    """Strict supported state, preserving compatible unknown fields at every level.

    Legacy G10a pending rows need no migration. Unknown/malformed states stay
    inert through the existing extension diagnostic, never coerced into pending.
    """
    _require(isinstance(row, dict), "invalid delivery record")
    _require(all(key in row for key in initial_transport(created_at)), "incomplete delivery record")
    status = row.get("status")
    _require(status in DELIVERY_STATES, "unsupported delivery state")
    count, updated = row.get("attempt_count"), row.get("updated_at")
    _require(_integer(count) and row.get("created_at") == created_at
             and type(row.get("created_at")) is int and valid_timestamp(created_at)
             and valid_timestamp(updated) and updated >= created_at, "invalid delivery chronology")
    scheduled = status in {"pending", "retry_wait"}
    _require(type(row.get("retry_eligible")) is bool and row["retry_eligible"] == scheduled
             and ((valid_timestamp(row.get("next_attempt_at"))
                   and row["next_attempt_at"] >= created_at) if scheduled
                  else row.get("next_attempt_at", False) is None), "invalid delivery schedule")
    _require(_message_ids(row.get("message_ids")), "invalid message evidence")
    history, audit = row.get("attempt_history"), row.get("operator_actions")
    _require(isinstance(history, list) and len(history) == count
             and isinstance(audit, list), "invalid delivery history")
    _require(type(row.get("ambiguous_delivery", False)) is bool
             and (count == 0 or "ambiguous_delivery" in row), "invalid ambiguity flag")
    if status == "pending" and count == 0:
        _require(all(type(row[key]) is type(value) and row[key] == value
                     for key, value in initial_transport(created_at).items()),
                 "inconsistent initial delivery")
    tokens, evidence, previous = set(), [], created_at
    ambiguous = False
    for number, attempt in enumerate(history, 1):
        _require(isinstance(attempt, dict) and type(attempt.get("attempt")) is int
                 and attempt["attempt"] == number and _identity(attempt.get("token"), "attempt")
                 and attempt["token"] not in tokens
                 and _identity(attempt.get("worker_boot_id"), "boot")
                 and _integer(attempt.get("claimed_generation"))
                 and attempt.get("instance_id") == instance_id and attempt.get("mode") == mode,
                 "invalid attempt identity")
        tokens.add(attempt["token"])
        start, finish = attempt.get("started_at"), attempt.get("finished_at")
        _require(valid_timestamp(start) and previous <= start <= updated
                 and valid_timestamp(attempt.get("lease_expires_at"))
                 and attempt["lease_expires_at"] > start
                 and _message_ids(attempt.get("message_ids")), "invalid attempt evidence")
        if finish is None:
            _require(number == count and status == "claimed" and attempt.get("outcome") is None
                     and attempt.get("error", False) is None and not attempt["message_ids"],
                     "invalid open attempt")
            previous = start
        else:
            _require(valid_timestamp(finish) and start <= finish <= updated
                     and attempt.get("outcome") in ATTEMPT_OUTCOMES, "invalid closed attempt")
            error = attempt.get("error")
            _require((error is None if attempt["outcome"] in {"confirmed", "not_sent"}
                      else _safe_error(error, at_most=finish) and error["at"] == finish),
                     "invalid attempt error")
            if attempt["outcome"] in ATTEMPT_ERROR_CODES:
                _require(error["code"] in ATTEMPT_ERROR_CODES[attempt["outcome"]],
                         "attempt classification mismatch")
                _require(not attempt["message_ids"] or error["ambiguous"],
                         "partial delivery requires ambiguity")
            if attempt["outcome"] == "not_sent":
                _require(not attempt["message_ids"], "unsent attempt has delivery evidence")
            if attempt["outcome"] == "confirmed":
                _require(number == count and status == "confirmed" and bool(attempt["message_ids"]),
                         "confirmed attempt cannot retry")
            lease_evidence = attempt.get("lease_evidence")
            _require(isinstance(lease_evidence, dict)
                     and all(type(lease_evidence.get(key)) is type(attempt[key])
                             and lease_evidence.get(key) == attempt[key] for key in
                             ("token", "worker_boot_id", "claimed_generation", "instance_id", "mode"))
                     and type(lease_evidence.get("expires_at")) is int
                     and lease_evidence["expires_at"] == attempt["lease_expires_at"],
                     "closed attempt lease evidence mismatch")
            if attempt["outcome"] in {"ambiguous", "abandoned"}:
                _require(error["ambiguous"], "missing delivery ambiguity")
            ambiguous = ambiguous or bool(error and error["ambiguous"])
            previous = finish
        for message_id in attempt["message_ids"]:
            if message_id not in evidence:
                evidence.append(message_id)
    _require(evidence == row["message_ids"] and row.get("ambiguous_delivery", False) == ambiguous,
             "delivery evidence differs from history")
    _require(row.get("last_attempt_at", False) == (history[-1]["started_at"] if history else None)
             and (row.get("last_attempt_at") is None or type(row["last_attempt_at"]) is int),
             "invalid last attempt timestamp")
    error = row.get("last_error", False)
    _require(error is None or (_safe_error(error, at_most=updated) and error["at"] >= created_at
                               and (not error["ambiguous"] or ambiguous)), "invalid safe error status")
    lease = row.get("lease", False)
    if status == "claimed":
        _require(bool(history) and isinstance(lease, dict), "missing claim lease")
        attempt = history[-1]
        _require(attempt["finished_at"] is None
                 and all(type(lease.get(key)) is type(attempt[key]) and lease.get(key) == attempt[key] for key in
                         ("token", "worker_boot_id", "claimed_generation", "instance_id", "mode"))
                 and lease.get("expires_at") == attempt["lease_expires_at"]
                 and type(lease.get("expires_at")) is int, "claim lease mismatch")
    else:
        _require(lease is None and all(item["finished_at"] is not None for item in history),
                 "inactive delivery retains claim")
    confirmed = row.get("confirmed_at", False)
    if status == "confirmed":
        _require(bool(history) and history[-1]["outcome"] == "confirmed"
                 and valid_timestamp(confirmed) and confirmed == history[-1]["finished_at"] == updated
                 and error is None,
                 "invalid confirmation evidence")
    else:
        _require(confirmed is None, "unconfirmed delivery has confirmation")
    if status == "retry_wait":
        _require(bool(history) or bool(audit), "retry has no provenance")
        _require(row["next_attempt_at"] > updated, "retry precedes update")
        resumed = bool(audit) and audit[-1].get("action") == "resume" and audit[-1].get("at") == updated
        _require((bool(history) and history[-1]["outcome"] in {
            "temporary", "ambiguous", "rate_limited", "abandoned"}
            and history[-1]["error"] == error and history[-1]["finished_at"] == updated) or resumed,
            "retry lacks a retryable outcome or operator recovery")
    if status == "pending" and count:
        _require(history[-1]["outcome"] == "not_sent" and history[-1]["finished_at"] == updated
                 and row["next_attempt_at"] == updated, "pending attempt was not released")
    if status == "permanent_failed":
        _require(bool(history) and history[-1]["outcome"] == status
                 and error == history[-1]["error"] and history[-1]["finished_at"] == updated,
                 "permanent failure lacks proof classification")
    if status in {"revoked", "suspended", "quarantined"}:
        _require(error is not None and error["code"] in {
            "revoked": {"ownership_revoked"},
            "suspended": {"operator_hold", "rendering_invalid", "unknown_error"},
            "quarantined": {"invalid_record"},
        }[status] and error["at"] == updated, "invalid hold classification")
    if status in {"suspended", "quarantined"}:
        operator_hold = (bool(audit) and audit[-1].get("action") == {
            "suspended": "suspend", "quarantined": "quarantine"}[status] and audit[-1].get("at") == updated)
        worker_hold = (status == "suspended" and bool(history) and history[-1]["outcome"] == "suspended"
                       and history[-1]["finished_at"] == updated and history[-1]["error"] == error
                       and error["code"] in {"rendering_invalid", "unknown_error"})
        _require(operator_hold or worker_hold, "hold lacks operator or worker provenance")
    previous_action_at = created_at
    for action in audit:
        _require(isinstance(action, dict) and _integer(action.get("actor_user_id"), 1)
                 and valid_timestamp(action.get("at")) and previous_action_at <= action["at"] <= updated
                 and action.get("action") in {"suspend", "resume", "quarantine"}
                 and action.get("reason") in ERROR_CODES
                 and action.get("expected_status") in DELIVERY_STATES
                 and _integer(action.get("expected_attempt_count"))
                 and action["expected_attempt_count"] <= count, "invalid operator audit")
        previous_action_at = action["at"]


def _validate_wt_source(state: Mapping[str, Any], content: dict[str, Any]) -> None:
    source = content.get("source")
    _require(isinstance(source, dict) and source.get("kind") == "wt_threshold"
             and isinstance(source.get("id"), str) and source["id"].isdecimal()
             and str(int(source["id"])) == source["id"] and int(source["id"]) > 0
             and source.get("occurrence_id") == f"wt_threshold:{source['id']}"
             and _integer(source.get("revision"), 1), "invalid notification source")
    receipt = content.get("receipt")
    live_receipt = state.get("wt_threshold_receipts", {}).get(source["id"], {})
    _require(isinstance(receipt, dict) and all(key in receipt for key in RECEIPT_FIELDS)
             and all(receipt[key] == live_receipt.get(key) for key in RECEIPT_FIELDS)
             and type(receipt["threshold"]) is int and receipt["threshold"] == int(source["id"])
             and type(receipt["revision"]) is int and receipt["revision"] == source["revision"]
             and type(receipt["move"]) is int and receipt["move"] == content["move"]
             and type(receipt["wt"]) is int and receipt["source"] in {"automatic", "manual"},
             "notification receipt mismatch")
    metadata = content.get("source_metadata")
    _require(isinstance(metadata, dict) and metadata.get("attribution") == "wt"
             and type(metadata.get("threshold")) is int and metadata["threshold"] == receipt["threshold"]
             and metadata.get("firing") == receipt["source"]
             and type(metadata.get("tension_at_firing")) is int and metadata["tension_at_firing"] == receipt["wt"]
             and (metadata.get("building_base_increment_at_firing") is None
                  or _integer(metadata["building_base_increment_at_firing"]))
             and metadata.get("label") is None and metadata.get("spirit") is None,
             "invalid notification metadata")


def _validate_extension(state: Mapping[str, Any], *, mode: str) -> None:
    """Validate supported persisted content without consulting today's ownership.

    Capture validates live ownership separately. Frozen registration evidence
    survives later unregistration/reassignment; it never grants send authority.
    Transport consistency is independent of current send-time authorization.
    """
    if "private_notifications" not in state:
        return
    ext = state["private_notifications"]
    _require(isinstance(ext, dict), "notification extension must be an object")
    _require(type(ext.get("schema_version")) is int and ext["schema_version"] == 1,
             "unsupported notification schema version")
    _require(_identity(ext.get("instance_id"), "db"), "invalid notification instance ID")
    _require(mode in MODES and ext.get("mode") == mode, "notification mode mismatch")
    _require(_integer(ext.get("next_group_sequence"), 1), "invalid notification sequence")
    cutovers, groups = ext.get("cutovers"), ext.get("groups")
    _require(isinstance(cutovers, dict) and isinstance(groups, dict), "invalid notification collections")
    _require(not set(cutovers) - {"wt", "production", "trigger", "resolution"}, "unsupported notification family")
    sequence = state.get("sequence", {}).get("event_fact_id")
    _require(_integer(sequence), "invalid notification fact sequence")
    move = state.get("global_variables", {}).get("move_number")
    _require(_integer(move, 1), "invalid notification move")
    for cutover in cutovers.values():
        _require(isinstance(cutover, dict), "invalid notification cutover")
        _require(type(cutover.get("schema_version")) is int and cutover["schema_version"] == 1,
                 "unsupported cutover schema version")
        _require(_identity(cutover.get("epoch_id"), "cut"), "invalid cutover epoch")
        _require(_integer(cutover.get("established_at")) and _integer(cutover.get("move"), 1)
                 and _integer(cutover.get("actor_user_id"), 1)
                 and _integer(cutover.get("after_event_fact_sequence"))
                 and cutover["after_event_fact_sequence"] <= sequence and cutover["move"] <= move,
                 "invalid notification cutover bounds")
    seen_facts: set[str] = set()
    seen_semantics: set[tuple] = set()
    resolution_operations: set[tuple[str, str]] = set()
    for group_id, group in groups.items():
        _require(isinstance(group, dict), "invalid notification group")
        content, transport = group.get("content"), group.get("transport")
        _require(isinstance(content, dict) and isinstance(transport, dict), "invalid notification envelope")
        prefix = "notice:" + ext["instance_id"][3:] + ":"
        _require(isinstance(group_id, str) and group_id.startswith(prefix)
                 and re.fullmatch(r"[1-9][0-9]*", group_id[len(prefix):]) is not None,
                 "invalid notification group ID")
        _require(int(group_id[len(prefix):]) < ext["next_group_sequence"], "notification sequence trails groups")
        _require(type(content.get("schema_version")) is int and content["schema_version"] == 1,
                 "unsupported content schema version")
        _require(content.get("id") == group_id and content.get("instance_id") == ext["instance_id"]
                 and content.get("mode") == mode, "notification identity mismatch")
        family = content.get("family")
        _require(family in {"wt", "production", "trigger", "resolution"}, "unsupported notification family")
        cutover = cutovers.get(family)
        _require(cutover is not None
                 and content.get("cutover_epoch") == cutover["epoch_id"], "notification cutover mismatch")
        _require(_integer(content.get("created_at")) and content["created_at"] >= cutover["established_at"]
                 and _integer(content.get("move"), 1) and cutover["move"] <= content["move"] <= move
                 and isinstance(content.get("country"), str) and bool(content["country"])
                 and isinstance(content.get("cause_id"), str) and bool(content["cause_id"]),
                 "invalid notification content bounds")
        source = content.get("source")
        if family == "wt":
            _validate_wt_source(state, content)
        elif family == "production":
            production_id = f"{content['move']}:{content['country']}"
            _require(isinstance(source, dict) and source.get("kind") == "production"
                     and source.get("id") == production_id
                     and source.get("occurrence_id") == f"production:{production_id}"
                     and source.get("revision", False) is None
                     and content["cause_id"] == f"move:{content['move']}"
                     and content.get("receipt", False) is None,
                     "invalid production notification source")
            metadata = content.get("source_metadata")
            _require(isinstance(metadata, dict) and metadata.get("attribution") == "production"
                     and metadata.get("label", False) is None and metadata.get("spirit", False) is None,
                     "invalid production notification metadata")
        elif family == "trigger":
            _require(isinstance(source, dict) and source.get("kind") == "trigger_occurrence"
                     and source.get("occurrence_id") == content["cause_id"]
                     and content.get("receipt", False) is None, "invalid Trigger notification source")
        else:
            _require(isinstance(source, dict) and source.get("kind") == "resolution"
                     and source.get("occurrence_id") == content["cause_id"]
                     and content.get("receipt", False) is None, "invalid Resolution notification source")
        semantic = ((family, content["move"], content["country"]) if family == "production" else
                    (content["cutover_epoch"], content["move"], content["country"],
                     source["kind"], source["occurrence_id"], content["cause_id"]))
        _require(semantic not in seen_semantics, "duplicate notification occurrence/country")
        seen_semantics.add(semantic)
        fact_ids, changes = content.get("fact_ids"), content.get("changes")
        _require(isinstance(fact_ids, list) and bool(fact_ids) and isinstance(changes, list)
                 and len(fact_ids) == len(changes), "invalid notification changes")
        last_number = cutover["after_event_fact_sequence"]
        for fact_id, change in zip(fact_ids, changes):
            _require(isinstance(fact_id, str) and re.fullmatch(r"event:[1-9][0-9]*", fact_id) is not None,
                     "invalid notification fact ID")
            number = int(fact_id[6:])
            _require(last_number < number <= sequence and fact_id not in seen_facts,
                     "duplicate or unordered notification fact")
            last_number = number
            seen_facts.add(fact_id)
            fact = state.get("event_facts", {}).get(fact_id)
            _require(valid_fact(fact) and fact["kind"] == "resource_changed"
                     and fact["move"] == content["move"] and fact["country"] == content["country"]
                     and fact["cause_id"] == content["cause_id"], "notification fact provenance mismatch")
            if family == "wt":
                expected_source = {"kind": source["kind"], "id": source["id"]}
                expected_related = source["id"]
                expected_pool = "aggregate" if fact["payload"]["resource"] in MILITARY_RESOURCES else "regular"
            elif family == "production":
                resource = fact["payload"]["resource"]
                _require(resource in {"money", "divisions", "ships"}, "invalid production resource")
                expected_source = {"kind": "production", "id": f"{source['id']}:{resource}"}
                expected_related, expected_pool = None, "regular"
            elif family == "trigger":
                occurrence = applied_occurrence(state, fact)
                _require(source.get("id") == occurrence["trigger"]["id"]
                         and type(source.get("revision")) is int
                         and source["revision"] == occurrence["trigger"]["revision"],
                         "Trigger notification source differs from occurrence")
                metadata = content.get("source_metadata")
                origin = occurrence["source"]["kind"]
                attribution = "decision_trigger" if origin == "decision_used" else "trigger"
                _require(isinstance(metadata, dict) and metadata.get("origin_kind") == origin
                         and metadata.get("timing") == trigger_timing(occurrence)
                         and metadata.get("label", False) is None,
                         "invalid Trigger notification metadata")
                spirit = metadata.get("spirit", False)
                if spirit is None:
                    _require(metadata.get("attribution") == attribution, "invalid Trigger attribution")
                else:
                    _require(isinstance(spirit, dict) and metadata.get("attribution") == "own_spirit"
                             and verifies_spirit(state, occurrence, country=content["country"], spirit=spirit,
                                                 before_fact_id=fact_ids[0]),
                             "unverified Spirit attribution")
                expected_source, expected_related = fact["source"], None
                expected_pool = fact["payload"]["pool"]  # Checked against the accepted operation above.
            else:
                record = applied_resolution(state, fact)
                operation = (record["id"], fact["source"]["id"])
                _require(operation not in resolution_operations, "duplicate Resolution operation fact")
                resolution_operations.add(operation)
                metadata = content.get("source_metadata")
                _require(not has_public_decision_outcome(record)
                         and all(type(source.get(key)) is type(value) and source[key] == value
                                 for key, value in resolution_source(record).items())
                         and isinstance(metadata, dict)
                         and all(key in metadata and metadata[key] == value
                                 for key, value in resolution_metadata(record).items()),
                         "Resolution notification source differs from accepted request")
                expected_source, expected_related = fact["source"], None
                expected_pool = fact["payload"]["pool"]  # Checked against the accepted operation above.
            _require(fact["source"] == expected_source and fact["related_id"] == expected_related,
                     "notification fact provenance mismatch")
            _require(isinstance(change, dict) and change.get("fact_id") == fact_id
                     and all(key in change and type(change[key]) is type(value) and change[key] == value
                             for key, value in fact["payload"].items())
                     and fact["payload"]["applied_delta"] != 0
                     and fact["payload"]["pool"] == expected_pool,
                     "notification change differs from applied fact")
        recipients = content.get("recipient_ids")
        _require(isinstance(recipients, list) and all(_integer(user_id, 1) for user_id in recipients)
                 and recipients == sorted(set(recipients)), "invalid frozen recipients")
        evidence = content.get("recipient_evidence")
        deliveries = transport.get("recipients")
        keys = {str(user_id) for user_id in recipients}
        _require(isinstance(evidence, dict) and set(evidence) == keys
                 and isinstance(deliveries, dict) and set(deliveries) == keys, "recipient envelope mismatch")
        for key in keys:
            _require(isinstance(evidence[key], dict) and evidence[key].get("registered") is True
                     and evidence[key].get("country") == content["country"], "missing registration evidence")
            validate_transport(deliveries[key], created_at=content["created_at"],
                               instance_id=ext["instance_id"], mode=mode)


def validate_extension(state: Mapping[str, Any], *, mode: str) -> None:
    try:
        _validate_extension(state, mode=mode)
    except NotificationValidationError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise NotificationValidationError("malformed notification extension") from None
