"""Authorized definition lifecycle for delayed Decision follow-ups."""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Mapping
from uuid import uuid4

from ..config import BotConfig
from ..database import Database
from ..domain.triggers import TriggerError, normalize_definition
from ..roles import role_ids_from_state


@dataclass(frozen=True)
class TriggerResult:
    status: str
    definition: dict[str, Any] | None = None


class TriggerService:
    def __init__(self, database: Database, *, config: BotConfig | None = None) -> None:
        self._database = database
        self._config = config

    def _authorized(self, state: Mapping[str, Any], actor_user_id: int) -> bool:
        return type(actor_user_id) is int and actor_user_id in role_ids_from_state(
            "admin", self._config, state
        )

    def list_definitions(self, *, actor_user_id: int) -> list[Any]:
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        records = state.get("trigger_definitions", {})
        return deepcopy(list(records.values()) if isinstance(records, Mapping) else [records])

    def list_occurrences(self, *, actor_user_id: int) -> list[Any]:
        state = self._database.snapshot()
        if not self._authorized(state, actor_user_id):
            raise PermissionError("Admin role required")
        records = state.get("trigger_occurrences", {})
        return deepcopy(list(records.values()) if isinstance(records, Mapping) else [records])

    def save(self, *, actor_user_id: int, candidate: Mapping[str, Any],
             expected_revision: int = 0) -> TriggerResult:
        result: TriggerResult | None = None

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = TriggerResult("unauthorized")
                return
            definitions = state.setdefault("trigger_definitions", {})
            if not isinstance(candidate, Mapping):
                raise TriggerError("trigger candidate must be an object")
            trigger_id = candidate.get("id") or uuid4().hex
            existing = definitions.get(trigger_id)
            if existing is None:
                if expected_revision != 0:
                    result = TriggerResult("stale_revision")
                    return
                if any(item.get("trigger", {}).get("id") == trigger_id
                       for item in state.get("trigger_occurrences", {}).values()):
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
            decisions = state.get("control_decisions", {}).get(source["country"], [])
            if sum(entry.get("id") == source["decision_id"] for entry in decisions) != 1:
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
            existing = definitions.get(trigger_id)
            if existing is None:
                result = TriggerResult("not_found")
            elif existing["revision"] != expected_revision:
                result = TriggerResult("stale_revision", deepcopy(existing))
            elif any(item.get("trigger", {}).get("id") == trigger_id
                     for item in state.get("trigger_occurrences", {}).values()):
                result = TriggerResult("referenced", deepcopy(existing))
            else:
                del definitions[trigger_id]
                result = TriggerResult("deleted", deepcopy(existing))

        self._database.commit(mutate)
        assert result is not None
        return result
