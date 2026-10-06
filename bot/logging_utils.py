"""Utilities for structured audit logging of gameplay events."""
from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
import json
import logging
import time
from datetime import datetime, timezone
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Any, Dict, Mapping, Optional

from .persistence import (
    DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
    RemoteMirror,
    RemoteUploadWorker,
)
from .storage.r2 import R2Storage


GAME_LOGGER_NAME = "bot.gameplay"
DEFAULT_AUDIT_LOG_PATH = Path("data") / "audit.log"
R2_AUDIT_LOG_KEY = "logs/audit.log"
_DIAGNOSTIC_AUDIT = ContextVar("isolated_diagnostic_audit", default=False)
_DATABASE_AUDIT_MODE = ContextVar("database_audit_mode", default="normal")


@contextmanager
def database_audit_mode(mode: str):
    token = _DATABASE_AUDIT_MODE.set(mode)
    try:
        yield
    finally:
        _DATABASE_AUDIT_MODE.reset(token)


@contextmanager
def isolated_diagnostic_audit():
    """Keep synthetic game events out of live audit files and their R2 mirror.

    Context-local suppression preserves audit delivery for concurrent live work.
    """
    token = _DIAGNOSTIC_AUDIT.set(True)
    try:
        yield
    finally:
        _DIAGNOSTIC_AUDIT.reset(token)


