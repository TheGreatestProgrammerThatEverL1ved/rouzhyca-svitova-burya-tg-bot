"""Sysadmin database import, export, and destructive reset workflows."""
from __future__ import annotations

from copy import deepcopy
import asyncio
import io
import json
import logging
from secrets import token_urlsafe
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, NetworkError, TelegramError
from telegram.ext import ContextTypes

from ..config import BotConfig
from ..database import DEFAULT_DB, Database
from ..i18n import Translator
from ..keyboards import sysadmin_panel_keyboard
from ..runtime_database import database_manager, serialized_database_update
from .admin_common import (
    _build_text_input_markup,
    _clear_sysadmin_state,
    _store_message_context,
    _sysadmin_state,
    _sysadmin_translator,
)
from .auth import is_sysadmin
from .common import _set_awaiting_input
from .runtime_cache import _refresh_application_cache
from .sysadmin_test_mode import active_mode_text
from .trades import reschedule_trade_timeouts


logger = logging.getLogger(__name__)


def _sysadmin_panel_markup(
    db: Database,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    return sysadmin_panel_keyboard(
        translate,
        registration_password_required=db.get_registration_password_required(),
        test_mode=bool(getattr(db, "is_testing", False)),
        showcase_mode=getattr(db, "database_mode", "normal") == "showcase",
    )


@serialized_database_update
async def handle_document_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    manager = database_manager(context)
    if manager is not None and not manager.message_is_current(update.message):
        await update.message.reply_text(_sysadmin_translator(context, update.effective_user.id)("test_mode", "stale_message"))
        return
    message = update.message
    document = message.document
    if document is None:
        return
    awaiting = context.user_data.get("awaiting_input")
    if not awaiting or awaiting.get("handler") != "database_upload":
        return
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    translate = _sysadmin_translator(context, update.effective_user.id)
    state = _sysadmin_state(context)
    state["translator"] = translate
    if not is_sysadmin(update.effective_user.id, config, db):
        await message.reply_text(
            translate("admin_panel", "not_admin", default="You are not an administrator.")
        )
        _clear_sysadmin_state(context)
        return
    if state.get("flow") != "database_upload":
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_expired",
                default="Database upload session expired. Please reopen the SysAdmin panel.",
            )
        )
        _clear_sysadmin_state(context)
        return
    try:
        payload_bytes = await _download_database_document(context, document.file_id)
    except Exception as exc:
        _log_upload_failure("download", exc, committed=False)
        await message.reply_text(translate(
            "sysadmin_panel", "database_upload_not_applied", stage="download",
            default="Database upload was not applied (stage: {stage}). The active database is unchanged. Check the file or logs before retrying.",
        ))
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    try:
        payload_text = payload_bytes.decode("utf-8")
        snapshot = json.loads(payload_text)
        if not isinstance(snapshot, dict):
            raise ValueError("Snapshot must be a JSON object")
    except ValueError as exc:
        _log_upload_failure("parse", exc, committed=False)
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_invalid",
                default="The uploaded file does not contain valid JSON.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    except Exception as exc:
        _log_upload_failure("parse", exc, committed=False)
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_not_applied", stage="parse",
                default="Database upload was not applied (stage: {stage}). The active database is unchanged. Check the file or logs before retrying.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    try:
        db.replace_data(snapshot, event_mode="recovery")
    except Exception as exc:
        _log_upload_failure("replace", exc, committed=False)
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_not_applied", stage="replace",
                default="Database upload was not applied (stage: {stage}). The active database is unchanged. Check the file or logs before retrying.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    # Local replacement is authoritative. Consume the upload before any fallible
    # refresh or Telegram delivery, so a committed import cannot become a retry.
    _clear_sysadmin_state(context)
    failed_stages = []
    if manager is not None:
        try:
            manager.replaced(context.application)
        except Exception as exc:
            _log_upload_failure("publication", exc, committed=True)
            failed_stages.append("publication")
    try:
        _refresh_application_cache(context, config, db)
    except Exception as exc:
        _log_upload_failure("cache", exc, committed=True)
        failed_stages.append("cache")
    if manager is not None:
        try:
            manager.refresh_session(context)
        except Exception as exc:
            _log_upload_failure("session", exc, committed=True)
            failed_stages.append("session")
        try:
            reschedule_trade_timeouts(context)
        except Exception as exc:
            _log_upload_failure("timers", exc, committed=True)
            failed_stages.append("timers")
    if failed_stages:
        confirmation = translate(
            "sysadmin_panel", "database_upload_applied_warning",
            stage=", ".join(failed_stages),
            default="Database upload was applied and saved, but runtime refresh failed (stage: {stage}). Do not upload again. Check the logs before continuing.",
        )
    else:
        confirmation = translate(
            "sysadmin_panel", "database_upload_success",
            default="Database upload applied successfully.",
        )
    try:
        await message.reply_text(confirmation, reply_markup=_sysadmin_panel_markup(db, translate))
    except Exception as exc:
        _log_upload_failure("response", exc, committed=True)
        # A keyboard/rendering failure or one failed send must not report that
        # replacement failed. A plain status is safe even if acknowledgement was lost.
        try:
            await message.reply_text(confirmation)
        except Exception as retry_exc:
            _log_upload_failure("response", retry_exc, committed=True)


