"""Versioned WT notification content; no transport or gameplay execution.

Unknown fields are compatible. Invalid/unsupported extensions are evidence, not
empty queues: callers retain them and expose the validation diagnostic.
"""
from __future__ import annotations

import re
from typing import Any, Mapping

from .event_facts import valid_fact
from .resources import MILITARY_RESOURCES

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


def _validate_extension(state: Mapping[str, Any], *, mode: str) -> None:
    """Validate supported persisted content without consulting today's ownership.

    Capture validates live ownership separately. Frozen registration evidence
    survives later unregistration/reassignment; it never grants send authority.
    G10a accepts only the initial transport state. Later transitions need G10b.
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
    _require(not set(cutovers) - {"wt"}, "unsupported notification family")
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
        cutover = cutovers.get("wt")
        _require(content.get("family") == "wt" and cutover is not None
                 and content.get("cutover_epoch") == cutover["epoch_id"], "notification cutover mismatch")
        _require(_integer(content.get("created_at")) and content["created_at"] >= cutover["established_at"]
                 and _integer(content.get("move"), 1) and cutover["move"] <= content["move"] <= move
                 and isinstance(content.get("country"), str) and bool(content["country"])
                 and isinstance(content.get("cause_id"), str) and bool(content["cause_id"]),
                 "invalid notification content bounds")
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
        semantic = (content["cutover_epoch"], content["move"], content["country"],
                    source["kind"], source["occurrence_id"], content["cause_id"])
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
                     and fact["source"] == {"kind": source["kind"], "id": source["id"]}
                     and fact["related_id"] == source["id"] and fact["move"] == content["move"]
                     and fact["country"] == content["country"] and fact["cause_id"] == content["cause_id"],
                     "notification fact provenance mismatch")
            _require(isinstance(change, dict) and change.get("fact_id") == fact_id
                     and all(key in change and type(change[key]) is type(value) and change[key] == value
                             for key, value in fact["payload"].items())
                     and fact["payload"]["applied_delta"] != 0
                     and fact["payload"]["pool"] == (
                         "aggregate" if fact["payload"]["resource"] in MILITARY_RESOURCES else "regular"),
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
            expected = initial_transport(content["created_at"])
            _require(isinstance(deliveries[key], dict) and all(
                name in deliveries[key] and type(deliveries[key][name]) is type(value)
                and deliveries[key][name] == value for name, value in expected.items()),
                "unsupported/noninitial notification transport")


def validate_extension(state: Mapping[str, Any], *, mode: str) -> None:
    try:
        _validate_extension(state, mode=mode)
    except NotificationValidationError:
        raise
    except (KeyError, TypeError, ValueError, AttributeError, OverflowError):
        raise NotificationValidationError("malformed notification extension") from None
