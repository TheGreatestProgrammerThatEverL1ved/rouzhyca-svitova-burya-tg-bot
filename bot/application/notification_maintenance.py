"""Explicit prospective notification cutovers for isolated tests/future maintenance integration.

No startup or Telegram caller. One bot/writer process is required; the aggregate
lock is not a process ownership guard and does not make deployment/send safe.
"""
from __future__ import annotations

from copy import deepcopy
from pathlib import Path
from time import time
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from ..domain.private_notifications import MODES, validate_extension
from ..roles import role_ids_from_state

if TYPE_CHECKING:
    from ..database import Database


def disabled_extension(mode: str) -> dict[str, Any]:
    if mode not in MODES:
        raise ValueError("invalid notification database mode")
    return {"schema_version": 1, "instance_id": f"db:{uuid4().hex}", "mode": mode,
            "next_group_sequence": 1, "cutovers": {}, "groups": {}}


class NotificationMaintenanceService:
    def __init__(self, database: Database, *, config: Any = None) -> None:
        self._database = database
        self._config = config

    def activate_wt(self, *, actor_user_id: int, target_path: Path, target_mode: str,
                    expected_instance_id: str | None,
                    expected_cutover: dict[str, Any] | None) -> dict[str, Any]:
        return self._activate(family="wt", actor_user_id=actor_user_id,
                              target_path=target_path, target_mode=target_mode,
                              expected_instance_id=expected_instance_id,
                              expected_cutover=expected_cutover)

    def activate_production(self, *, actor_user_id: int, target_path: Path, target_mode: str,
                            expected_instance_id: str | None,
                            expected_cutover: dict[str, Any] | None) -> dict[str, Any]:
        return self._activate(family="production", actor_user_id=actor_user_id,
                              target_path=target_path, target_mode=target_mode,
                              expected_instance_id=expected_instance_id,
                              expected_cutover=expected_cutover)

    def activate_trigger(self, *, actor_user_id: int, target_path: Path, target_mode: str,
                         expected_instance_id: str | None,
                         expected_cutover: dict[str, Any] | None) -> dict[str, Any]:
        return self._activate(family="trigger", actor_user_id=actor_user_id,
                              target_path=target_path, target_mode=target_mode,
                              expected_instance_id=expected_instance_id,
                              expected_cutover=expected_cutover)

    def activate_resolution(self, *, actor_user_id: int, target_path: Path, target_mode: str,
                            expected_instance_id: str | None,
                            expected_cutover: dict[str, Any] | None) -> dict[str, Any]:
        return self._activate(family="resolution", actor_user_id=actor_user_id,
                              target_path=target_path, target_mode=target_mode,
                              expected_instance_id=expected_instance_id,
                              expected_cutover=expected_cutover)

    def _activate(self, *, family: str, actor_user_id: int, target_path: Path, target_mode: str,
                  expected_instance_id: str | None,
                  expected_cutover: dict[str, Any] | None) -> dict[str, Any]:
        """CAS activation; identical already-established expectation is idempotent.

        First activation expects both values None. Replacement supplies a fresh
        disabled instance; use its ID. A repeated initial request is stale rather
        than silently attaching to a different epoch. Pending gameplay must first
        be explicitly flushed/aborted by its owner, never saved by activation.
        """
        db = self._database
        with db._lock:
            db._assert_process_ownership()
            if db._notification_guard is not None:
                db._notification_guard.__self__.require_quiescent(db)
            if type(actor_user_id) is not int or actor_user_id not in role_ids_from_state(
                    "sysadmin", self._config, db._data):
                raise PermissionError("SysAdmin authority required")
            if (target_mode not in MODES or target_mode != db.database_mode
                    or Path(target_path).resolve() != db.path.resolve()):
                raise ValueError("notification activation target mismatch")
            if db._batch_depth or db._pending_transaction_original is not None:
                raise ValueError("notification activation requires a durable database boundary")
            validate_extension(db._data, mode=target_mode)
            ext = db._data.get("private_notifications")
            instance = ext["instance_id"] if ext is not None else None
            cutover = ext["cutovers"].get(family) if ext is not None else None
            if instance != expected_instance_id or cutover != expected_cutover:
                raise ValueError("stale notification activation")
            if cutover is not None:
                return deepcopy(ext)
            candidate = deepcopy(db._data)
            if ext is None:
                candidate["private_notifications"] = disabled_extension(target_mode)
            ext = candidate["private_notifications"]
            ext["cutovers"][family] = {
                "schema_version": 1, "epoch_id": f"cut:{uuid4().hex}",
                "established_at": int(time()), "move": candidate["global_variables"]["move_number"],
                "after_event_fact_sequence": candidate["sequence"]["event_fact_id"],
                "actor_user_id": actor_user_id,
            }
            validate_extension(candidate, mode=target_mode)
            # This maintenance-only save cannot invoke gameplay or projection.
            db._store.save(candidate)
            db._data = candidate
            return deepcopy(ext)
