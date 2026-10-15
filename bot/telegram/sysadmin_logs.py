"""Application and audit log retrieval for sysadmin operations."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from collections import deque
from html import escape
import io
import json
import logging
import os
from pathlib import Path
from typing import Any, Deque, List, Mapping, Optional

from telegram import InputFile
from telegram.constants import ParseMode

from ..i18n import Translator
from ..database import Database
from ..logging_utils import DEFAULT_AUDIT_LOG_PATH
from .sysadmin_database import _sysadmin_panel_markup


APP_LOG_BUFFER: Deque[str] = deque(maxlen=200)


_APP_LOG_HANDLER: Optional[logging.Handler] = None


APP_LOG_FORMATTER = logging.Formatter(
    "%(asctime)s %(levelname)s %(name)s: %(message)s"
)


class _BufferingLogHandler(logging.Handler):
    def __init__(self, buffer: Deque[str]) -> None:
        super().__init__(level=logging.INFO)
        self.buffer = buffer
        self.setFormatter(APP_LOG_FORMATTER)

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - thin wrapper
        try:
            message = self.format(record)
        except Exception:
            message = record.getMessage()
        self.buffer.append(message)


def _ensure_app_log_handler() -> None:
    global _APP_LOG_HANDLER
    if _APP_LOG_HANDLER is not None:
        return
    handler = _BufferingLogHandler(APP_LOG_BUFFER)
    logging.getLogger().addHandler(handler)
    _APP_LOG_HANDLER = handler


def _application_log_candidates() -> List[Path]:
    candidates: List[Path] = []
    for env_var in ("APP_LOG_PATH", "APPLICATION_LOG_PATH", "APP_LOG_FILE"):
        candidate = os.getenv(env_var)
        if candidate:
            candidates.append(Path(candidate))
    candidates.extend([
        Path("application.log"),
        Path("data") / "application.log",
        Path("logs") / "application.log",
    ])
    unique: List[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _read_application_logs() -> tuple[Optional[Path], List[str]]:
    for path in _application_log_candidates():
        if path.exists():
            try:
                return path, path.read_text(encoding="utf-8").splitlines()
            except OSError:
                break
    return None, list(APP_LOG_BUFFER)


def _format_audit_log_lines(lines: List[str], translate: Translator) -> str:
    entries: List[str] = []

    def _format_mapping(label: str, value: Any) -> str:
        if value in (None, {}, []):
            return ""
        serialized = json.dumps(value, ensure_ascii=False)
        return f"{label}: <code>{escape(serialized)}</code>"

    def _format_actor(actor: Any) -> str:
        if not isinstance(actor, Mapping):
            return ""
        parts = []
        role = actor.get("type")
        if role:
            parts.append(str(role))
        for key in ("id", "username", "full_name"):
            value = actor.get(key)
            if value:
                parts.append(str(value))
        return ", ".join(parts)

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except Exception:
            entries.append(f"• {escape(line)}")
            continue
        action = payload.get("action") or translate(
            "sysadmin_panel", "logs_unknown_action", default="Unknown action"
        )
        timestamp = payload.get("timestamp", "")
        actor = _format_actor(payload.get("actor"))
        header_bits = [escape(action)]
        if timestamp:
            header_bits.insert(0, escape(str(timestamp)))
        header = " – ".join(header_bits)
        details: List[str] = []
        if actor:
            details.append(
                translate(
                    "sysadmin_panel", "logs_actor", default="Actor: {actor}", actor=escape(actor)
                )
            )
        target_country = payload.get("target_country")
        if target_country:
            details.append(
                translate(
                    "sysadmin_panel",
                    "logs_country",
                    default="Country: {country}",
                    country=escape(campaign_text(str(target_country), translate)),
                )
            )
        for key, label_key in (
            ("resources_before", "logs_before"),
            ("resources_after", "logs_after"),
            ("metadata", "logs_metadata"),
        ):
            formatted = _format_mapping(
                translate(
                    "sysadmin_panel",
                    label_key,
                    default=label_key.replace("_", " ").title(),
                ),
                payload.get(key),
            )
            if formatted:
                details.append(formatted)
        entry = f"• {header}"
        if details:
            entry = entry + "\n  " + "\n  ".join(details)
        entries.append(entry)

    if not entries:
        return translate("sysadmin_panel", "logs_empty", default="Log file is empty.")
    return "\n\n".join(entries)


async def _send_recent_logs(
    query, context, translate: Translator, db: Database
) -> None:
    log_path = DEFAULT_AUDIT_LOG_PATH
    if not log_path.exists():
        await query.edit_message_text(
            translate(
                "sysadmin_panel", "logs_missing", default="No audit log file found."
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:  # pragma: no cover - IO failure
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "logs_error",
                default="Unable to read audit log: {error}",
                error=exc,
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    tail = lines[-30:] if lines else []
    payload = _format_audit_log_lines(tail, translate)
    if len(payload) < 3500:
        await query.edit_message_text(
            translate(
                "sysadmin_panel", "logs_heading", default="Recent audit log entries"
            )
            + f"\n{payload}",
            parse_mode=ParseMode.HTML,
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    buffer = io.BytesIO(payload.encode("utf-8"))
    buffer.name = "audit-log.txt"
    await context.bot.send_document(
        chat_id=query.message.chat_id if query.message else query.from_user.id,
        document=InputFile(buffer, filename="audit-log.txt"),
        caption=translate(
            "sysadmin_panel", "logs_file", default="Recent audit log entries"
        ),
    )

async def _send_application_logs(
    query, context, translate: Translator, db: Database
) -> None:
    log_path, lines = _read_application_logs()
    if log_path is None and not lines:
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "app_logs_missing",
                default="No application logs are available yet.",
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return

    try:
        tail = (lines or [])[-40:]
    except Exception:
        tail = []
    payload = "\n".join(tail) or translate(
        "sysadmin_panel", "app_logs_empty", default="No recent application log entries."
    )

    if len(payload) < 3500:
        heading_key = "app_logs_heading_from" if log_path else "app_logs_heading"
        heading_default = (
            "Recent application logs from {path}"
            if log_path
            else "Recent application logs"
        )
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                heading_key,
                default=heading_default,
                path=log_path,
            )
            + f"\n<pre>{escape(payload)}</pre>",
            parse_mode=ParseMode.HTML,
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return

    buffer = io.BytesIO(payload.encode("utf-8"))
    filename = "application-log.txt"
    buffer.name = filename
    caption_key = "app_logs_file_from" if log_path else "app_logs_file"
    caption_default = (
        "Recent application logs from {path}"
        if log_path
        else "Recent application logs"
    )
    await context.bot.send_document(
        chat_id=query.message.chat_id if query.message else query.from_user.id,
        document=InputFile(buffer, filename=filename),
        caption=translate(
            "sysadmin_panel",
            caption_key,
            default=caption_default,
            path=log_path,
        ),
    )
