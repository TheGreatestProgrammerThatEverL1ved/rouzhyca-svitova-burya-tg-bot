"""One active database for the whole bot; sandbox storage is always local-only."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from itertools import combinations
import time
from uuid import uuid4

from .config import BotConfig
from .database import Database
from .logging_utils import database_audit_mode
from .persistence import JsonStore
from .runtime_config import RuntimeConfig
from .roles import role_ids_from_state
from .showcase import SHOWCASE_SEED, load_showcase_seed
from .testing_seed import TESTING_SEED, load_testing_seed
from .notification_runtime import NotificationCoordinator


MODES = ("normal", "testing", "showcase")


class RuntimeDatabaseManager:
    def __init__(self, normal: Database, bootstrap_config: BotConfig,
                 runtime: RuntimeConfig) -> None:
        previous_guard = normal._notification_guard
        if previous_guard is not None:
            previous = previous_guard.__self__
            if previous.worker is not None and not previous.stopping:
                raise ValueError("Database already belongs to a notification runtime")
        self.normal = normal
        self.bootstrap_config = bootstrap_config.copy(deep=True)
        self.runtime = runtime
        self.testing: Database | None = None
        self.showcase: Database | None = None
        self.active = normal
        self.generation = 0
        self.changed_at = time.time()
        self.lock = asyncio.Lock()
        self.notifications = NotificationCoordinator(self, ownership=normal._process_ownership)
        normal._notification_guard = self.notifications.guard_mutation
        self.testing_path = normal.path.with_name("testing_database.json")
        self.baseline_path = normal.path.with_name("testing_baseline.json")
        self.showcase_path = normal.path.with_name("showcase_database.json")
        self.showcase_baseline_path = normal.path.with_name("showcase_baseline.json")
        self.testing_backups = normal.path.parent / "testing_backups"
        self.showcase_backups = normal.path.parent / "showcase_backups"
        normal.is_testing = False
        normal.database_mode = "normal"
        self._validate_paths()

    def _validate_paths(self, *extra: Path) -> None:
        self.normal._assert_process_ownership()
        # Recheck before I/O: links can be created after manager construction.
        files = (self.normal.path, self.testing_path, self.baseline_path,
                 self.showcase_path, self.showcase_baseline_path,
                 TESTING_SEED, SHOWCASE_SEED, *extra)
        directories = (self.testing_backups, self.showcase_backups)
        paths = (*files, *directories)
        if any(path.is_symlink() for path in paths):
            raise ValueError("Database storage must not use symlinks")
        for left, right in combinations(paths, 2):
            if left.resolve() == right.resolve() or (
                    left.exists() and right.exists() and left.samefile(right)):
                raise ValueError("Database storage must be separate for every mode")
        for directory in directories:
            if directory.exists() and not directory.is_dir():
                raise ValueError("Backup storage must be a directory")
            # A previously placed backup link must never refer to active storage.
            for backup in directory.glob("*.json"):
                if backup.is_symlink() or any(
                        path.exists() and backup.samefile(path) for path in files):
                    raise ValueError("Backup storage must be separate from database storage")

    @property
    def mode(self) -> str:
        if self.active is self.testing:
            return "testing"
        if self.active is self.showcase:
            return "showcase"
        return "normal"

    @property
    def is_testing(self) -> bool:
        return self.mode == "testing"

    @property
    def is_showcase(self) -> bool:
        return self.mode == "showcase"

    def pristine(self, mode: str = "testing") -> dict:
        """Build/load pristine definitions without opening events or live users."""
        self._validate_paths()
        if mode == "testing":
            payload = load_testing_seed()
            path = self.baseline_path
        elif mode == "showcase":
            payload = load_showcase_seed()
            path = self.showcase_baseline_path
        else:
            raise ValueError("Only sandbox modes have a reset baseline")
        JsonStore(path, remote_mirror=None, remote_key=f"local/{mode}-baseline").save(payload)
        return payload

    def _sandbox_database(self, mode: str, actor_user_id: int) -> Database:
        self._validate_paths()
        candidate = getattr(self, mode)
        if candidate is None:
            path = self.testing_path if mode == "testing" else self.showcase_path
            existed = path.exists()
            candidate = Database(path=path, remote_mirror=None,
                                 database_mode=mode,
                                 remote_key=f"data/{mode}_database.json",
                                 default_language=self.bootstrap_config.default_language,
                                 enable_i18n=self.bootstrap_config.enable_i18n)
            if not existed:
                payload = self.pristine(mode)
                payload["sysadmins"] = [actor_user_id]
                candidate.replace_data(payload)
            elif actor_user_id not in candidate.list_sysadmins():
                candidate.add_sysadmin(actor_user_id)
            candidate.is_testing = mode == "testing"
            candidate.database_mode = mode
            candidate._process_ownership = self.notifications.ownership
            candidate._notification_guard = self.notifications.guard_mutation
            setattr(self, mode, candidate)
        elif actor_user_id not in candidate.list_sysadmins():
            candidate.add_sysadmin(actor_user_id)
        return candidate

    def _authorize(self, actor_user_id: int) -> None:
        if type(actor_user_id) is not int or actor_user_id not in role_ids_from_state(
                "sysadmin", self.runtime.config, self.active.snapshot()):
            raise ValueError("SysAdmin authority required")

    def switch(self, application, *, actor_user_id: int,
               mode: str | None = None, testing: bool | None = None) -> None:
        # Retain the existing Testing API and callbacks for callers/integrations.
        self._authorize(actor_user_id)
        self.notifications.require_quiescent()
        self._validate_paths()
        if mode is None and testing is not None:
            mode = "testing" if testing else "normal"
        elif testing is not None:
            raise ValueError("Specify one mode selector")
        if mode not in MODES or mode == self.mode:
            raise ValueError("Database mode has already changed or is invalid")
        target = self.normal if mode == "normal" else self._sandbox_database(mode, actor_user_id)
        self._publish(application, target)

    def reset_testing(self, application, *, actor_user_id: int) -> Path:
        if not self.is_testing:
            raise ValueError("Reset is available only in Test Mode")
        return self.reset_sandbox(application, mode="testing", actor_user_id=actor_user_id)

    def reset_sandbox(self, application, *, mode: str, actor_user_id: int) -> Path:
        self._authorize(actor_user_id)
        self.notifications.require_quiescent()
        self._validate_paths()
        if mode not in {"testing", "showcase"} or self.mode != mode:
            raise ValueError("Reset is available only in the active sandbox mode")
        db = self.active
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        directory = self.testing_backups if mode == "testing" else self.showcase_backups
        backup = directory / f"{mode}-{stamp}-{uuid4().hex}.json"
        self._validate_paths(backup)
        JsonStore(backup, remote_mirror=None, remote_key=f"local/{mode}-backup").save(db.snapshot())
        payload = self.pristine(mode)
        payload["sysadmins"] = sorted(set(db.list_sysadmins()) | {actor_user_id})
        db.replace_data(payload)
        self._publish(application, db)
        return backup

    def replaced(self, application) -> None:
        """Invalidate workflows after an authorized active snapshot replacement."""
        self._publish(application, self.active)

    def _publish(self, application, target: Database) -> None:
        self.notifications.require_quiescent()
        # Called while the update lock is held: no handler/timer can retain an
        # old database across publication, including its awaited notifications.
        self.active = target
        self.runtime.database = target
        application.bot_data["db"] = target
        for key in ("resource_caps", "tradable_resources", "locale_overrides", "text_overrides", "resource_emojis"):
            application.bot_data.pop(key, None)
        self.generation += 1
        self.changed_at = time.time()
        for session in getattr(application, "user_data", {}).values():
            session.clear()
        # Invalidate old identities/timers even if a presentation refresh fails
        # after a committed replacement.
        self.runtime.refresh_i18n()

    def refresh_session(self, context) -> None:
        session = getattr(context, "user_data", None)
        if session is not None and session.get("_database_generation") != self.generation:
            session.clear()
            session["_database_generation"] = self.generation

    def message_is_current(self, message) -> bool:
        if message is None:
            return False
        date = getattr(message, "edit_date", None) or getattr(message, "date", None)
        return isinstance(date, datetime) and date.timestamp() > self.changed_at


def database_manager(context) -> RuntimeDatabaseManager | None:
    application = getattr(context, "application", None)
    candidate = application.bot_data.get("database_manager") if application is not None else None
    return candidate if isinstance(candidate, RuntimeDatabaseManager) else None


def serialized_database_update(handler):
    """Serialize Telegram updates and trade timers with an environment switch."""
    @wraps(handler)
    async def wrapped(*args, **kwargs):
        context = kwargs.get("context") or args[-1]
        manager = database_manager(context)
        if manager is None:
            return await handler(*args, **kwargs)
        update = kwargs.get("update") or (args[0] if len(args) > 1 else None)
        boundary = manager.notifications.control() if _needs_notification_drain(handler, update, context) else manager.lock
        async with boundary:
            manager.refresh_session(context)
            with database_audit_mode(manager.mode):
                return await handler(*args, **kwargs)
    return wrapped


def _needs_notification_drain(handler, update, context):
    # Preflight is conservative; actual authority, draft/token and generation
    # checks still run in the existing handler after the outside-lock drain.
    if handler.__name__ in {"start", "password", "handle_document_message"}:
        return True
    query = getattr(update, "callback_query", None)
    data = getattr(query, "data", "") or ""
    if data.startswith("sysadmin:"):
        return True
    if any(data.startswith("admin:" + route) for route in (
            "create_country", "remove_country", "add_player", "remove_player", "add_admin")):
        return True
    session = getattr(context, "user_data", None) or {}
    awaiting = session.get("awaiting_input", {})
    return handler.__name__ == "handle_text_message" and (
        awaiting.get("flow") in {"admin", "sysadmin"}
        or session.get("admin_state", {}).get("flow") == "create_country")
