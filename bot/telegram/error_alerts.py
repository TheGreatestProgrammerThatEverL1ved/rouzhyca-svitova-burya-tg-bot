"""Unhandled-error reporting and duplicate-alert suppression."""
from __future__ import annotations

import json
import logging
import time
import traceback
from typing import Dict

from telegram.error import BadRequest
from telegram.ext import ContextTypes

from ..i18n import Translator
from .announcements import _alert_sysadmins
from .common import get_translator


logger = logging.getLogger(__name__)


ERROR_ALERT_SUPPRESSION_SECONDS = 300


_LAST_ERROR_ALERTS: Dict[str, float] = {}


def _exception_signature(error: BaseException | None) -> str:
    if error is None:
        return "unknown"
    return f"{type(error).__name__}:{error}"


def _format_exception_details(error: BaseException | None) -> str:
    if error is None:
        return "No exception information available."
    formatted = "".join(traceback.format_exception(error)).strip()
    return formatted or repr(error)


def _is_message_not_modified_error(error: BaseException | None) -> bool:
    if not isinstance(error, BadRequest):
        return False
    message = str(error)
    return "message is not modified" in message.lower()


def _summarize_update_for_alert(
    update: object, translate: Translator | None = None
) -> str:
    summary_heading = (
        translate(
            "error_alerts",
            "summary_heading",
            default="Update summary:",
        )
        if translate
        else "Update summary:"
    )
    if update is None:
        unavailable = (
            translate(
                "error_alerts",
                "summary_unavailable",
                default="unavailable",
            )
            if translate
            else "unavailable"
        )
        return f"{summary_heading} {unavailable}"
    callback_query = getattr(update, "callback_query", None)
    callback_data = getattr(callback_query, "data", None) if callback_query else None
    from_user = None
    if callback_query:
        from_user = getattr(callback_query, "from_user", None)
    from_user = from_user or getattr(update, "effective_user", None)
    from_user_id = getattr(from_user, "id", None) if from_user else None
    from_username = getattr(from_user, "username", None) if from_user else None
    message = getattr(update, "effective_message", None)
    if message is None:
        message = getattr(update, "message", None)
    if message is None and callback_query is not None:
        message = getattr(callback_query, "message", None)
    chat_id = None
    message_id = None
    reply_markup = None
    if message is not None:
        chat = getattr(message, "chat", None)
        chat_id = getattr(chat, "id", None) if chat else None
        message_id = getattr(message, "message_id", None)
        reply_markup = getattr(message, "reply_markup", None)
    inline_keyboard = (
        getattr(reply_markup, "inline_keyboard", None) if reply_markup else None
    )
    keyboard_summary = []
    if inline_keyboard:
        for row in inline_keyboard:
            row_summary = []
            for button in row:
                row_summary.append(
                    {
                        "text": str(getattr(button, "text", "")),
                        "callback_data": (
                            str(getattr(button, "callback_data", ""))
                            if getattr(button, "callback_data", None) is not None
                            else None
                        ),
                    }
                )
            keyboard_summary.append(row_summary)
    reply_markup_summary = json.dumps(keyboard_summary, ensure_ascii=False)
    username_display = f"@{from_username}" if from_username else "-"
    return (
        f"{summary_heading}\ncallback_data: {callback_data or '-'}"
        f"\nfrom_user: {from_user_id or '-'} ({username_display})"
        f"\nmessage: chat_id={chat_id or '-'} message_id={message_id or '-'}"
        f"\nreply_markup: {reply_markup_summary}"
    )


def _error_alert_suppressed(signature: str) -> bool:
    now = time.monotonic()
    last_sent = _LAST_ERROR_ALERTS.get(signature)
    if last_sent is not None and now - last_sent < ERROR_ALERT_SUPPRESSION_SECONDS:
        return True
    _LAST_ERROR_ALERTS[signature] = now
    return False


async def handle_application_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = getattr(context, "error", None)
    if _is_message_not_modified_error(error):
        logger.info("Ignoring BadRequest: message is not modified.")
        return
    logger.exception(
        "Unhandled application exception while processing update %s", update, exc_info=True
    )
    signature = _exception_signature(error)
    if _error_alert_suppressed(signature):
        logger.info("Suppressing duplicate error alert for signature %s", signature)
        return

    def localized_message(chat_id: int) -> str:
        translate = get_translator(context, chat_id)
        message_parts = [
            translate(
                "error_alerts",
                "heading",
                default="There's an error",
            ),
            _summarize_update_for_alert(update, translate),
        ]
        if error:
            message_parts.append(_format_exception_details(error))
        message = "\n\n".join(message_parts)
        if len(message) > 4000:
            return message[:3997] + "..."
        return message

    try:
        await _alert_sysadmins(
            context,
            localized_message,
            label="unhandled application error",
        )
    except Exception:
        logger.exception("Failed to alert sysadmins of unhandled error", exc_info=True)
