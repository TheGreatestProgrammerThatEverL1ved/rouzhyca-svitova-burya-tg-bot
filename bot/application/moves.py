from __future__ import annotations

from typing import Any, Mapping

from ..database import Database
from ..domain.moves import MoveResult, resolve_move


class MoveService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def progress(self, *, caps: Mapping[str, Any]) -> MoveResult:
        result = resolve_move(self._database.snapshot(), caps=caps)

        def commit(state: dict[str, Any]) -> None:
            state.clear()
            state.update(result.state)

        self._database.commit(commit)
        return result
