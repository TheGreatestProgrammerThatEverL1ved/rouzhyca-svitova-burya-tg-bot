"""One active database for the whole bot; Testing storage is always local-only."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
import tempfile
import time
from uuid import uuid4

from .config import BotConfig
from .database import Database, initialise_from_config
from .i18n import I18nManager
from .logging_utils import database_audit_mode
from .persistence import JsonStore
from .runtime_config import RuntimeConfig


class RuntimeDatabaseManager:
    def __init__(self, normal: Database, bootstrap_config: BotConfig,
                 runtime: RuntimeConfig) -> None:
        self.normal = normal
        self.bootstrap_config = bootstrap_config.copy(deep=True)
        self.runtime = runtime
        self.testing: Database | None = None
        self.active = normal
        self.generation = 0
        self.changed_at = time.time()
        self.lock = asyncio.Lock()
        self.testing_path = normal.path.with_name("testing_database.json")
        self.baseline_path = normal.path.with_name("testing_baseline.json")
        normal.is_testing = False
        for path in (self.testing_path, self.baseline_path):
            if path.resolve() == normal.path.resolve() or (
                    path.exists() and normal.path.exists() and path.samefile(normal.path)):
                raise ValueError("Testing storage must be separate from Normal storage")

    @property
    def is_testing(self) -> bool:
        return self.active is self.testing

    def pristine(self) -> dict:
        """Build the accepted campaign without startup facts, users or live storage."""
        config = self.bootstrap_config.copy(deep=True)
        with tempfile.TemporaryDirectory(prefix="testing-baseline-", dir=self.normal.path.parent) as directory:
            db = Database(path=Path(directory) / "baseline.json", remote_mirror=None,
                          default_language=config.default_language, enable_i18n=config.enable_i18n)
            RuntimeConfig(config, db, I18nManager(config)).initialise()
            initialise_from_config(config, db)
            payload = db.snapshot()
        JsonStore(self.baseline_path, remote_key="data/testing_baseline.json").save(payload)
        return payload

    def _testing_database(self) -> Database:
        if self.testing is None:
            existed = self.testing_path.exists()
            candidate = Database(path=self.testing_path, remote_mirror=None,
                                 remote_key="data/testing_database.json",
                                 default_language=self.bootstrap_config.default_language,
                                 enable_i18n=self.bootstrap_config.enable_i18n)
            if not existed:
                candidate.replace_data(self.pristine())
            candidate.is_testing = True
            self.testing = candidate
        return self.testing

    def switch(self, application, *, testing: bool, actor_user_id: int) -> None:
        if testing == self.is_testing:
            raise ValueError("Database mode has already changed")
        target = self._testing_database() if testing else self.normal
        if testing and actor_user_id not in target.list_sysadmins():
            target.add_sysadmin(actor_user_id)
        self._publish(application, target)

    def reset_testing(self, application, *, actor_user_id: int) -> Path:
        if not self.is_testing:
            raise ValueError("Reset is available only in Test Mode")
        db = self._testing_database()
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup = self.testing_path.parent / "testing_backups" / f"testing-{stamp}-{uuid4().hex[:8]}.json"
        JsonStore(backup, remote_key="testing-backup").save(db.snapshot())
        payload = self.pristine()
        payload["sysadmins"] = sorted(set(db.list_sysadmins()) | {actor_user_id})
        db.replace_data(payload)
        self._publish(application, db)
        return backup

    def _publish(self, application, target: Database) -> None:
        # Called while the update lock is held: no handler/timer can retain an
        # old database across publication, including its awaited notifications.
        self.active = target
        self.runtime.database = target
        self.runtime.refresh_i18n()
        application.bot_data["db"] = target
        for key in ("resource_caps", "tradable_resources", "locale_overrides", "text_overrides", "resource_emojis"):
            application.bot_data.pop(key, None)
        self.generation += 1
        self.changed_at = time.time()
        for session in getattr(application, "user_data", {}).values():
            session.clear()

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
        async with manager.lock:
            manager.refresh_session(context)
            with database_audit_mode("testing" if manager.is_testing else "normal"):
                return await handler(*args, **kwargs)
    return wrapped
