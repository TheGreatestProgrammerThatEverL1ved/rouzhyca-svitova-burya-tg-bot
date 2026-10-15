"""Persisted Trigger definitions and immutable source occurrences."""
from __future__ import annotations

from copy import deepcopy
from hashlib import sha256
import json
from typing import Any, Callable, Iterator, Mapping

from .effects import normalize_effects
from .resources import MILITARY_RESOURCES
from .resolutions import normalize_resolution
from .structured_conditions import normalize_conditions

COUNTER_KINDS = {"resource_gain", "construction_count", "completed_trade_count"}
TRANSITION_KINDS = {"spirit_changed", "world_war_changed", "war_started", "war_ended"}
RESOURCE_SOURCES = {"production", "decision_used", "resolution", "scheduled_effect",
                    "deal_purchase", "completed_trade", "building_purchase", "wt_threshold",
                    "long_war_penalty", "trigger_occurrence", "admin_resource",
                    "admin_extra_resource"}


class TriggerError(ValueError):
    pass


def _name(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise TriggerError(f"{field} must be a non-empty string")
    return value.strip()


def _positive(value: Any, field: str) -> int:
    if type(value) is not int or value < 1:
        raise TriggerError(f"{field} must be a positive integer")
    return value


def _integer(value: Any, field: str) -> int:
    if type(value) is not int:
        raise TriggerError(f"{field} must be an integer")
    return value


def _nonnegative(value: Any, field: str) -> int:
    if type(value) is not int or value < 0:
        raise TriggerError(f"{field} must be a non-negative integer")
    return value


def normalize_source(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise TriggerError("invalid trigger source")
    kind = raw.get("kind")
    if not isinstance(kind, str):
        raise TriggerError("invalid trigger source kind")
    fields = {
        "decision_used": {"kind", "country", "decision_id"},
        "opening_move": {"kind", "country", "move"},
        "spirit_changed": {"kind", "country", "spirit_id", "active"},
        "spirit_tick": {"kind", "country", "spirit_id", "anchor", "first_move", "interval_moves"},
        "world_war_changed": {"kind", "country", "to"},
        "war_started": {"kind", "country"},
        "war_ended": {"kind", "country"},
        "world_war_war_active": {"kind", "country"},
        "war_duration": {"kind", "country", "minimum_moves", "repeat"},
        "wt_threshold_fired": {"kind", "country", "threshold"},
        "resource_gain": {"kind", "country", "resource", "pool", "source_kinds",
                          "threshold", "accumulation", "repeat"},
        "construction_count": {"kind", "country", "types", "threshold", "repeat"},
        "completed_trade_count": {"kind", "country", "types", "threshold", "repeat"},
    }
    expected = fields.get(kind)
    if expected is None:
        raise TriggerError("unsupported trigger source kind")
    allowed = (expected, expected | {"counterparty"}) if kind == "completed_trade_count" else (expected, expected | {"with"}) if kind in {
        "war_started", "war_ended", "world_war_war_active", "war_duration"
    } else (expected,)
    if kind in TRANSITION_KINDS:
        allowed += tuple(fields | {"repeat"} for fields in allowed)
    if set(raw) not in allowed:
        raise TriggerError("invalid trigger source fields")
    source = {"kind": kind, "country": _name(raw["country"], "source country")}
    if kind in TRANSITION_KINDS and "repeat" in raw:
        if raw["repeat"] != "once":
            raise TriggerError("invalid transition repeat policy")
        source["repeat"] = "once"
    if kind == "decision_used":
        source["decision_id"] = _name(raw["decision_id"], "source decision id")
    elif kind == "opening_move":
        source["move"] = _positive(raw["move"], "opening move")
    elif kind in {"spirit_changed", "spirit_tick"}:
        source["spirit_id"] = _name(raw["spirit_id"], "source Spirit id")
        if kind == "spirit_changed":
            if type(raw["active"]) is not bool:
                raise TriggerError("Spirit transition active must be boolean")
            source["active"] = raw["active"]
        else:
            if not isinstance(raw["anchor"], str) or raw["anchor"] not in {"campaign", "activation"}:
                raise TriggerError("invalid Spirit timer anchor")
            source.update(anchor=raw["anchor"],
                          first_move=(_positive(raw["first_move"], "first move")
                                      if raw["anchor"] == "campaign" else
                                      _nonnegative(raw["first_move"], "first tick offset")),
                          interval_moves=_positive(raw["interval_moves"], "tick interval"))
    elif kind == "world_war_changed":
        if type(raw["to"]) is not int or raw["to"] not in (0, 1):
            raise TriggerError("World War transition must be 0 or 1")
        source["to"] = raw["to"]
    elif kind in {"war_started", "war_ended", "world_war_war_active", "war_duration"}:
        if "with" in raw:
            source["with"] = _name(raw["with"], "war opponent")
        if kind == "war_duration":
            source["minimum_moves"] = _positive(raw["minimum_moves"], "war duration")
            if not isinstance(raw["repeat"], str) or raw["repeat"] not in {"once_per_war", "each_move"}:
                raise TriggerError("invalid war duration repeat policy")
            source["repeat"] = raw["repeat"]
    elif kind == "wt_threshold_fired":
        source["threshold"] = _name(raw["threshold"], "WT threshold")
    elif kind in COUNTER_KINDS:
        source["threshold"] = _positive(raw["threshold"], "counter threshold")
        if not isinstance(raw["repeat"], str) or raw["repeat"] not in {"each_threshold", "once"}:
            raise TriggerError("invalid counter repeat policy")
        source["repeat"] = raw["repeat"]
        if kind == "resource_gain":
            source["resource"] = _name(raw["resource"], "watched resource")
            if not isinstance(raw["pool"], str) or raw["pool"] not in {"regular", "aggregate", "cap_exempt"}:
                raise TriggerError("invalid watched pool")
            source["pool"] = raw["pool"]
            if source["pool"] != "regular" and source["resource"] not in MILITARY_RESOURCES:
                raise TriggerError("watched pool is unavailable for this resource")
            if raw["accumulation"] not in {"positive_applied_per_move",
                                           "positive_requested_per_move"}:
                raise TriggerError("invalid resource gain accumulation policy")
            source["accumulation"] = raw["accumulation"]
            source["source_kinds"] = _choices(raw["source_kinds"], RESOURCE_SOURCES, "resource sources")
        else:
            allowed_types = ({"factories", "military_factories", "shipyards"}
                             if kind == "construction_count" else {"standard", "silent", "peace"})
            source["types"] = _choices(raw["types"], allowed_types, "counter types")
            if kind == "completed_trade_count" and "counterparty" in raw:
                source["counterparty"] = _name(raw["counterparty"], "trade counterparty")
    return source


def _choices(raw: Any, allowed: set[str], field: str) -> list[str]:
    if (not isinstance(raw, list) or not raw or any(
            not isinstance(item, str) or item not in allowed for item in raw)
            or len(raw) != len(set(raw))):
        raise TriggerError(f"invalid {field}")
    return sorted(raw)


def normalize_action(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise TriggerError("action must be an object")
    kind = raw.get("kind")
    if kind == "effects" and set(raw) == {"kind", "effects"}:
        effects = normalize_effects(raw["effects"])
        if not effects:
            raise TriggerError("effect action must have effects")
        return {"kind": kind, "effects": effects}
    if kind == "resolution" and set(raw) in (
        {"kind", "title", "description", "stages"},
        {"kind", "title", "description", "stages", "target_slots"},
    ):
        candidate = {
            "id": "template", "revision": 1,
            "source": {"kind": "trigger", "id": "template", "country": "template",
                       "use_id": "template", "move": 1, "definition": {},
                       "title": raw["title"], "description": raw["description"]},
            "available_move": 1, "stages": raw["stages"], "current_stage": 0,
            "stage_revision": 1, "responses": [],
            "target_bindings": {"countries": {}, "resources": {}},
            "status": "pending", "outcome": None,
            "audit": {"created_at": 0, "updated_at": 0,
                      "resolved_at": None, "resolved_move": None},
        }
        if "target_slots" in raw:
            candidate.update(target_slots=raw["target_slots"], proposal_option_id=None)
        normalized = normalize_resolution(candidate)
        result = {"kind": kind, "title": normalized["source"]["title"],
                  "description": normalized["source"]["description"],
                  "stages": normalized["stages"]}
        if "target_slots" in normalized:
            result["target_slots"] = normalized["target_slots"]
        return result
    raise TriggerError("invalid trigger action")


def normalize_definition(raw: Any) -> dict[str, Any]:
    required = {"id", "revision", "name", "enabled", "source", "action"}
    if not isinstance(raw, Mapping) or not required <= set(raw) or set(raw) - required - {"conditions", "delay_moves"}:
        raise TriggerError("invalid trigger definition fields")
    source = normalize_source(raw["source"])
    if (source["kind"] == "decision_used") != ("delay_moves" in raw):
        raise TriggerError("delay_moves belongs only to Decision-use sources")
    if type(raw["enabled"]) is not bool:
        raise TriggerError("enabled must be boolean")
    try:
        conditions = normalize_conditions(raw.get("conditions"))
        action = normalize_action(raw["action"])
    except ValueError as exc:
        raise TriggerError(str(exc)) from exc
    result = {"id": _name(raw["id"], "trigger id"),
            "revision": _positive(raw["revision"], "trigger revision"),
            "name": _name(raw["name"], "trigger name"),
            "enabled": raw["enabled"],
            "source": source,
            "conditions": conditions, "action": action}
    if source["kind"] == "decision_used":
        result["delay_moves"] = _positive(raw["delay_moves"], "trigger delay")
    return result


def normalize_occurrence(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != {
        "id", "trigger", "source", "due_move", "conditions", "action", "context",
        "status", "result", "resolution_id"
    }:
        raise TriggerError("invalid trigger occurrence fields")
    trigger, source, context = raw["trigger"], raw["source"], raw["context"]
    if not isinstance(trigger, Mapping) or set(trigger) != {"id", "revision", "name"}:
        raise TriggerError("invalid occurrence trigger")
    if isinstance(source, Mapping) and source.get("kind") != "decision_used":
        return _normalize_source_occurrence(raw, trigger, source, context)
    if not isinstance(source, Mapping) or set(source) != {
        "kind", "country", "decision_id", "decision_revision", "decision_number",
        "decision_name", "use_id", "use_move"
    } or source["kind"] != "decision_used":
        raise TriggerError("invalid occurrence source")
    if not isinstance(context, Mapping) or set(context) != {
        "acting_country", "source_move", "source_occurrence_id", "target_bindings", "resource_bindings"
    }:
        raise TriggerError("invalid occurrence context")
    occurrence_id = _name(raw["id"], "occurrence id")
    if (context["acting_country"] != source["country"] or
            context["source_move"] != source["use_move"] or
            context["source_occurrence_id"] != occurrence_id or
            context["target_bindings"] != {} or context["resource_bindings"] != {}):
        raise TriggerError("occurrence context differs from source")
    if raw["status"] not in {"pending", "applied", "skipped", "failed", "dispatched"}:
        raise TriggerError("invalid occurrence status")
    if raw["status"] == "pending" and (raw["result"] is not None or raw["resolution_id"] is not None):
        raise TriggerError("pending occurrence has terminal result")
    if raw["status"] != "pending" and not isinstance(raw["result"], Mapping):
        raise TriggerError("terminal occurrence needs result")
    if raw["resolution_id"] is not None:
        _name(raw["resolution_id"], "linked resolution id")
    conditions = normalize_conditions(raw["conditions"])
    action = normalize_action(raw["action"])
    move = _positive(source["use_move"], "source use move")
    due = _positive(raw["due_move"], "due move")
    if due <= move:
        raise TriggerError("due move must follow source move")
    return {
        "id": occurrence_id,
        "trigger": {"id": _name(trigger["id"], "trigger id"),
                    "revision": _positive(trigger["revision"], "trigger revision"),
                    "name": _name(trigger["name"], "trigger name")},
        "source": {"kind": "decision_used", "country": _name(source["country"], "source country"),
                   "decision_id": _name(source["decision_id"], "source decision id"),
                   "decision_revision": _positive(source["decision_revision"], "decision revision"),
                   "decision_number": _integer(source["decision_number"], "decision number"),
                   "decision_name": str(source["decision_name"]),
                   "use_id": _name(source["use_id"], "source use id"), "use_move": move},
        "due_move": due, "conditions": conditions, "action": action,
        "context": deepcopy(dict(context)), "status": raw["status"],
        "result": deepcopy(raw["result"]), "resolution_id": raw["resolution_id"],
    }


def _normalize_source_occurrence(raw: Mapping[str, Any], trigger: Mapping[str, Any],
                                 source: Mapping[str, Any], context: Any) -> dict[str, Any]:
    if set(source) != {"kind", "country", "id", "move", "related_id", "available_move"}:
        raise TriggerError("invalid occurrence source")
    if source["kind"] not in {
        "opening_move", "spirit_changed", "spirit_tick", "world_war_changed",
        "war_started", "war_ended", "world_war_war_active", "war_duration",
        "wt_threshold_fired", "resource_gain", "construction_count",
        "completed_trade_count",
    }:
        raise TriggerError("unsupported occurrence source kind")
    occurrence_id = _name(raw["id"], "occurrence id")
    move = _positive(source["move"], "source move")
    available = _positive(source["available_move"], "available move")
    if available < move or raw["due_move"] != available:
        raise TriggerError("invalid source availability")
    if source["related_id"] is not None:
        _name(source["related_id"], "source related id")
    if not isinstance(context, Mapping) or set(context) != {
        "acting_country", "source_move", "source_occurrence_id", "target_bindings", "resource_bindings"
    } or context != {
        "acting_country": source["country"], "source_move": move,
        "source_occurrence_id": occurrence_id, "target_bindings": {}, "resource_bindings": {}
    }:
        raise TriggerError("occurrence context differs from source")
    if raw["status"] not in {"pending", "applied", "skipped", "failed", "dispatched"}:
        raise TriggerError("invalid occurrence status")
    if raw["status"] == "pending" and (raw["result"] is not None or raw["resolution_id"] is not None):
        raise TriggerError("pending occurrence has terminal result")
    if raw["status"] != "pending" and not isinstance(raw["result"], Mapping):
        raise TriggerError("terminal occurrence needs result")
    if raw["resolution_id"] is not None:
        _name(raw["resolution_id"], "linked resolution id")
    return {"id": occurrence_id,
            "trigger": {"id": _name(trigger["id"], "trigger id"),
                        "revision": _positive(trigger["revision"], "trigger revision"),
                        "name": _name(trigger["name"], "trigger name")},
            "source": {"kind": source["kind"],
                       "country": _name(source["country"], "source country"),
                       "id": _name(source["id"], "source id"), "move": move,
                       "related_id": source["related_id"], "available_move": available},
            "due_move": available, "conditions": normalize_conditions(raw["conditions"]),
            "action": normalize_action(raw["action"]), "context": deepcopy(dict(context)),
            "status": raw["status"], "result": deepcopy(raw["result"]),
            "resolution_id": raw["resolution_id"]}


_INVALID_RECORD = (ValueError, TypeError, KeyError, AttributeError)


def valid_records(raw: Any, normalize_item: Callable[[Any], dict[str, Any]]) -> Iterator[dict[str, Any]]:
    """Only records whose payload and collection key agree may drive behavior."""
    if not isinstance(raw, Mapping):
        return
    for key, value in raw.items():
        try:
            normalized = normalize_item(value)
        except _INVALID_RECORD:
            continue
        if normalized["id"] == key:
            yield normalized


def normalize_collection(raw: Any, normalize_item: Callable[[Any], dict[str, Any]]) -> Any:
    if not isinstance(raw, dict):
        return raw
    result = {}
    for key, value in raw.items():
        try:
            normalized = normalize_item(value)
            result[key] = normalized if normalized["id"] == key else value
        except _INVALID_RECORD:
            result[key] = value
    return result


def occurrence_key(definition_id: str, source_kind: str, source_identity: str) -> str:
    """One stable key for Decision uses, transitions and recurring source ticks."""
    digest = sha256(json.dumps([definition_id, source_kind, source_identity],
                               ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
    return f"source:{digest}"


def _matching_definitions(definitions: Any, country: str, decision_id: str) -> Iterator[dict[str, Any]]:
    for definition in valid_records(definitions, normalize_definition):
        source = definition["source"]
        if (definition["enabled"] and source["kind"] == "decision_used"
                and source["country"] == country and source["decision_id"] == decision_id):
            yield definition


def decision_use_scheduling_issue(state: Mapping[str, Any], country: str, decision_id: str) -> str | None:
    """Check whether a matching follow-up has a durable collection to enter."""
    if isinstance(state.get("trigger_occurrences", {}), dict):
        return None
    if any(_matching_definitions(state.get("trigger_definitions", {}), country, decision_id)):
        return "trigger_occurrences collection is malformed"
    return None


def schedule_decision_use(state: dict[str, Any], use: Mapping[str, Any]) -> list[dict[str, Any]]:
    """Accept snapshots only when the dated use is first appended in this transaction."""
    definitions = state.get("trigger_definitions", {})
    occurrences = state.setdefault("trigger_occurrences", {})
    matching = list(_matching_definitions(definitions, use["country"], use["definition_id"]))
    if not isinstance(occurrences, dict):
        if matching:
            raise TriggerError("trigger_occurrences collection is malformed")
        return []
    existing_pairs = {
        (record["trigger"]["id"], record["source"]["use_id"])
        for record in valid_records(occurrences, normalize_occurrence)
        if record["source"]["kind"] == "decision_used"
    }
    created = []
    for definition in matching:
        pair = definition["id"], use["id"]
        if pair in existing_pairs:
            continue
        occurrence_id = occurrence_key(definition["id"], "decision_used", use["id"])
        if occurrence_id in occurrences:
            raise TriggerError("Decision-use occurrence identity collision")
        record = normalize_occurrence({
            "id": occurrence_id,
            "trigger": {"id": definition["id"], "revision": definition["revision"],
                        "name": definition["name"]},
            "source": {"kind": "decision_used", "country": use["country"],
                       "decision_id": use["definition_id"],
                       "decision_revision": use["revision"],
                       "decision_number": use["number"], "decision_name": use["name"],
                       "use_id": use["id"], "use_move": use["source_move"]},
            "due_move": use["source_move"] + definition["delay_moves"],
            "conditions": definition["conditions"], "action": definition["action"],
            "context": {"acting_country": use["country"],
                        "source_move": use["source_move"],
                        "source_occurrence_id": occurrence_id,
                        "target_bindings": {}, "resource_bindings": {}},
            "status": "pending", "result": None, "resolution_id": None,
        })
        existing_pairs.add(pair)
        created.append(deepcopy(record))
    occurrences.update({record["id"]: record for record in created})
    return created


def _active_wars(state: Mapping[str, Any], source: Mapping[str, Any]) -> Iterator[tuple[str, Mapping[str, Any]]]:
    for war_id, war in sorted(state.get("wars", {}).items()):
        if (isinstance(war, Mapping) and war.get("ended_at") is None
                and source["country"] in war.get("countries", [])
                and ("with" not in source or source["with"] in war.get("countries", []))):
            yield war_id, war


def source_candidates(state: Mapping[str, Any], definition: Mapping[str, Any],
                      ref: Mapping[str, Any]) -> Iterator[tuple[str, str | None]]:
    """Yield durable source identities, with a war ID when one is the context."""
    source = definition["source"]
    kind = source["kind"]
    if kind == "decision_used":
        return
    move = ref["move"]
    # A consumed once source survives definition edits and distinct transition facts.
    transition_identity = "once" if source.get("repeat") == "once" else ref["id"]
    if kind == "opening_move" and ref["kind"] == "move_opened" and move == source["move"]:
        yield f"move:{move}", None
    elif kind == "spirit_changed" and ref["kind"] == "spirit_changed":
        if (ref.get("related_id") == source["spirit_id"]
                and ref.get("country") == source["country"]
                and ref.get("payload", {}).get("active") is source["active"]):
            yield transition_identity, source["spirit_id"]
    elif kind == "spirit_tick" and ref["kind"] in {"move_opened", "spirit_changed"}:
        spirit = state.get("spirits", {}).get(source["spirit_id"])
        if (not isinstance(spirit, Mapping) or not spirit.get("active")
                or spirit.get("country") != source["country"]):
            return
        if ref["kind"] == "spirit_changed" and (
            ref.get("related_id") != source["spirit_id"] or
            ref.get("payload", {}).get("active") is not True
        ):
            return
        anchor = (source["first_move"] if source["anchor"] == "campaign" else
                  state.get("spirit_timer_anchors", {}).get(source["spirit_id"], {}).get("move"))
        if type(anchor) is not int:
            return
        first = anchor if source["anchor"] == "campaign" else anchor + source["first_move"]
        if move >= first and (move - first) % source["interval_moves"] == 0:
            yield f"spirit:{source['spirit_id']}:move:{move}", source["spirit_id"]
    elif kind == "world_war_changed" and ref["kind"] == "world_war_changed":
        if ref.get("payload", {}).get("after") == source["to"]:
            yield transition_identity, None
    elif kind in {"war_started", "war_ended"} and ref["kind"] == kind:
        war = state.get("wars", {}).get(ref.get("related_id"))
        if (isinstance(war, Mapping) and source["country"] in war.get("countries", [])
                and ("with" not in source or source["with"] in war.get("countries", []))):
            yield transition_identity, ref["related_id"]
    elif kind == "world_war_war_active" and ref["kind"] in {
        "world_war_changed", "war_started"
    } and state.get("world_war") == 1:
        for war_id, _ in _active_wars(state, source):
            if ref["kind"] == "war_started" and ref.get("related_id") != war_id:
                continue
            yield f"world_war_war_active:{source['country']}", war_id
            break
    elif kind == "war_duration" and ref["kind"] in {
        "move_opened", "world_war_changed", "war_started"
    }:
        for war_id, war in _active_wars(state, source):
            if ref["kind"] == "war_started" and ref.get("related_id") != war_id:
                continue
            start = war.get("started_move")
            if type(start) is int and start <= move and move - start + 1 >= source["minimum_moves"]:
                identity = (f"war_duration:{war_id}:move:{move}" if source["repeat"] == "each_move"
                            else f"war_duration:{war_id}")
                yield identity, war_id
    elif kind == "wt_threshold_fired" and ref["kind"] == "wt_threshold_fired":
        if ref.get("related_id") == source["threshold"]:
            yield ref["id"], source["threshold"]


def schedule_source(state: dict[str, Any], definition: Mapping[str, Any], *,
                    identity: str, related_id: str | None, move: int,
                    available_move: int) -> dict[str, Any] | None:
    """Create one immutable occurrence per definition and source identity."""
    occurrences = state.setdefault("trigger_occurrences", {})
    if not isinstance(occurrences, dict):
        raise TriggerError("trigger_occurrences collection is malformed")
    occurrence_id = occurrence_key(definition["id"], definition["source"]["kind"], identity)
    if occurrence_id in occurrences:
        existing = normalize_occurrence(occurrences[occurrence_id])
        if (existing["id"] != occurrence_id or
                existing["trigger"]["id"] != definition["id"] or
                existing["source"]["kind"] != definition["source"]["kind"] or
                existing["source"].get("id") != identity):
            raise TriggerError("source occurrence identity collision")
        return None
    source = definition["source"]
    record = normalize_occurrence({
        "id": occurrence_id,
        "trigger": {"id": definition["id"], "revision": definition["revision"],
                    "name": definition["name"]},
        "source": {"kind": source["kind"], "country": source["country"],
                   "id": identity, "move": move, "related_id": related_id,
                   "available_move": available_move},
        "due_move": available_move, "conditions": definition["conditions"],
        "action": definition["action"],
        "context": {"acting_country": source["country"], "source_move": move,
                    "source_occurrence_id": occurrence_id, "target_bindings": {},
                    "resource_bindings": {}},
        "status": "pending", "result": None, "resolution_id": None,
    })
    occurrences[occurrence_id] = record
    return record
