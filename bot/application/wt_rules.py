"""Admin operations for World Tension threshold recovery and World War state."""
from __future__ import annotations

from typing import Any, Mapping

from ..database import Database
from ..domain.wt_rules import fire_threshold
from ..roles import role_ids_from_state


class WtRuleService:
    def __init__(self, database: Database, *, config: Any = None) -> None:
        self._database = database
        self._config = config

    def _authorized(self, state: Mapping[str, Any], actor_user_id: int) -> bool:
        return type(actor_user_id) is int and actor_user_id in role_ids_from_state(
            "admin", self._config, state)

    def set_world_war(self, *, actor_user_id: int, expected: int, value: int) -> str:
        if type(expected) is not int or type(value) is not int or expected not in (0, 1) or value not in (0, 1):
            raise ValueError("world_war must be 0 or 1")
        result = "stale"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = "unauthorized"
            elif state["world_war"] == expected:
                state["world_war"] = value
                result = "updated"

        self._database.commit(mutate)
        return result

    def fire(self, *, actor_user_id: int, threshold: str, expected_revision: int) -> str:
        result = "stale"

        def mutate(state: dict[str, Any]) -> None:
            nonlocal result
            if not self._authorized(state, actor_user_id):
                result = "unauthorized"
                return
            definition = state.get("wt_thresholds", {}).get(threshold)
            if (definition is None or type(expected_revision) is not int
                    or definition.get("revision") != expected_revision):
                return
            if threshold in state.get("wt_threshold_receipts", {}):
                result = "already_fired"
                return
            fire_threshold(state, threshold, source="manual")
            result = "fired"

        self._database.commit(mutate)
        return result