def _log_upload_failure(stage: str, exc: Exception, *, committed: bool) -> None:
    # Validator/transport exception messages may contain imported values, names
    # or credentials. Log only controlled stage codes and the exception class.
    logger.error("Database upload stage=%s committed=%s error_type=%s",
                 stage, committed, type(exc).__name__)


async def _download_database_document(context, file_id: str) -> bytearray:
    # Retrieval is read-only and safe to retry. Parsing and destructive snapshot
    # replacement stay outside the loop and execute at most once.
    for attempt in range(3):
        stage = "get_file"
        try:
            file = await context.bot.get_file(
                file_id, read_timeout=30, connect_timeout=10, pool_timeout=10,
            )
            stage = "download"
            return await file.download_as_bytearray(
                read_timeout=30, connect_timeout=10, pool_timeout=10,
            )
        except BadRequest:
            raise
        except NetworkError as exc:
            _log_upload_failure(stage, exc, committed=False)
            if attempt == 2:
                raise
            await asyncio.sleep(0.5 * (attempt + 1))
    raise AssertionError("Unreachable download retry state")


async def _render_sysadmin_panel(query, translate: Translator, db: Database) -> None:
    await query.edit_message_text(
        translate("sysadmin_panel", "heading", default="SysAdmin panel") + "\n\n"
        + active_mode_text(translate, getattr(db, "database_mode", "normal")),
        reply_markup=_sysadmin_panel_markup(db, translate),
        parse_mode=ParseMode.HTML,
    )


def _database_reset_payload(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    payload = deepcopy(DEFAULT_DB)
    preserve_keys = (
        "admins",
        "sysadmins",
        "settings",
        "locale_overrides",
        "text_overrides",
        "tradable_resources",
    )
    for key in preserve_keys:
        value = snapshot.get(key)
        if value is not None:
            payload[key] = deepcopy(value)
    return payload


async def _sysadmin_confirm_database_delete(query, context, db: Database, translate: Translator) -> None:
    manager = database_manager(context)
    token = token_urlsafe(12)
    _sysadmin_state(context)["database_delete_confirmation"] = {
        "token": token, "database": db, "actor": query.from_user.id,
        "generation": manager.generation if manager else None,
    }
    prompt = active_mode_text(translate, getattr(db, "database_mode", "normal")) + "\n\n" + translate(
        "sysadmin_panel",
        "database_delete_confirm",
        default=(
            "⚠️ This will delete all game data. A backup will be sent before deletion. "
            "Continue?"
        ),
    )
    confirm_label = translate(
        "sysadmin_panel",
        "database_delete_action",
        default="🗑️ Delete database",
    )
    cancel_label = translate("general", "cancel", default="❌ Cancel")
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=confirm_label,
                    callback_data="sysadmin:database_delete:confirm:" + token,
                )
            ],
            [
                InlineKeyboardButton(
                    text=cancel_label,
                    callback_data="sysadmin:panel",
                )
            ],
        ]
    )
    await query.edit_message_text(
        prompt,
        reply_markup=keyboard,
        parse_mode=ParseMode.HTML,
    )


