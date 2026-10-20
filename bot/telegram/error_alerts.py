"""Unhandled-error reporting and duplicate-alert suppression."""
from __future__ import annotations

import json
import logging
import time
from typing import Dict

from telegram.error import BadRequest, NetworkError, RetryAfter
from telegram.ext import ContextTypes

from ..i18n import Translator
from .announcements import _alert_sysadmins
from .common import get_translator
from .error_diagnostics import (
    DiagnosticRedactor, bounded, exception_signature as _exception_signature,
    format_exception_details as _format_exception_details, log_exception,
)


logger = logging.getLogger(__name__)
ERROR_ALERT_SUPPRESSION_SECONDS = 300
_LAST_ERROR_ALERTS: Dict[str, float] = {}

# Only fixed route vocabulary is safe to display; callback suffixes often contain
# country names, opaque tokens or user input. Unknown routes remain structural.
_ROUTE_NAMESPACES = {"menu", "admin", "sysadmin", "country", "trade", "language", "r"}
_ROUTE_ACTIONS = {
    "main", "my_country", "view_countries", "trades", "language", "admin", "sysadmin",
    "panel", "group", "countries_table", "check_country", "control_decisions", "spirits",
    "triggers", "resource_caps", "give_resources", "take_resources", "change_password",
    "password_required", "test_mode", "showcase_mode", "self_test", "database",
    "database_upload", "database_delete", "env", "logs", "app_logs", "announcement",
    "start", "list", "send", "sign", "revoke", "cancel", "add", "type", "resource",
    "set", "buy", "purchase", "decision_select", "decisions", "page", "i",
}


def _is_message_not_modified_error(error: BaseException | None) -> bool:
    return isinstance(error, BadRequest) and "message is not modified" in str(error).lower()


def _is_transport_error(error: BaseException | None) -> bool:
    # BadRequest inherits NetworkError in PTB, but is a rejected API request.
    return isinstance(error, RetryAfter) or (
        isinstance(error, NetworkError) and not isinstance(error, BadRequest)
    )


def _update_parts(update):
    query = getattr(update, "callback_query", None)
    message = (getattr(update, "effective_message", None)
               or getattr(update, "message", None) or getattr(query, "message", None))
    user = getattr(query, "from_user", None) or getattr(update, "effective_user", None)
    markup = getattr(message, "reply_markup", None)
    keyboard = getattr(markup, "inline_keyboard", None) or ()
    return query, message, user, keyboard


def _callback_summary(data) -> str:
    if not isinstance(data, str):
        return "-" if data is None else "[payload omitted]"
    segments = data.split(":", 2)
    route = segments[0] if segments[0] in _ROUTE_NAMESPACES else "[route omitted]"
    if len(segments) > 1 and segments[1] in _ROUTE_ACTIONS and segments[0] in _ROUTE_NAMESPACES:
        route += ":" + segments[1]
    return f"{route} (bytes={len(data.encode('utf-8', errors='replace'))}; payload omitted)"


def _numeric_id(value) -> str:
    return str(value) if isinstance(value, int) else "-"


def _summarize_update_for_alert(
    update: object, translate: Translator | None = None, *, context=None,
) -> str:
    heading = (translate("error_alerts", "summary_heading", default="Update summary:")
               if translate else "Update summary:")
    if update is None:
        unavailable = (translate("error_alerts", "summary_unavailable", default="unavailable")
                       if translate else "unavailable")
        return bounded(f"{heading} {unavailable}", 1200)
    omitted = (translate("error_alerts", "context_omitted", default="[additional context omitted]")
               if translate else "[additional context omitted]")
    query, message, user, keyboard = _update_parts(update)
    callback_data = getattr(query, "data", None)
    chat = getattr(message, "chat", None) or getattr(update, "effective_chat", None)
    user_data = getattr(context, "user_data", None) or {}
    history = user_data.get("menu_history") or []
    menu = history[-1] if isinstance(history, (list, tuple)) and history else None
    if isinstance(menu, str) and ":" not in menu:
        menu = f"menu:{menu}"
    awaiting = user_data.get("awaiting_input") or {}
    flow = awaiting.get("flow") if isinstance(awaiting, dict) else None
    flow = flow if flow in {"admin", "sysadmin"} else "-"
    buttons = []
    matched = []
    total = 0
    for row_index, row in enumerate(keyboard, 1):
        for column_index, button in enumerate(row, 1):
            total += 1
            data = getattr(button, "callback_data", None)
            position = f"{row_index}:{column_index}"
            if callback_data is not None and data == callback_data and len(matched) < 4:
                matched.append(position)
            if len(buttons) < 4:
                buttons.append({"position": position, "callback": _callback_summary(data)})
    summary = (
        f"{heading}\ncallback: {_callback_summary(callback_data)}"
        f"\nuser_id={_numeric_id(getattr(user, 'id', None))}"
        f" chat_id={_numeric_id(getattr(chat, 'id', None))}"
        f" message_id={_numeric_id(getattr(message, 'message_id', None))}"
        f"\nmenu: {_callback_summary(menu)}; input_flow={flow}"
        f"\nkeyboard: rows={len(keyboard)} buttons={total}"
        f" matched={','.join(matched[:4]) or '-'}"
        f"\n{json.dumps(buttons, ensure_ascii=False)}"
    )
    if total > len(buttons):
        summary += "\n" + omitted
    return bounded(summary, 1200, omitted)