class StructuredAuditFormatter(logging.Formatter):
    """Render log records as single-line JSON payloads."""

    def format(self, record: logging.LogRecord) -> str:  # pragma: no cover - thin wrapper
        payload: Dict[str, Any]
        event = getattr(record, "event", None)
        if isinstance(event, Mapping):
            payload = dict(event)
        else:
            payload = {"message": record.getMessage()}
        payload.setdefault("action", record.getMessage())
        payload.setdefault("timestamp", _isoformat(record.created))
        payload.setdefault("level", record.levelname)
        payload.setdefault("logger", record.name)
        if record.exc_info:
            payload["exc_info"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def get_game_logger() -> logging.Logger:
    return logging.getLogger(GAME_LOGGER_NAME)


def configure_game_logger(
    log_path: Optional[Path] = None,
    *,
    max_bytes: int = 1_000_000,
    backup_count: int = 5,
    logger: Optional[logging.Logger] = None,
    remote_mirror: Optional[RemoteMirror] = None,
    r2_log_key: str = R2_AUDIT_LOG_KEY,
    upload_interval_seconds: int = 30,
) -> logging.Logger:
    """Configure the gameplay audit logger with a rotating JSON handler.

    When R2 credentials are available, an R2-enabled handler is
    installed that mirrors the local log file to S3 on a timed cadence.
    """

    logger = logger or get_game_logger()
    log_path = Path(log_path or DEFAULT_AUDIT_LOG_PATH)
    log_path.parent.mkdir(parents=True, exist_ok=True)
    storage = remote_mirror or R2Storage.from_env()

    if storage:
        logging.getLogger(__name__).info("Remote audit log mirroring enabled")
    else:
        logging.getLogger(__name__).info(
            "R2 audit log mirroring disabled or misconfigured; writing to local files only"
        )

    handler_cls = R2LogHandler if storage else RotatingFileHandler
    handler_kwargs = {
        "maxBytes": max_bytes,
        "backupCount": backup_count,
        "encoding": "utf-8",
    }
    if storage:
        handler_kwargs.update(
            {
                "storage": storage,
                "remote_key": r2_log_key,
                "upload_interval_seconds": upload_interval_seconds,
            }
        )

    handler = handler_cls(log_path, **handler_kwargs)
    handler.setFormatter(StructuredAuditFormatter())
    handler.setLevel(logging.INFO)

    existing_handlers = [
        h
        for h in logger.handlers
        if isinstance(h, RotatingFileHandler)
        and getattr(h, "baseFilename", None) == str(log_path)
    ]
    for h in existing_handlers:
        logger.removeHandler(h)

    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    logger.propagate = False
    return logger


class R2LogHandler(RotatingFileHandler):
    """Rotating file handler that mirrors log files to R2."""

    def __init__(
        self,
        filename: Path,
        *,
        storage: RemoteMirror,
        remote_key: str,
        upload_interval_seconds: int,
        maxBytes: int,
        backupCount: int,
        encoding: str,
    ) -> None:
        super().__init__(
            filename,
            maxBytes=maxBytes,
            backupCount=backupCount,
            encoding=encoding,
        )
        self.storage = storage
        self.remote_key = remote_key
        self.upload_interval_seconds = max(upload_interval_seconds, 1)
        self._last_upload = 0.0
        self._rollover_upload_due = False
        self._remote_worker = RemoteUploadWorker(storage, remote_key)

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - thin wrapper
        self._rollover_upload_due = False
        super().emit(record)
        try:
            self._maybe_upload(force=self._rollover_upload_due)
        except Exception:
            self.handleError(record)

    def doRollover(self) -> None:  # pragma: no cover - thin wrapper
        super().doRollover()
        self._rollover_upload_due = True

    def _maybe_upload(self, *, force: bool = False) -> None:
        now = time.monotonic()
        if force or now - self._last_upload >= self.upload_interval_seconds:
            self._upload()

    def _upload(self) -> None:
        self.flush()
        if self._remote_worker.submit(Path(self.baseFilename)):
            self._last_upload = time.monotonic()

    def wait_for_remote(self, timeout: float) -> bool:
        return self._remote_worker.flush(timeout)

    def shutdown_remote(
        self,
        timeout: float = DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
    ) -> bool:
        self.acquire()
        try:
            self._upload()
            drained = self._remote_worker.shutdown(timeout)
        finally:
            self.release()
        if not drained:
            logging.getLogger(__name__).error(
                "Audit log remote key %s was not fully drained during bounded shutdown",
                self.remote_key,
            )
        return drained


def shutdown_game_logger(
    logger: logging.Logger,
    *,
    timeout: float = DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
) -> bool:
    """Bound the total drain time across the logger's remote audit handlers."""

    deadline = time.monotonic() + max(float(timeout), 0.0)
    drained = True
    for handler in tuple(logger.handlers):
        if not isinstance(handler, R2LogHandler):
            continue
        remaining = max(0.0, deadline - time.monotonic())
        drained = handler.shutdown_remote(remaining) and drained
    return drained


def actor_from_user(user: Any, *, role: str = "player") -> Dict[str, Any]:
    """Create a serialisable actor payload from a Telegram user-like object."""

    if user is None:
        return {"type": role}
    actor: Dict[str, Any] = {"type": role}
    for attr in ("id", "username", "full_name", "first_name", "last_name"):
        value = getattr(user, attr, None)
        if value is not None:
            actor[attr] = value
    is_bot = getattr(user, "is_bot", None)
    if is_bot is not None:
        actor["is_bot"] = bool(is_bot)
    return actor


def system_actor(source: str) -> Dict[str, Any]:
    return {"type": "system", "source": source}


def log_game_event(
    action: str,
    *,
    actor: Optional[Mapping[str, Any]] = None,
    target_country: Optional[str] = None,
    resources_before: Optional[Mapping[str, Any]] = None,
    resources_after: Optional[Mapping[str, Any]] = None,
    metadata: Optional[Mapping[str, Any]] = None,
    timestamp: Optional[float] = None,
    logger: Optional[logging.Logger] = None,
) -> None:
    """Emit a structured audit event describing a gameplay mutation."""

    if _DIAGNOSTIC_AUDIT.get():
        return

    payload: Dict[str, Any] = {
        "action": action,
        "timestamp": _isoformat(timestamp),
    }
    if actor is not None:
        payload["actor"] = dict(actor)
    if target_country is not None:
        payload["target_country"] = target_country
    if resources_before is not None:
        payload["resources_before"] = _normalise_mapping(resources_before)
    if resources_after is not None:
        payload["resources_after"] = _normalise_mapping(resources_after)
    if metadata:
        payload["metadata"] = _normalise_mapping(metadata)
    if _DATABASE_AUDIT_MODE.get() == "testing":
        payload.setdefault("metadata", {})["database_mode"] = "testing"

    (logger or get_game_logger()).info(action, extra={"event": payload})


def _normalise_mapping(values: Mapping[str, Any]) -> Dict[str, Any]:
    normalised: Dict[str, Any] = {}
    for key, value in values.items():
        normalised[str(key)] = _normalise_value(value)
    return normalised


def _normalise_value(value: Any) -> Any:
    if isinstance(value, Mapping):
        return _normalise_mapping(value)
    if isinstance(value, (list, tuple, set)):
        return [_normalise_value(v) for v in value]
    if isinstance(value, (int, float)):
        if isinstance(value, bool):
            return bool(value)
        return value
    if isinstance(value, (str, type(None))):
        return value
    try:
        return int(value)
    except Exception:
        return str(value)


def _isoformat(timestamp: Optional[float] = None) -> str:
    if timestamp is None:
        timestamp = time.time()
    dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
    return dt.isoformat().replace("+00:00", "Z")