async def _sysadmin_delete_database(
    query, context, config: BotConfig, db: Database, translate: Translator
) -> None:
    chat_id = query.message.chat_id if query.message else query.from_user.id
    caption = translate(
        "sysadmin_panel",
        "database_delete_backup_caption",
        default="Database backup before deletion.",
    )
    try:
        await context.bot.send_document(
            chat_id=chat_id,
            document=_database_snapshot_document(db),
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
    except Exception:
        logger.exception("Failed to prepare or deliver database backup before deletion", exc_info=True)
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "database_delete_backup_failed",
                default=(
                    "Unable to prepare or deliver the backup. The database was not deleted. "
                    "Please start deletion again to retry."
                ),
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return

    snapshot = db.snapshot()
    payload = _database_reset_payload(snapshot)
    db.replace_data(payload, event_mode="recovery")
    _refresh_application_cache(context, config, db)
    manager = database_manager(context)
    if manager is not None:
        manager.replaced(context.application)
        manager.refresh_session(context)
        reschedule_trade_timeouts(context)
    _clear_sysadmin_state(context)
    confirmation = translate(
        "sysadmin_panel",
        "database_delete_success",
        default="Database reset complete. Game data cleared.",
    )
    await query.edit_message_text(
        confirmation,
        reply_markup=_sysadmin_panel_markup(db, translate),
    )


async def _render_sysadmin_database_upload_prompt(
    context,
    translate: Translator,
    state: Dict[str, Any],
    *,
    query=None,
) -> None:
    prompt = active_mode_text(translate, getattr(context.application.bot_data["db"], "database_mode", "normal")) + "\n\n" + translate(
        "sysadmin_panel",
        "database_upload_prompt",
        default="Send a database JSON file to replace the current database snapshot.",
    )
    markup = _build_text_input_markup(
        state.get("input_back_callback"),
        state.get("input_cancel_callback"),
        translate,
    )
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


async def _sysadmin_prompt_database_upload(
    query,
    context,
    translate: Translator,
) -> None:
    state = _sysadmin_state(context)
    state.update(
        {
            "flow": "database_upload",
            "input_back_callback": "sysadmin:panel",
            "input_cancel_callback": "sysadmin:panel",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "sysadmin",
            "handler": "database_upload",
            "state_key": "sysadmin_state",
        },
    )
    await _render_sysadmin_database_upload_prompt(context, translate, state, query=query)


async def _send_database_export(query, context, db: Database, translate: Translator) -> None:
    document, persisted = _database_export_document(db)
    caption = active_mode_text(translate, getattr(db, "database_mode", "normal")) + "\n" + translate(
        "sysadmin_panel", "database_caption", default="Current database snapshot.",
    )
    confirmation = translate(
        "sysadmin_panel",
        "database_export_sent",
        default="Database export sent to your chat.",
    )
    fallback_confirmation = translate(
        "sysadmin_panel",
        "database_export_sent_fallback",
        default="Database export sent using an in-memory snapshot.",
    )
    error_message = translate(
        "sysadmin_panel",
        "database_export_failed",
        default="Unable to deliver the database export. Please try again.",
    )
    await query.answer(
        translate(
            "sysadmin_panel",
            "database_exporting" if persisted else "database_exporting_memory",
            default="Preparing database export…"
            if persisted
            else "Preparing in-memory database snapshot…",
        )
    )
    chat_id = query.message.chat_id if query.message else query.from_user.id
    try:
        await context.bot.send_document(
            chat_id=chat_id,
            document=document,
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
        await query.edit_message_text(
            confirmation, reply_markup=_sysadmin_panel_markup(db, translate)
        )
        return
    except (FileNotFoundError, OSError, TelegramError) as exc:
        logger.exception("Database export delivery failed; attempting fallback", exc_info=True)

    if not persisted:
        await query.edit_message_text(
            error_message, reply_markup=_sysadmin_panel_markup(db, translate)
        )
        return

    try:
        snapshot_document = _database_snapshot_document(db)
        await context.bot.send_document(
            chat_id=chat_id,
            document=snapshot_document,
            caption=caption,
            parse_mode=ParseMode.HTML,
        )
        await query.edit_message_text(
            fallback_confirmation,
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    except TelegramError:
        logger.exception("Failed to deliver in-memory database export", exc_info=True)
    except Exception:
        logger.exception("Unexpected error sending in-memory database export", exc_info=True)

    await query.edit_message_text(
        error_message, reply_markup=_sysadmin_panel_markup(db, translate)
    )


def _database_export_document(db: Database) -> Tuple[InputFile, bool]:
    db_path = getattr(db, "path", None)
    if not isinstance(db_path, Path):
        db_path = Path("data") / "database.json"
    if db_path.exists():
        return InputFile(db_path.open("rb"), filename=_database_export_filename(db)), True

    return _database_snapshot_document(db), False


def _database_snapshot_document(db: Database) -> InputFile:
    buffer = io.BytesIO()
    buffer.write(json.dumps(db.snapshot(), ensure_ascii=False, indent=2).encode("utf-8"))
    buffer.seek(0)
    buffer.name = _database_export_filename(db)
    return InputFile(buffer, filename=_database_export_filename(db))


def _database_export_filename(db: Database) -> str:
    mode = getattr(db, "database_mode", "normal")
    return "database.json" if mode == "normal" else f"{mode}_database.json"
