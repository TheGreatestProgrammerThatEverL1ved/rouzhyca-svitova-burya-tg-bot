"""Validated, source-neutral persisted resolution records."""
from __future__ import annotations

import json
import math
from copy import deepcopy
from typing import Any, Mapping

from .effects import normalize_effects
from .target_slots import normalize_target_slots
from .structured_conditions import normalize_conditions


class ResolutionError(ValueError):
    pass


def _name(value: Any, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ResolutionError(f"{field} must be a non-empty string")
    return value


def _positive(value: Any, field: str) -> int:
    if type(value) is not int or value < 1:
        raise ResolutionError(f"{field} must be a positive integer")
    return value


def _timestamp(value: Any, field: str) -> int | float:
    if (isinstance(value, bool) or not isinstance(value, (int, float))
            or abs(value) > 10**15 or not math.isfinite(value)):
        raise ResolutionError(f"invalid {field}")
    return value


def _text(value: Any, field: str) -> dict[str, str]:
    if isinstance(value, str):
        return {"en": value, "uk": value}
    if not isinstance(value, Mapping) or not value or any(
        not isinstance(key, str) or not key.strip() or not isinstance(text, str)
        for key, text in value.items()
    ):
        raise ResolutionError(f"{field} must be localized text")
    result = dict(value)
    fallback = result.get("en") or next(iter(result.values()))
    result.setdefault("en", fallback)
    result.setdefault("uk", fallback)
    return result


def _json_copy(value: Any, field: str) -> Any:
    try:
        return json.loads(json.dumps(value, ensure_ascii=False, allow_nan=False))
    except (TypeError, ValueError) as exc:
        raise ResolutionError(f"{field} must be JSON data") from exc


def _bindings(value: Any) -> dict[str, dict[str, str]]:
    if not isinstance(value, Mapping) or set(value) != {"countries", "resources"}:
        raise ResolutionError("target_bindings must contain countries and resources")
    result: dict[str, dict[str, str]] = {}
    for kind in ("countries", "resources"):
        entries = value[kind]
        if not isinstance(entries, Mapping):
            raise ResolutionError(f"target_bindings.{kind} must be an object")
        result[kind] = {
            _name(key, f"{kind} binding name"): _name(target, f"{kind} binding target")
            for key, target in entries.items()
        }
    return result


def normalize_resolution(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, Mapping):
        raise ResolutionError("resolution must be an object")
    required = {
        "id", "revision", "source", "available_move", "stages", "current_stage",
        "stage_revision", "responses", "target_bindings", "status", "outcome", "audit",
    }
    if not required <= set(raw) or set(raw) - required - {"delivery", "target_slots", "proposal_option_id"}:
        raise ResolutionError("invalid resolution fields")
    resolution_id = _name(raw["id"], "resolution id")
    revision = _positive(raw["revision"], "resolution revision")
    source = raw["source"]
    source_fields = {"kind", "id", "country", "use_id", "move", "definition", "title", "description"}
    if not isinstance(source, Mapping) or set(source) != source_fields:
        raise ResolutionError("invalid source fields")
    if not isinstance(source["definition"], Mapping):
        raise ResolutionError("source definition must be an object")
    normalized_source = {
        "kind": _name(source["kind"], "source kind"),
        "id": _name(source["id"], "source id"),
        "country": _name(source["country"], "source country"),
        "use_id": _name(source["use_id"], "source use id"),
        "move": _positive(source["move"], "source move"),
        "definition": _json_copy(source["definition"], "source definition"),
        "title": _text(source["title"], "source title"),
        "description": _text(source["description"], "source description"),
    }
    available_move = _positive(raw["available_move"], "available move")
    if available_move < normalized_source["move"]:
        raise ResolutionError("available move precedes source move")
    stages = raw["stages"]
    if not isinstance(stages, list) or not stages:
        raise ResolutionError("stages must be a non-empty list")
    normalized_stages: list[dict[str, Any]] = []
    stage_ids: set[str] = set()
    for index, stage in enumerate(stages):
        if not isinstance(stage, Mapping) or set(stage) != {"id", "kind", "scope", "options"}:
            raise ResolutionError("invalid stage fields")
        stage_id = _name(stage["id"], "stage id")
        if stage_id in stage_ids:
            raise ResolutionError("duplicate stage id")
        stage_ids.add(stage_id)
        kind = stage["kind"]
        if not isinstance(kind, str) or kind not in {"choice", "country_approval", "admin_approval"}:
            raise ResolutionError("invalid stage kind")
        scope = stage["scope"]
        if kind == "admin_approval":
            if not isinstance(scope, Mapping) or dict(scope) != {"kind": "sysadmin"}:
                raise ResolutionError("admin approval requires SysAdmin scope")
            normalized_scope = {"kind": "sysadmin"}
        else:
            if not isinstance(scope, Mapping) or set(scope) != {"kind", "country"} or scope["kind"] != "country":
                raise ResolutionError("country stage requires country scope")
            normalized_scope = {"kind": "country", "country": _name(scope["country"], "stage country")}
        options = stage["options"]
        if not isinstance(options, list) or not options:
            raise ResolutionError("stage options must be a non-empty list")
        normalized_options: list[dict[str, Any]] = []
        option_ids: set[str] = set()
        for option in options:
            required_option = {"id", "label", "result", "effects"}
            if (not isinstance(option, Mapping) or not required_option <= set(option)
                    or set(option) - required_option - {"conditions"}):
                raise ResolutionError("invalid option fields")
            option_id = _name(option["id"], "option id")
            if option_id in option_ids:
                raise ResolutionError("duplicate option id")
            option_ids.add(option_id)
            result = option["result"]
            if not isinstance(result, str) or result not in {"continue", "success", "failure"}:
                raise ResolutionError("invalid option result")
            if result == "continue" and index == len(stages) - 1:
                raise ResolutionError("final stage cannot continue")
            try:
                effects = normalize_effects(option["effects"])
                option_conditions = (normalize_conditions(option["conditions"])
                                     if "conditions" in option else None)
            except ValueError as exc:
                raise ResolutionError(str(exc)) from exc
            normalized_options.append({"id": option_id, "label": _text(option["label"], "option label"),
                                       "result": result, "effects": effects})
            if option_conditions is not None:
                normalized_options[-1]["conditions"] = option_conditions
        normalized_stages.append({"id": stage_id, "kind": kind, "scope": normalized_scope,
                                  "options": normalized_options})
    current_stage = raw["current_stage"]
    if type(current_stage) is not int or not 0 <= current_stage < len(stages):
        raise ResolutionError("invalid current stage")
    stage_revision = _positive(raw["stage_revision"], "stage revision")
    responses = raw["responses"]
    if not isinstance(responses, list):
        raise ResolutionError("responses must be a list")
    status = raw["status"]
    if not isinstance(status, str) or status not in {"pending", "resolved"}:
        raise ResolutionError("invalid resolution status")
    expected_responses = current_stage if status == "pending" else current_stage + 1
    if len(responses) != expected_responses:
        raise ResolutionError("responses do not match current stage")
    slots = normalize_target_slots(raw["target_slots"]) if "target_slots" in raw else []
    if slots and (normalized_stages[0]["kind"] != "choice"
                  or any(stage["kind"] == "choice" for stage in normalized_stages[1:])):
        raise ResolutionError("target slots require one initial choice stage")
    if ((revision < len(responses) + 1 if slots else revision != len(responses) + 1)
            or stage_revision != current_stage + 1):
        raise ResolutionError("resolution revisions do not match accepted responses")
    if "proposal_option_id" in raw and not slots:
        raise ResolutionError("proposal requires target slots")
    proposal_option_id = raw.get("proposal_option_id")
    if proposal_option_id is not None and (
            not isinstance(proposal_option_id, str) or status != "pending"
            or normalized_stages[current_stage]["kind"] != "choice"
            or proposal_option_id not in {option["id"] for option in normalized_stages[current_stage]["options"]}):
        raise ResolutionError("invalid proposal option")
    normalized_responses: list[dict[str, Any]] = []
    for index, response in enumerate(responses):
        fields = {"stage_id", "stage_revision", "option_id", "actor_id", "actor_role", "move", "at"}
        if not isinstance(response, Mapping) or set(response) - fields - {"target_bindings"} or not fields <= set(response):
            raise ResolutionError("invalid response fields")
        stage = normalized_stages[index]
        if response["stage_id"] != stage["id"] or response["option_id"] not in {option["id"] for option in stage["options"]}:
            raise ResolutionError("response references invalid stage or option")
        selected = next(option for option in stage["options"] if option["id"] == response["option_id"])
        if index < current_stage and selected["result"] != "continue":
            raise ResolutionError("completed stage did not continue")
        if not isinstance(response["actor_role"], str) or response["actor_role"] not in {"controller", "sysadmin"}:
            raise ResolutionError("invalid response actor role")
        at = _timestamp(response["at"], "response timestamp")
        normalized_responses.append({"stage_id": stage["id"],
                                     "stage_revision": _positive(response["stage_revision"], "response stage revision"),
                                     "option_id": response["option_id"],
                                     "actor_id": _positive(response["actor_id"], "response actor"),
                                     "actor_role": response["actor_role"],
                                     "move": _positive(response["move"], "response move"), "at": at})
        if "target_bindings" in response:
            if not slots or stage["kind"] != "choice":
                raise ResolutionError("unexpected accepted target bindings")
            normalized_responses[-1]["target_bindings"] = _bindings(response["target_bindings"])
        elif slots and stage["kind"] == "choice":
            raise ResolutionError("accepted choice lacks target snapshot")
        if normalized_responses[-1]["stage_revision"] != index + 1:
            raise ResolutionError("response stage revision is inconsistent")
        if normalized_responses[-1]["move"] < available_move:
            raise ResolutionError("response predates availability")
    outcome = raw["outcome"]
    if status == "pending" and outcome is not None:
        raise ResolutionError("pending resolution has terminal outcome")
    if status == "resolved":
        if not isinstance(outcome, Mapping) or set(outcome) != {"status", "effects"} or not isinstance(outcome["status"], str) or outcome["status"] not in {"success", "failure"} or not isinstance(outcome["effects"], list):
            raise ResolutionError("invalid terminal outcome")
        final_option = next(option for option in normalized_stages[current_stage]["options"]
                            if option["id"] == normalized_responses[-1]["option_id"])
        if final_option["result"] != outcome["status"]:
            raise ResolutionError("terminal outcome disagrees with response")
        normalized_outcome = {"status": outcome["status"], "effects": _json_copy(outcome["effects"], "outcome effects")}
    else:
        normalized_outcome = None
    audit = raw["audit"]
    if not isinstance(audit, Mapping) or set(audit) != {"created_at", "updated_at", "resolved_at", "resolved_move"}:
        raise ResolutionError("invalid audit fields")
    for key in ("created_at", "updated_at"):
        _timestamp(audit[key], key)
    if status == "resolved":
        _positive(audit["resolved_move"], "resolved move")
        _timestamp(audit["resolved_at"], "resolved timestamp")
    elif audit["resolved_move"] is not None or audit["resolved_at"] is not None:
        raise ResolutionError("pending resolution has resolved audit data")
    normalized = {
        "id": resolution_id, "revision": revision, "source": normalized_source,
        "available_move": available_move, "stages": normalized_stages,
        "current_stage": current_stage, "stage_revision": stage_revision,
        "responses": normalized_responses, "target_bindings": _bindings(raw["target_bindings"]),
        "status": status, "outcome": normalized_outcome, "audit": dict(audit),
    }
    if slots:
        normalized["target_slots"] = slots
        normalized["proposal_option_id"] = proposal_option_id
        accepted = next((response["target_bindings"] for response in normalized_responses
                         if "target_bindings" in response), None)
        if accepted is not None and accepted != normalized["target_bindings"]:
            raise ResolutionError("accepted targets differ from resolution bindings")
    if "delivery" in raw:
        if not isinstance(raw["delivery"], Mapping):
            raise ResolutionError("delivery must be an object")
        normalized["delivery"] = _json_copy(raw["delivery"], "delivery")
    return normalized


def normalize_resolutions(raw: Any) -> Any:
    """Normalize valid records without destroying malformed persisted evidence."""
    if not isinstance(raw, dict):
        return raw
    result: dict[str, Any] = {}
    for key, value in raw.items():
        try:
            normalized = normalize_resolution(value)
            if normalized["id"] != key:
                raise ResolutionError("resolution key differs from id")
        except (ResolutionError, TypeError, ValueError):
            result[key] = deepcopy(value)
        else:
            result[key] = normalized
    return result


def has_public_decision_outcome(record: Mapping[str, Any]) -> bool:
    """The existing public audience covers these exact accepted source kinds."""
    source = record["source"]
    return (source["kind"] == "control_decision" or
            (source["kind"] == "trigger"
             and source["definition"].get("source", {}).get("kind") == "decision_used"))


def localized(value: Mapping[str, str], language: str) -> str:
    return value.get(language) or value.get("en") or next(iter(value.values()))
