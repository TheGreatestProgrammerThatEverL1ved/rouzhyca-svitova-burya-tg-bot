from __future__ import annotations

from copy import deepcopy
from typing import Any, Mapping
from time import time
from uuid import uuid4

from ..database import Database
from ..config import BotConfig
from ..roles import role_ids_from_state
from ..domain.moves import MoveResult, current_move, resolve_move
from ..domain.decision_history import legacy_definition_id
from ..domain.state_changes import apply_changes
from ..domain.effect_policy import EffectExecutionPolicy
from ..domain.campaign_modifiers import resolve_all_effective_modifiers
from ..domain.economy import enforce_caps
from ..domain.event_facts import reconcile_caps
from ..domain.resources import BASE_RESOURCES, resource_value
from .resolutions import create_resolution_in_state
from .triggers import dispatch_committed_sources, dispatch_due_occurrences


class StaleMoveError(ValueError):
    """The requested move has already advanced."""


def _branch_request(entry: Mapping[str, Any], country: str, move: int,
                    use_id: str, now: float) -> dict[str, Any]:
    number = int(entry["number"])
    approvals = entry.get("approval_stages", [])
    stages = []
    if "player_branch" in entry:
        stages.append({"id": "choice", "kind": "choice",
                       "scope": {"kind": "country", "country": country},
                       "options": [{**option, "result": "continue" if approvals else "success"}
                                   for option in entry["player_branch"]["options"]]})
    elif "target_slots" in entry:
        stages.append({"id": "choice", "kind": "choice",
                       "scope": {"kind": "country", "country": country},
                       "options": [{"id": "confirm", "label": {"en": "Confirm targets", "uk": "Підтвердити цілі"},
                                    "result": "continue" if approvals else "success",
                                    "effects": entry.get("resolution_effects", [])}]})
    for index, approval in enumerate(approvals):
        scope = ({"kind": "country", "country": approval["country"]}
                 if approval["kind"] == "country_approval" else {"kind": "sysadmin"})
        stages.append({"id": approval["id"], "kind": approval["kind"], "scope": scope,
                       "options": [
                           {"id": "accept", "label": {"en": "Accept", "uk": "Прийняти"},
                            "result": "success" if index == len(approvals) - 1 else "continue",
                            "effects": approval["accept_effects"]},
                           {"id": "decline", "label": {"en": "Decline", "uk": "Відхилити"},
                            "result": "failure", "effects": approval["decline_effects"]},
                       ]})
    return {
        "id": uuid4().hex, "revision": 1,
        "source": {"kind": "control_decision",
                   "id": entry.get("id") or legacy_definition_id(country, number),
                   "country": country, "use_id": use_id,
                   "move": move, "definition": entry,
                   "title": entry["name"], "description": entry["description"]},
        "available_move": move + 1,
        "stages": stages,
        "current_stage": 0, "stage_revision": 1, "responses": [],
        "target_bindings": {"countries": {}, "resources": {}},
        **({"target_slots": entry["target_slots"], "proposal_option_id": None}
           if "target_slots" in entry else {}),
        "status": "pending", "outcome": None,
        "audit": {"created_at": now, "updated_at": now,
                  "resolved_at": None, "resolved_move": None},
    }


def _branch_creation_issue(state: dict[str, Any], country: str,
                           entry: Mapping[str, Any], move: int) -> str | None:
    trial = deepcopy(state)
    try:
        apply_changes(trial, country, entry,
                      policy=EffectExecutionPolicy.IMMEDIATE_DECISION_MONEY_DEBT)
        preview = create_resolution_in_state(
            trial, _branch_request(entry, country, move, uuid4().hex, time()))
    except (KeyError, TypeError, ValueError) as exc:
        return str(exc)
    return None if preview.status == "created" else f"request {preview.status}"


