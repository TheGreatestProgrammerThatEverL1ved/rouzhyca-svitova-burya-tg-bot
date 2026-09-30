"""Authorized definition lifecycle for delayed Decision follow-ups."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from time import time
from typing import Any, Mapping
from uuid import uuid4

from ..config import BotConfig
from ..database import Database
from ..domain.effects import apply_effects
from ..domain.event_facts import source_refs
from ..domain.moves import MoveResult
from ..domain.state_changes import strict_conditions_pass
from ..domain.structured_conditions import EvaluationContext
from ..domain.triggers import TriggerError, normalize_definition, normalize_occurrence, valid_records
from ..roles import role_ids_from_state
from .resolutions import create_resolution_in_state


@dataclass(frozen=True)
class TriggerResult:
    status: str
    definition: dict[str, Any] | None = None


def dispatch_due_occurrences(state: dict[str, Any], entered_move: int,
                             result: MoveResult) -> bool:
    """Resolve due snapshots within the caller's move transaction.

    Returns whether an effect bundle applied, so the caller can repeat cap handling.
    """
    records = state.get("trigger_occurrences", {})
    candidates = {
        key: value for key, value in records.items()
        if isinstance(value, Mapping) and value.get("status") == "pending"
        and type(value.get("due_move")) is int and value["due_move"] <= entered_move
    } if isinstance(records, Mapping) else {}
    due = sorted(
        valid_records(candidates, normalize_occurrence),
        key=lambda record: (record["due_move"], record["id"]),
    )
    applied = False
    for occurrence in due:
        context_data = occurrence["context"]
        context = EvaluationContext(
            context_data["acting_country"], entered_move,
            source_move=context_data["source_move"],
            source_occurrence_id=context_data["source_occurrence_id"],
            target_bindings=context_data["target_bindings"],
            resource_bindings=context_data["resource_bindings"],
        )
        record = records[occurrence["id"]]
        try:
            eligible = strict_conditions_pass(occurrence, state, context)
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            record["status"] = "failed"
            record["result"] = {"move": entered_move, "reason": "invalid_conditions",
                                "detail": str(exc)}
            result.failed_triggers.append(deepcopy(record))
            continue
        if not eligible:
            record["status"] = "skipped"
            record["result"] = {"move": entered_move, "reason": "conditions_false"}
            result.skipped_triggers.append(deepcopy(record))
            continue
        if occurrence["action"]["kind"] == "effects":
            try:
                effects = apply_effects(state, occurrence["action"], context,
                                        source_kind="trigger_occurrence", source_id=occurrence["id"],
                                        cause_id=occurrence["id"])
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                record["status"] = "failed"
                record["result"] = {"move": entered_move, "reason": "invalid_effects",
                                    "detail": str(exc)}
                result.failed_triggers.append(deepcopy(record))
                continue
            record["status"] = "applied"
            record["result"] = {"move": entered_move, "effects": effects}
            result.applied_triggers.append(deepcopy(record))
            applied = True
            continue
        action = occurrence["action"]
        source = occurrence["source"]
        now = time()
        candidate = {
            "id": uuid4().hex, "revision": 1,
            "source": {"kind": "trigger", "id": occurrence["trigger"]["id"],
                       "country": source["country"], "use_id": occurrence["id"],
                       "move": source["use_move"], "definition": occurrence,
                       "title": action["title"], "description": action["description"]},
            "available_move": entered_move, "stages": action["stages"],
            "current_stage": 0, "stage_revision": 1, "responses": [],
            "target_bindings": {"countries": context_data["target_bindings"],
                                "resources": context_data["resource_bindings"]},
            **({"target_slots": action["target_slots"], "proposal_option_id": None}
               if "target_slots" in action else {}),
            "status": "pending", "outcome": None,
            "audit": {"created_at": now, "updated_at": now,
                      "resolved_at": None, "resolved_move": None},
        }
        try:
            created = create_resolution_in_state(state, candidate)
            if created.status not in {"created", "already_exists"}:
                raise TriggerError(f"resolution {created.status}")
            resolution_id = created.resolution["id"]
        except (ValueError, TypeError, KeyError, AttributeError) as exc:
            record["status"] = "failed"
            record["result"] = {"move": entered_move, "reason": "invalid_resolution",
                                "detail": str(exc)}
            result.failed_triggers.append(deepcopy(record))
            continue
        record["status"] = "dispatched"
        record["resolution_id"] = resolution_id
        record["result"] = {"move": entered_move, "resolution_id": resolution_id}
        result.dispatched_triggers.append(deepcopy(record))
        if created.status == "created":
            result.created_resolution_ids.append(resolution_id)
    return applied


class TriggerService:
    def __init__(self, database: Database, *, config: BotConfig | None = None) -> None:
        self._database = database
        self._config = config

    def _authorized(self, state: Mapping[str, Any], actor_user_id: int) -> bool:
        return type(actor_user_id) is int and actor_user_id in role_ids_from_state(
            "admin", self._config, state
        )

    def list_definitions(self, *, actor_user_id: int) -> list[Any]:
        records = self.definition_evidence(actor_user_id=actor_user_id)
        return list(records.values()) if isinstance(records, Mapping) else [records]

    def definition_evidence(self, *, actor_user_id: int) -> Any:
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        return state.get("trigger_definitions", {})

    def list_occurrences(self, *, actor_user_id: int) -> list[Any]:
        records = self.occurrence_evidence(actor_user_id=actor_user_id)
        return list(records.values()) if isinstance(records, Mapping) else [records]

    def occurrence_evidence(self, *, actor_user_id: int) -> Any:
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        return state.get("trigger_occurrences", {})

    def recent_source_refs(self, *, actor_user_id: int, limit: int = 20) -> list[dict[str, Any]]:
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        if not isinstance(state.get("event_facts", {}), Mapping):
            raise ValueError("event_facts collection is malformed")
        return sorted(source_refs(state), key=lambda item: (
            item["move"],
            int(item["id"].split(":", 1)[1]) if item["id"].startswith("event:") else -1,
            item["id"],
        ))[-limit:]

    def save(self, *, actor_user_id: int, candidate: Mapping[str, Any],
             expected_revision: int = 0) -> TriggerResult:
        result: TriggerResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = TriggerResult("unauthorized")
                return
            definitions = state.setdefault("trigger_definitions", {})
            if not isinstance(definitions, dict):
                raise TriggerError("trigger_definitions collection is malformed")
            if not isinstance(candidate, Mapping):
                raise TriggerError("trigger candidate must be an object")
            trigger_id = candidate.get("id") or uuid4().hex
            if not isinstance(trigger_id, str) or not trigger_id.strip():
                raise TriggerError("trigger id must be a non-empty string")
            existing = definitions.get(trigger_id)
            if existing is not None:
                try:
                    normalized_existing = normalize_definition(existing)
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    raise TriggerError("trigger definition is malformed") from exc
                if normalized_existing["id"] != trigger_id:
                    raise TriggerError("trigger definition identity is malformed")
            if existing is None:
                if expected_revision != 0:
                    result = TriggerResult("stale_revision")
                    return
                if any(item["trigger"]["id"] == trigger_id
                       for item in valid_records(state.get("trigger_occurrences", {}), normalize_occurrence)):
                    result = TriggerResult("id_reserved")
                    return
                revision = 1
            else:
                if existing["revision"] != expected_revision:
                    result = TriggerResult("stale_revision", deepcopy(existing))
                    return
                revision = existing["revision"] + 1
            payload = normalize_definition({**candidate, "id": trigger_id,
                                            "revision": revision})
            source = payload["source"]
            collection = state.get("control_decisions", {})
            decisions = collection.get(source["country"], []) if isinstance(collection, Mapping) else []
            matches = ([entry for entry in decisions if isinstance(entry, Mapping)
                        and entry.get("id") == source["decision_id"]]
                       if isinstance(decisions, list) else [])
            if len(matches) != 1 or not (
                type(matches[0].get("revision")) is int and matches[0]["revision"] > 0
                and type(matches[0].get("number")) is int
                and isinstance(matches[0].get("name"), str)
            ):
                raise TriggerError("source Decision identity is missing or ambiguous")
            definitions[trigger_id] = payload
            result = TriggerResult("created" if existing is None else "updated", deepcopy(payload))

        self._database.commit(mutate)
        assert result is not None
        return result

    def delete(self, *, actor_user_id: int, trigger_id: str,
               expected_revision: int) -> TriggerResult:
        result: TriggerResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = TriggerResult("unauthorized")
                return
            definitions = state.setdefault("trigger_definitions", {})
            if not isinstance(definitions, dict):
                raise TriggerError("trigger_definitions collection is malformed")
            existing = definitions.get(trigger_id)
            if existing is None:
                result = TriggerResult("not_found")
            else:
                try:
                    normalized_existing = normalize_definition(existing)
                except (ValueError, TypeError, KeyError, AttributeError) as exc:
                    raise TriggerError("trigger definition is malformed") from exc
                if normalized_existing["id"] != trigger_id:
                    raise TriggerError("trigger definition identity is malformed")
                if existing["revision"] != expected_revision:
                    result = TriggerResult("stale_revision", deepcopy(existing))
                elif not isinstance(state.get("trigger_occurrences", {}), Mapping):
                    result = TriggerResult("occurrences_unavailable", deepcopy(existing))
                elif any(item["trigger"]["id"] == trigger_id
                         for item in valid_records(state.get("trigger_occurrences", {}), normalize_occurrence)):
                    result = TriggerResult("referenced", deepcopy(existing))
                else:
                    del definitions[trigger_id]
                    result = TriggerResult("deleted", deepcopy(existing))

        self._database.commit(mutate)
        assert result is not None
        return result
