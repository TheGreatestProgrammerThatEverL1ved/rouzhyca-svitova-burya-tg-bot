"""Small, source-owned facts for Trigger v2's future consumers.

Existing decision uses, completed trades, wars and WT receipts remain their own
authoritative records. This collection holds only facts with no such ledger.
"""
from __future__ import annotations

import re
from typing import Any, Iterator, Mapping


KINDS = {"move_opened", "spirit_changed", "resource_changed", "construction_completed",
         "world_war_changed"}


def valid_fact(value: Any) -> bool:
    if not isinstance(value, dict) or set(value) != {
        "id", "kind", "move", "source", "cause_id", "country", "related_id", "payload"
    }:
        return False
    source = value["source"]
    if (not isinstance(value["kind"], str) or value["kind"] not in KINDS
            or type(value["move"]) is not int or value["move"] < 1
            or not isinstance(value["id"], str) or not re.fullmatch(r"event:[1-9][0-9]*", value["id"])
            or not isinstance(source, dict) or set(source) != {"kind", "id"}
            or any(not isinstance(source[key], str) or not source[key] for key in source)
            or not isinstance(value["cause_id"], str) or not value["cause_id"]
            or value["country"] is not None and not isinstance(value["country"], str)
            or value["related_id"] is not None and not isinstance(value["related_id"], str)
            or not isinstance(value["payload"], dict)):
        return False
    payload = value["payload"]
    if value["kind"] == "resource_changed":
        return (set(payload) == {"resource", "pool", "before", "after", "requested_delta", "applied_delta"}
                and isinstance(payload["resource"], str) and bool(payload["resource"])
                and isinstance(payload["pool"], str)
                and payload["pool"] in {"regular", "aggregate", "cap_exempt"}
                and all(type(payload[key]) is int for key in
                        ("before", "after", "requested_delta", "applied_delta"))
                and payload["after"] - payload["before"] == payload["applied_delta"]
                and isinstance(value["country"], str))
    if value["kind"] == "construction_completed":
        return (set(payload) == {"resource", "quantity"}
                and isinstance(payload["resource"], str)
                and payload["resource"] in {"factories", "military_factories", "shipyards"}
                and type(payload["quantity"]) is int and payload["quantity"] > 0
                and isinstance(value["country"], str))
    if value["kind"] == "spirit_changed":
        return (set(payload) == {"spirit_id", "active"}
                and isinstance(payload["spirit_id"], str) and bool(payload["spirit_id"])
                and type(payload["active"]) is bool and isinstance(value["country"], str))
    if value["kind"] == "world_war_changed":
        return (set(payload) == {"before", "after"}
                and payload["before"] in (0, 1) and payload["after"] in (0, 1)
                and type(payload["before"]) is int and type(payload["after"]) is int
                and payload["before"] != payload["after"])
    return payload == {} and value["country"] is None


def append_fact(state: dict[str, Any], kind: str, *, source_kind: str, source_id: str,
                cause_id: str, country: str | None = None, related_id: str | None = None,
                payload: Mapping[str, Any] | None = None, move: int | None = None) -> dict[str, Any]:
    records = state.setdefault("event_facts", {})
    if not isinstance(records, dict):
        raise ValueError("event_facts collection is malformed")
    sequence = state.setdefault("sequence", {})
    number = sequence.get("event_fact_id", 0)
    if type(number) is not int or number < 0:
        raise ValueError("event fact sequence is malformed")
    fact_id = f"event:{number + 1}"
    if fact_id in records:
        raise ValueError("event fact ID already exists")
    fact = {"id": fact_id, "kind": kind,
            "move": move if move is not None else int(state["global_variables"]["move_number"]),
            "source": {"kind": source_kind, "id": source_id}, "cause_id": cause_id,
            "country": country, "related_id": related_id, "payload": dict(payload or {})}
    if not valid_fact(fact):
        raise ValueError("invalid event fact")
    records[fact_id] = fact
    sequence["event_fact_id"] = number + 1
    return fact


def mark_recovery_cutover(state: dict[str, Any]) -> None:
    """Record the last point at which balances changed without gameplay facts."""
    state["event_fact_coverage"] = {
        "status": "incomplete_before_cutover",
        "cutover_move": int(state["global_variables"]["move_number"]),
        "cutover_sequence": state["sequence"].get("event_fact_id", 0),
    }
    from .trigger_counters import valid_progress
    for progress in state.get("trigger_counter_progress", {}).values():
        if not valid_progress(progress):
            raise ValueError("invalid Trigger counter progress")
        progress.update(
            cutover_event_fact_id=state["sequence"].get("event_fact_id", 0),
            cutover_trade_sequence=state["sequence"].get("trade_completion_id", 0),
            last_event_fact_id=state["sequence"].get("event_fact_id", 0),
            last_trade_sequence=state["sequence"].get("trade_completion_id", 0),
            event_coverage="incomplete_before_cutover",
            move=None, remainder=0,
        )


def resource_change(state: dict[str, Any], *, source_kind: str, source_id: str,
                    cause_id: str, country: str, resource: str, before: int,
                    requested_delta: int, after: int, related_id: str | None = None,
                    pool: str = "regular") -> None:
    if before == after and requested_delta == 0:
        return
    append_fact(state, "resource_changed", source_kind=source_kind, source_id=source_id,
                cause_id=cause_id, country=country, related_id=related_id,
                payload={"resource": resource, "pool": pool, "before": before, "after": after,
                         "requested_delta": requested_delta, "applied_delta": after - before})


