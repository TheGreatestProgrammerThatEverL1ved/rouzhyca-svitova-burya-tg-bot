"""Durable, forward-only progress for Trigger counter sources."""
from __future__ import annotations

from typing import Any, Mapping

from .triggers import COUNTER_KINDS, TriggerError


def new_progress(state: Mapping[str, Any], revision: int) -> dict[str, Any]:
    return {
        "revision": revision,
        "cutover_event_fact_id": state.get("sequence", {}).get("event_fact_id", 0),
        "cutover_trade_sequence": state.get("sequence", {}).get("trade_completion_id", 0),
        "event_coverage": state.get("event_fact_coverage", {}).get("status"),
        "trade_coverage": state.get("completed_trade_coverage", {}).get("status"),
        "move": None, "remainder": 0, "total": 0,
        "last_event_fact_id": state.get("sequence", {}).get("event_fact_id", 0),
        "last_trade_sequence": state.get("sequence", {}).get("trade_completion_id", 0),
    }


def valid_progress(value: Any) -> bool:
    if not isinstance(value, dict) or set(value) != {
        "revision", "cutover_event_fact_id", "cutover_trade_sequence",
        "event_coverage", "trade_coverage", "move", "remainder", "total",
        "last_event_fact_id", "last_trade_sequence"
    }:
        return False
    if (type(value["revision"]) is not int or value["revision"] < 1
            or not isinstance(value["event_coverage"], str)
            or value["event_coverage"] not in {"complete_from_start", "incomplete_before_cutover"}
            or not isinstance(value["trade_coverage"], str)
            or value["trade_coverage"] not in {"complete_from_start", "incomplete_before_cutover"}
            or value["move"] is not None and (type(value["move"]) is not int or value["move"] < 1)
            or any(type(value[key]) is not int or value[key] < 0 for key in (
                "cutover_event_fact_id", "cutover_trade_sequence", "remainder", "total",
                "last_event_fact_id", "last_trade_sequence"))):
        return False
    return (value["last_event_fact_id"] >= value["cutover_event_fact_id"]
            and value["last_trade_sequence"] >= value["cutover_trade_sequence"])


def crossings(state: dict[str, Any], definition: Mapping[str, Any],
              ref: Mapping[str, Any]) -> list[tuple[str, str | None]]:
    source = definition["source"]
    kind = source["kind"]
    if kind not in COUNTER_KINDS:
        return []
    if kind == "resource_gain" and ref["kind"] == "move_opened":
        progress = state.get("trigger_counter_progress", {}).get(definition["id"])
        if not valid_progress(progress):
            raise TriggerError(f"counter progress missing or invalid: {definition['id']}")
        if progress["move"] is not None and ref["move"] > progress["move"]:
            progress["move"], progress["remainder"] = ref["move"], 0
        return []
    if ref["kind"] != {"resource_gain": "resource_changed",
                       "construction_count": "construction_completed",
                       "completed_trade_count": "trade_completed"}[kind]:
        return []
    progress = state.get("trigger_counter_progress", {}).get(definition["id"])
    if not valid_progress(progress):
        raise TriggerError(f"counter progress missing or invalid: {definition['id']}")
    if kind == "completed_trade_count":
        sequence = ref.get("trade_sequence")
        if type(sequence) is not int or sequence < 1:
            raise TriggerError("completed trade source lacks a sequence")
        if sequence <= progress["last_trade_sequence"]:
            return []
        progress["last_trade_sequence"] = sequence
    else:
        fact_id = ref["id"]
        if not isinstance(fact_id, str) or not fact_id.startswith("event:"):
            raise TriggerError("counter source lacks an event fact ID")
        sequence = int(fact_id.split(":", 1)[1])
        if sequence <= progress["last_event_fact_id"]:
            return []
        progress["last_event_fact_id"] = sequence
    if kind == "completed_trade_count":
        ledger = state.get("completed_trades", {}).get(ref["trade_id"])
        if not isinstance(ledger, Mapping) or ledger.get("provenance") != "committed":
            return []
        if source["country"] not in (ledger["from_country"], ledger["to_country"]):
            return []
        other = (ledger["to_country"] if ledger["from_country"] == source["country"]
                 else ledger["from_country"])
        if ledger["trade_type"] not in source["types"] or (
                "counterparty" in source and source["counterparty"] != other):
            return []
        amount, related_id = 1, other
    else:
        if ref.get("country") != source["country"]:
            return []
        payload = ref.get("payload", {})
        if kind == "construction_count":
            if (ref.get("source", {}).get("kind") != "building_purchase"
                    or payload.get("resource") not in source["types"]):
                return []
            amount, related_id = payload["quantity"], payload["resource"]
        else:
            if (payload.get("resource") != source["resource"]
                    or payload.get("pool") != source["pool"]
                    or ref.get("source", {}).get("kind") not in source["source_kinds"]):
                return []
            delta = ("requested_delta" if source["accumulation"] == "positive_requested_per_move"
                     else "applied_delta")
            amount, related_id = max(0, payload[delta]), source["resource"]
            if progress["move"] != ref["move"]:
                progress["move"], progress["remainder"] = ref["move"], 0
    if amount <= 0:
        return []
    accumulated = progress["remainder"] + amount
    count, progress["remainder"] = divmod(accumulated, source["threshold"])
    first = progress["total"]
    if count > 256 and source["repeat"] == "each_threshold":
        raise TriggerError(f"Trigger dependency limit at {ref['id']} ({definition['id']})")
    progress["total"] += count
    if source["repeat"] == "once" and first >= 1:
        return []
    if source["repeat"] == "once":
        count = min(count, 1)
    return [(f"{ref['id']}:crossing:{first + number}", related_id)
            for number in range(1, count + 1)]
