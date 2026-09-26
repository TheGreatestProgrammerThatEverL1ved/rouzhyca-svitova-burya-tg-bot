from __future__ import annotations

from typing import Any, Mapping
from time import time
from uuid import uuid4

from ..database import Database
from ..domain.moves import MoveResult, current_move, resolve_move
from .resolutions import create_resolution_in_state


class StaleMoveError(ValueError):
    """The requested move has already advanced."""


class MoveService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def progress(self, *, caps: Mapping[str, Any], expected_move: int) -> MoveResult:
        """Use persisted caps from the committed state; ``caps`` is a static fallback."""
        result: MoveResult | None = None

        def commit(state: dict[str, Any]) -> None:
            nonlocal result
            if current_move(state) != expected_move:
                raise StaleMoveError(f"Move {expected_move} has already advanced")
            persisted_caps = state.get("resource_caps")
            effective_caps = (
                persisted_caps
                if isinstance(persisted_caps, Mapping) and persisted_caps
                else caps
            )
            result = resolve_move(state, caps=effective_caps)
            state.clear()
            state.update(result.state)
            for branch_use in result.branch_uses:
                entry = branch_use["definition"]
                use = branch_use["use"]
                country = branch_use["country"]
                now = time()
                created = create_resolution_in_state(state, {
                    "id": uuid4().hex, "revision": 1,
                    "source": {"kind": "control_decision", "id": use["definition_id"],
                               "country": country, "use_id": use["id"],
                               "move": expected_move, "definition": entry,
                               "title": entry["name"], "description": entry["description"]},
                    "available_move": expected_move + 1,
                    "stages": [{"id": "choice", "kind": "choice",
                                "scope": {"kind": "country", "country": country},
                                "options": [{**option, "result": "success"}
                                            for option in entry["player_branch"]["options"]]}],
                    "current_stage": 0, "stage_revision": 1, "responses": [],
                    "target_bindings": {"countries": {}, "resources": {}},
                    "status": "pending", "outcome": None,
                    "audit": {"created_at": now, "updated_at": now,
                              "resolved_at": None, "resolved_move": None},
                })
                if created.status != "created":
                    raise ValueError("duplicate resolution for consumed decision")
                result.created_resolution_ids.append(created.resolution["id"])
            result.state = state

        self._database.commit(commit)
        assert result is not None
        return result