def _diagnostic_redactor(update, context) -> DiagnosticRedactor:
    query, message, _, keyboard = _update_parts(update)
    private = [getattr(query, "data", None)]
    for attr in ("text", "caption"):
        value = getattr(message, attr, None)
        private.append(value)
        # Commands can echo only their arguments in parser exceptions.
        if isinstance(value, str) and value.startswith("/"):
            command = value.split(maxsplit=1)
            if len(command) == 2:
                private.append(command[1])
    for row in keyboard:
        for button in row:
            private.extend(getattr(button, attr, None) for attr in ("text", "callback_data", "url"))
    # Split parsers may echo just the opaque part rather than the whole callback.
    callbacks = [getattr(query, "data", None)]
    callbacks.extend(getattr(button, "callback_data", None) for row in keyboard for button in row)
    for data in callbacks:
        if isinstance(data, str):
            private.extend(part for part in data.split(":")
                           if part and not part.isdecimal()
                           and part not in _ROUTE_NAMESPACES and part not in _ROUTE_ACTIONS)
    application = getattr(context, "application", None)
    bot_data = getattr(application, "bot_data", {})
    config = bot_data.get("config")
    private.extend(getattr(config, attr, None) for attr in ("bot_token", "registration_password"))
    # The active database can have a newer registration password than startup config.
    db = bot_data.get("db")
    if db is not None:
        try:
            private.append(db.get_registration_password())
        except Exception:
            pass  # Diagnostics must still work when the active DB is unavailable.
    return DiagnosticRedactor(private)


def _error_alert_suppressed(signature: str) -> bool:
    now = time.monotonic()
    expired = [key for key, sent in _LAST_ERROR_ALERTS.items()
               if now - sent >= ERROR_ALERT_SUPPRESSION_SECONDS]
    for key in expired:
        _LAST_ERROR_ALERTS.pop(key, None)
    if signature in _LAST_ERROR_ALERTS:
        return True
    _LAST_ERROR_ALERTS[signature] = now
    return False


async def handle_application_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = getattr(context, "error", None)
    if _is_message_not_modified_error(error):
        logger.info("Ignoring BadRequest: message is not modified.")
        return
    redact = _diagnostic_redactor(update, context)
    summary = redact(_summarize_update_for_alert(update, context=context))
    log_exception(logger, f"Unhandled application exception\n{summary}", error, redact)
    signature = _exception_signature(error)
    if _error_alert_suppressed(signature):
        logger.info("Suppressing duplicate error alert for signature %s", signature)
        return

    def localized_message(chat_id: int) -> str:
        translate = get_translator(context, chat_id)
        heading = translate("error_alerts", "heading", default="There's an error")
        omitted = bounded(translate("error_alerts", "details_omitted", default="[diagnostic details omitted]"), 80)
        parts = [bounded(redact(heading), 150), redact(_summarize_update_for_alert(update, translate, context=context))]
        if _is_transport_error(error):
            parts.append(bounded(redact(translate(
                "error_alerts", "transport_failure",
                default="Telegram transport/rate-limit failure; the operation may be incomplete.",
            )), 250))
            details = " ".join(redact(f"{type(error).__name__}: {error}").split())
            parts.append(bounded(details, 1200, omitted))
        else:
            parts.append(_format_exception_details(error, redact, limit=2400, omitted=omitted))
        # The fixed budgets leave room even for localized context and astral emoji.
        return bounded(redact("\n\n".join(parts)), 4000, omitted)

    try:
        delivered = await _alert_sysadmins(
            context, localized_message, label="unhandled application error", error_redactor=redact,
        )
        if not delivered:
            _LAST_ERROR_ALERTS.pop(signature, None)
    except Exception as alert_error:
        _LAST_ERROR_ALERTS.pop(signature, None)
        log_exception(logger, "Failed to alert sysadmins of unhandled error", alert_error, redact)
