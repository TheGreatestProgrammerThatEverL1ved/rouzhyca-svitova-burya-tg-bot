from __future__ import annotations

from typing import Any, Mapping

from ..database import Database
from ..domain.moves import MoveResult, current_move, resolve_move


class StaleMoveError(ValueError):
    """The requested move has already advanced."""


class MoveService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def progress(self, *, caps: Mapping[str, Any], expected_move: int) -> MoveResult:
        result: MoveResult | None = None

        def commit(state: dict[str, Any]) -> None:
            nonlocal result
            if current_move(state) != expected_move:
                raise StaleMoveError(f"Move {expected_move} has already advanced")
            result = resolve_move(state, caps=caps)
            state.clear()
            state.update(result.state)

        self._database.commit(commit)
        assert result is not None
        return result
