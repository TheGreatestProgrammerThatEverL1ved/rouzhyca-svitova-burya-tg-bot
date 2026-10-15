"""Admin global-value edits with a source for their WT consequences."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from ..database import Database


class AdminGlobalService:
    def __init__(self, database: Database, *, config: Any = None) -> None:
        self._database = database
        self._config = config

    def set_value(self, name: str, value: Any, *, actor_id: int | None = None) -> None:
        if name == "world_war":
            from .wt_rules import WtRuleService

            result = WtRuleService(self._database, config=self._config).set_world_war(
                actor_user_id=actor_id, expected=self._database.snapshot()["world_war"],
                value=value)
            if result == "unauthorized":
                raise PermissionError("World War requires an Admin")
            if result != "updated":
                raise ValueError("World War changed; reopen Global Variables")
            return
        operation_id = f"admin_global:{actor_id}:{uuid4().hex}"
        self._database.update_global({name: value}, cause_id=operation_id)
