"""Authorized Trigger lifecycle and transactional source dispatch."""
from __future__ import annotations

from copy import deepcopy
from collections import deque
from dataclasses import dataclass
from time import time
from typing import Any, Callable, Mapping
from uuid import uuid4

from ..config import BotConfig
from ..database import Database
from ..domain.effects import apply_effects
from ..domain.event_facts import append_fact, source_refs, valid_fact
from ..domain.moves import MoveResult, current_move
from ..domain.state_changes import strict_conditions_pass
from ..domain.structured_conditions import EvaluationContext
from ..domain.trigger_counters import crossings, new_progress
from ..domain.triggers import (TriggerError, normalize_definition, normalize_occurrence,
                               schedule_source, source_candidates, valid_records, COUNTER_KINDS)
from ..roles import role_ids_from_state
from .resolutions import create_resolution_in_state


@dataclass(frozen=True)
class TriggerResult:
    status: str
    definition: dict[str, Any] | None = None


def dispatch_due_occurrences(state: dict[str, Any], entered_move: int,
                             result: MoveResult, *, only_ids: set[str] | None = None,
                             after_effect: Callable[[dict[str, Any], int], None] | None = None,
                             caps: Mapping[str, Any] | None = None) -> bool:
    """Resolve due snapshots within the caller's move transaction.

    Returns whether an effect bundle applied, so the caller can repeat cap handling.
    """
    records = state.get("trigger_occurrences", {})
    if not isinstance(records, Mapping):
        return False
    selected = (records.items() if only_ids is None else
                ((key, records[key]) for key in only_ids if key in records))
    candidates = {
        key: value for key, value in selected
        if isinstance(value, Mapping) and value.get("status") == "pending"
        and type(value.get("due_move")) is int and value["due_move"] <= entered_move
    }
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
            first_effect_fact = state.get("sequence", {}).get("event_fact_id", 0)
            try:
                effects = apply_effects(state, occurrence["action"], context,
                                        source_kind="trigger_occurrence", source_id=occurrence["id"],
                                        cause_id=occurrence["id"],
                                        caps=caps)
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                record["status"] = "failed"
                record["result"] = {"move": entered_move, "reason": "invalid_effects",
                                    "detail": str(exc)}
                result.failed_triggers.append(deepcopy(record))
                continue
            if after_effect is not None:
                after_effect(state, first_effect_fact)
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
                       "move": source["use_move"] if source["kind"] == "decision_used" else source["move"],
                       "definition": occurrence,
                       "title": action["title"], "description": action["description"]},
            "available_move": (entered_move if source["kind"] == "decision_used"
                               else source["available_move"]), "stages": action["stages"],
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


