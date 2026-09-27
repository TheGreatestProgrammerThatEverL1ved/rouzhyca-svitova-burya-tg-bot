"""Persisted delayed follow-ups to one committed Control Decision use."""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Callable, Iterator, Mapping
from uuid import uuid4

from .effects import normalize_effects
from .resolutions import normalize_resolution
from .structured_conditions import normalize_conditions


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
    required = {"id", "revision", "name", "enabled", "source", "delay_moves", "action"}
    if not isinstance(raw, Mapping) or not required <= set(raw) or set(raw) - required - {"conditions"}:
        raise TriggerError("invalid trigger definition fields")
    source = raw["source"]
    if not isinstance(source, Mapping) or set(source) != {"kind", "country", "decision_id"}:
        raise TriggerError("invalid trigger source")
    if source["kind"] != "decision_used":
        raise TriggerError("unsupported trigger source kind")
    if type(raw["enabled"]) is not bool:
        raise TriggerError("enabled must be boolean")
    try:
        conditions = normalize_conditions(raw.get("conditions"))
        action = normalize_action(raw["action"])
    except ValueError as exc:
        raise TriggerError(str(exc)) from exc
    return {"id": _name(raw["id"], "trigger id"),
            "revision": _positive(raw["revision"], "trigger revision"),
            "name": _name(raw["name"], "trigger name"),
            "enabled": raw["enabled"],
            "source": {"kind": "decision_used",
                       "country": _name(source["country"], "source country"),
                       "decision_id": _name(source["decision_id"], "source decision id")},
            "delay_moves": _positive(raw["delay_moves"], "trigger delay"),
            "conditions": conditions, "action": action}


def normalize_occurrence(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping) or set(raw) != {
        "id", "trigger", "source", "due_move", "conditions", "action", "context",
        "status", "result", "resolution_id"
    }:
        raise TriggerError("invalid trigger occurrence fields")
    trigger, source, context = raw["trigger"], raw["source"], raw["context"]
    if not isinstance(trigger, Mapping) or set(trigger) != {"id", "revision", "name"}:
        raise TriggerError("invalid occurrence trigger")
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


def _matching_definitions(definitions: Any, country: str, decision_id: str) -> Iterator[dict[str, Any]]:
    for definition in valid_records(definitions, normalize_definition):
        source = definition["source"]
        if definition["enabled"] and source["country"] == country and source["decision_id"] == decision_id:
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
        (record["trigger"]["id"], record["trigger"]["revision"], record["source"]["use_id"])
        for record in valid_records(occurrences, normalize_occurrence)
    }
    created = []
    for definition in matching:
        pair = definition["id"], definition["revision"], use["id"]
        if pair in existing_pairs:
            continue
        occurrence_id = uuid4().hex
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