def reconcile_caps(state: dict[str, Any], *, since_sequence: int,
                   haircuts: Mapping[tuple[str, str], int]) -> None:
    """Assign a move's deferred cap losses to its latest positive operations.

    Cap enforcement still happens at its historical end-of-move boundary. A
    reduction not attributable to a positive operation is normalization and
    does not become a gameplay fact.
    """
    if not any(amount != 0 for amount in haircuts.values()) or "event_facts" not in state:
        return
    records = state["event_facts"]
    latest = state["sequence"]["event_fact_id"]
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for number in range(since_sequence + 1, latest + 1):
        fact = records.get(f"event:{number}")
        if (fact and fact["kind"] == "resource_changed"
                and fact["payload"]["pool"] != "cap_exempt"):
            key = fact["country"], fact["payload"]["resource"]
            if haircuts.get(key, 0) != 0:
                grouped.setdefault(key, []).append(fact)
    for key, facts in grouped.items():
        remaining = haircuts[key]
        original_chain = all(
            left["payload"]["after"] == right["payload"]["before"]
            for left, right in zip(facts, facts[1:])
        )
        if remaining < 0:
            # A configured floor credits the final operation, preserving its request.
            facts[-1]["payload"]["applied_delta"] -= remaining
            remaining = 0
        for fact in reversed(facts):
            payload = fact["payload"]
            reduction = min(remaining, max(0, payload["applied_delta"]))
            payload["applied_delta"] -= reduction
            remaining -= reduction
            if not remaining:
                break
        if original_chain:
            balance = facts[0]["payload"]["before"]
            for fact in facts:
                payload = fact["payload"]
                payload["before"] = balance
                balance += payload["applied_delta"]
                payload["after"] = balance
        else:
            for fact in facts:
                payload = fact["payload"]
                payload["after"] = payload["before"] + payload["applied_delta"]


def source_refs(state: Mapping[str, Any], *, kind: str | None = None) -> Iterator[dict[str, Any]]:
    """Project existing authoritative ledgers into tagged source references.

    This is a read-only view. Consumers must store their own cutover/progress in
    the same transaction that creates an occurrence; this step creates none.
    """
    def emit(ref):
        return kind is None or ref["kind"] == kind

    for fact in state.get("event_facts", {}).values():
        if not valid_fact(fact):
            continue
        ref = {"id": fact["id"], "kind": fact["kind"], "move": fact["move"],
               "country": fact["country"], "related_id": fact["related_id"],
               "source": fact["source"], "payload": fact["payload"],
               "cause_id": fact["cause_id"]}
        if emit(ref):
            yield ref
    for use in state.get("control_decision_history", {}).get("uses", []):
        if not isinstance(use, Mapping) or not use.get("id"):
            continue
        ref = {"id": f"decision_use:{use['id']}", "kind": "decision_used",
               "move": use["source_move"], "country": use["country"],
               "related_id": use["definition_id"],
               "source": {"kind": "decision_used", "id": use["id"]},
               "cause_id": use["id"]}
        if emit(ref):
            yield ref
    for trade_id, completion in state.get("completed_trades", {}).items():
        if not isinstance(completion, Mapping) or completion.get("provenance") != "committed":
            continue
        ref = {"id": f"completed_trade:{trade_id}", "kind": "trade_completed",
               "move": completion["completed_move"], "country": completion["from_country"],
               "related_id": completion["to_country"],
               "trade_id": trade_id, "trade_sequence": completion.get("sequence"),
               "trade_type": completion["trade_type"],
               "source": {"kind": "completed_trade", "id": trade_id},
               "cause_id": trade_id}
        if emit(ref):
            yield ref
    for war_id, war in state.get("wars", {}).items():
        if not isinstance(war, Mapping):
            continue
        for transition, move_key, at_key in (("war_started", "started_move", "started_at"),
                                              ("war_ended", "ended_move", "ended_at")):
            if war.get(at_key) is None or type(war.get(move_key)) is not int:
                continue
            ref = {"id": f"{transition}:{war_id}", "kind": transition,
                   "move": war[move_key], "country": None, "related_id": war_id,
                   "source": {"kind": "war", "id": war_id}, "cause_id": war_id}
            if emit(ref):
                yield ref
    for threshold, receipt in state.get("wt_threshold_receipts", {}).items():
        if not isinstance(receipt, Mapping) or type(receipt.get("move")) is not int:
            continue
        ref = {"id": f"wt_threshold:{threshold}", "kind": "wt_threshold_fired",
               "move": receipt["move"], "country": None, "related_id": threshold,
               "source": {"kind": "wt_threshold", "id": threshold},
               "cause_id": f"wt:{threshold}"}
        if emit(ref):
            yield ref
    for move, countries in state.get("long_war_penalty_receipts", {}).items():
        if not isinstance(move, str) or not move.isdecimal() or not isinstance(countries, list):
            continue
        for country in countries:
            if not isinstance(country, str):
                continue
            ref = {"id": f"long_war_penalty:{move}:{country}",
                   "kind": "war_duration_reached", "move": int(move),
                   "country": country, "related_id": None,
                   "source": {"kind": "long_war_penalty_receipt", "id": f"{move}:{country}"},
                   "cause_id": f"move:{move}"}
            if emit(ref):
                yield ref