def dispatch_committed_sources(state: dict[str, Any], previous: Mapping[str, Any],
                               transition_refs: list[dict[str, Any]], *,
                               result: MoveResult | None = None,
                               mark_progress: bool = False,
                               after_effect: Callable[[dict[str, Any], int], None] | None = None) -> bool:
    """Consume newly committed facts and transitions within the current JSON transaction."""
    definitions = sorted(valid_records(state.get("trigger_definitions", {}), normalize_definition),
                         key=lambda item: item["id"])
    records = state.get("event_facts", {})
    if not isinstance(records, Mapping):
        raise TriggerError("event_facts collection is malformed")
    cursor = previous.get("sequence", {}).get("event_fact_id", 0)
    queue: deque[dict[str, Any]] = deque()
    seen_refs: set[str] = set()
    chains: dict[str, tuple[str, ...]] = {}
    seen_receipts = set(previous.get("wt_threshold_receipts", {}))
    produced = 0

    def collect() -> None:
        nonlocal cursor
        latest = state.get("sequence", {}).get("event_fact_id", cursor)
        if type(latest) is not int or latest < cursor:
            raise TriggerError("event fact sequence regressed")
        for number in range(cursor + 1, latest + 1):
            fact = records.get(f"event:{number}")
            if fact is None or not valid_fact(fact):
                raise TriggerError(f"missing or invalid source fact: event:{number}")
            queue.append({"id": fact["id"], "kind": fact["kind"], "move": fact["move"],
                          "country": fact["country"], "related_id": fact["related_id"],
                          "payload": fact["payload"], "source": fact["source"],
                          "cause_id": fact["cause_id"]})
        cursor = latest
        for threshold, receipt in sorted(state.get("wt_threshold_receipts", {}).items()):
            if threshold not in seen_receipts:
                queue.append({"id": f"wt_threshold:{threshold}", "kind": "wt_threshold_fired",
                              "move": receipt["move"], "related_id": threshold,
                              "cause_id": f"wt:{threshold}"})
                seen_receipts.add(threshold)

    collect()
    queue.extend(transition_refs)
    result = result if result is not None else MoveResult(state=state, move_number=current_move(state))
    applied = False
    while queue:
        ref = queue.popleft()
        if ref["id"] in seen_refs:
            continue
        seen_refs.add(ref["id"])
        if ref["kind"] == "spirit_changed" and ref["payload"]["active"]:
            state.setdefault("spirit_timer_anchors", {})[ref["related_id"]] = {
                "move": ref["move"], "event_id": ref["id"]}
        candidates = [
            (definition, identity, related_id)
            for definition in definitions
            if definition["enabled"] and definition["source"]["kind"] != "decision_used"
            for identity, related_id in (
                crossings(state, definition, ref) if definition["source"]["kind"] in COUNTER_KINDS
                else source_candidates(state, definition, ref))
        ]
        parent_chain = chains.get(ref["cause_id"], ())
        created_ids = []
        for definition, identity, related_id in candidates:
            occurrence = schedule_source(
                state, definition, identity=identity, related_id=related_id,
                move=ref["move"], available_move=max(ref["move"], current_move(state)))
            if occurrence is None:
                continue
            if definition["id"] in parent_chain:
                raise TriggerError(f"Trigger source cycle: {' -> '.join((*parent_chain, definition['id']))}")
            if len(parent_chain) >= 16 or produced >= 256:
                raise TriggerError(f"Trigger dependency limit at {ref['id']} ({definition['id']})")
            produced += 1
            result.created_trigger_ids.append(occurrence["id"])
            chains[occurrence["id"]] = (*parent_chain, definition["id"])
            created_ids.append(occurrence["id"])
        for occurrence_id in created_ids:
            applied = (dispatch_due_occurrences(state, current_move(state), result,
                                               only_ids={occurrence_id},
                                               after_effect=after_effect,
                                               caps=(state.get("resource_caps", {})
                                                     if after_effect is None else None)) or applied)
            collect()
    if mark_progress:
        state["_trigger_dispatch_progress"] = {
            "event_fact_id": cursor, "wt_threshold_receipts": sorted(seen_receipts)}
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
            needs_live_source = not (existing is not None and not payload["enabled"]
                                     and source == normalized_existing["source"])
            if needs_live_source and source["country"] not in state.get("countries", {}):
                raise TriggerError("source country is missing")
            if needs_live_source and source["kind"] == "decision_used":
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
            if needs_live_source and source["kind"] in {"spirit_changed", "spirit_tick"}:
                spirit = state.get("spirits", {}).get(source["spirit_id"])
                if not isinstance(spirit, Mapping) or spirit.get("country") != source["country"]:
                    raise TriggerError("source Spirit identity is missing or belongs to another country")
            if needs_live_source and source["kind"] == "resource_gain":
                country = state["countries"][source["country"]]
                if (source["resource"] not in country.get("resources", {})
                        and source["resource"] not in country.get("extra_resources", {})):
                    raise TriggerError("watched resource is missing")
            if needs_live_source and source.get("counterparty") not in (None, *state.get("countries", {})):
                raise TriggerError("trade counterparty is missing")
            if needs_live_source and "with" in source and source["with"] not in state.get("countries", {}) \
                    and source["with"] != "Non-player country":
                raise TriggerError("source war opponent is missing")
            if (needs_live_source and source["kind"] == "wt_threshold_fired"
                    and source["threshold"] not in state.get("wt_thresholds", {})):
                raise TriggerError("source WT threshold is missing")
            definitions[trigger_id] = payload
            progress = state.setdefault("trigger_counter_progress", {})
            if source["kind"] in COUNTER_KINDS:
                if existing is None or source != normalized_existing["source"] or trigger_id not in progress:
                    progress[trigger_id] = new_progress(state, revision)
                else:
                    progress[trigger_id]["revision"] = revision
            else:
                progress.pop(trigger_id, None)
            result = TriggerResult("created" if existing is None else "updated", deepcopy(payload))

        self._database.commit(mutate)
        assert result is not None
        return result

    def initialize_campaign(self, *, actor_user_id: int) -> str:
        """Explicit Admin receipt for opening move 1; normal loading never runs sources."""
        result = "stale"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = "unauthorized"
                return
            if current_move(state) != 1:
                return
            if any(fact.get("kind") == "move_opened" and fact.get("move") == 1
                   for fact in state.get("event_facts", {}).values()
                   if isinstance(fact, Mapping)):
                result = "already_initialized"
                return
            append_fact(state, "move_opened", source_kind="campaign_initialization",
                        source_id="move:1", cause_id=f"admin:{actor_user_id}:campaign_init",
                        move=1)
            result = "initialized"

        self._database.commit(mutate)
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
                    state.setdefault("trigger_counter_progress", {}).pop(trigger_id, None)
                    result = TriggerResult("deleted", deepcopy(existing))

        self._database.commit(mutate)
        assert result is not None
        return result