class MoveService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def progress(self, *, caps: Mapping[str, Any], expected_move: int,
                 actor_user_id: int | None = None, config: BotConfig | None = None) -> MoveResult:
        """Use persisted caps from the committed state; ``caps`` is a static fallback."""
        result: MoveResult | None = None

        def commit(state: dict[str, Any]) -> None:
            nonlocal result
            if actor_user_id is not None and actor_user_id not in role_ids_from_state("admin", config, state):
                raise PermissionError("Admin authority is required")
            if current_move(state) != expected_move:
                raise StaleMoveError(f"Move {expected_move} has already advanced")
            source_before = {"sequence": {"event_fact_id": state["sequence"].get("event_fact_id", 0)},
                             "wt_threshold_receipts": dict(state.get("wt_threshold_receipts", {}))}
            persisted_caps = state.get("resource_caps")
            effective_caps = (
                persisted_caps
                if isinstance(persisted_caps, Mapping) and persisted_caps
                else caps
            )
            result = resolve_move(state, caps=effective_caps,
                                  validate_branch=_branch_creation_issue)
            state.clear()
            state.update(result.state)
            for branch_use in result.branch_uses:
                use = branch_use["use"]
                created = create_resolution_in_state(state, _branch_request(
                    branch_use["definition"], branch_use["country"], expected_move,
                    use["id"], time()))
                if created.status != "created":
                    raise ValueError("duplicate resolution for consumed decision")
                result.created_resolution_ids.append(created.resolution["id"])
            first_trigger_event = state["sequence"].get("event_fact_id", 0)
            def cap_trigger_effect(next_state: dict[str, Any], since_sequence: int) -> None:
                if not effective_caps and not any(
                    record.get("resource_caps") for record in next_state.get("countries", {}).values()
                ):
                    return
                if not any(
                    (fact := next_state["event_facts"].get(f"event:{number}"))
                    and fact["kind"] == "resource_changed"
                    and (fact["payload"]["applied_delta"] > 0
                         or next_state.get("countries", {}).get(fact["country"], {}).get("resource_caps"))
                    for number in range(since_sequence + 1,
                                        next_state["sequence"].get("event_fact_id", since_sequence) + 1)
                ):
                    return
                cap_modifiers = resolve_all_effective_modifiers(next_state)
                haircuts: dict[tuple[str, str], int] = {}
                for name, info in next_state.get("countries", {}).items():
                    before_cap = {resource: resource_value(info, resource)
                                  for resource in set(BASE_RESOURCES) | info.get("extra_resources", {}).keys()}
                    enforce_caps(info, effective_caps, cap_modifiers.get(name, {}))
                    for resource, before in before_cap.items():
                        adjustment = before - resource_value(info, resource)
                        haircuts[name, resource] = (adjustment if info.get("resource_caps")
                                                    else max(0, adjustment))
                reconcile_caps(next_state, since_sequence=since_sequence, haircuts=haircuts)

            source_applied = dispatch_committed_sources(
                state, source_before, state.pop("_trigger_source_refs", []),
                result=result, mark_progress=True, after_effect=cap_trigger_effect)
            legacy_applied = dispatch_due_occurrences(state, expected_move + 1, result)
            if source_applied or legacy_applied:
                cap_modifiers = resolve_all_effective_modifiers(state)
                cap_haircuts: dict[tuple[str, str], int] = {}
                for name, info in state.get("countries", {}).items():
                    before_cap = {resource: resource_value(info, resource)
                                  for resource in set(BASE_RESOURCES) | info.get("extra_resources", {}).keys()}
                    enforce_caps(info, effective_caps, cap_modifiers.get(name, {}))
                    for resource, before in before_cap.items():
                        adjustment = before - resource_value(info, resource)
                        cap_haircuts[name, resource] = (adjustment if info.get("resource_caps")
                                                        else max(0, adjustment))
                reconcile_caps(state, since_sequence=first_trigger_event, haircuts=cap_haircuts)
            result.state = state

        self._database.commit(commit)
        assert result is not None
        return result
