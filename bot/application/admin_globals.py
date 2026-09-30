"""Admin global-value edits with a source for their WT consequences."""
from __future__ import annotations

from typing import Any
from uuid import uuid4

from ..database import Database


class AdminGlobalService:
    def __init__(self, database: Database) -> None:
        self._database = database

    def set_value(self, name: str, value: Any, *, actor_id: int | None = None) -> None:
        operation_id = f"admin_global:{actor_id}:{uuid4().hex}"
        self._database.update_global({name: value}, cause_id=operation_id)
