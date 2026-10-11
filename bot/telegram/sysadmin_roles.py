"""Sysadmin role management and environment configuration operations."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
import io
import logging
import os
from pathlib import Path
import time
from typing import Any, Dict, List, Optional

from dotenv import find_dotenv, set_key
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError

from ..config import BotConfig
from ..database import Database
from ..i18n import Translator
from ..logging_utils import actor_from_user, get_game_logger, log_game_event
from .admin_common import (
    _build_pagination_row,
    _display_input_prompt,
    _store_message_context,
    _sysadmin_state,
    _sysadmin_translator,
)
from .admin_entities import _sorted_players
from .auth import active_role_ids as _role_active_ids, locked_role_ids as _role_locked_ids
from .common import _paginate, _set_awaiting_input
from .sysadmin_database import _sysadmin_panel_markup


logger = logging.getLogger(__name__)
game_logger = get_game_logger()


def _persist_environment_variable(name: str, value: str) -> None:
    env_path_str = find_dotenv(usecwd=True)
    env_path = Path(env_path_str) if env_path_str else Path(".env")

    try:
        set_key(str(env_path), name, value)
    except Exception:
        logger.warning(
            "Failed to persist environment variable %s to %s", name, env_path, exc_info=True
        )


def _sync_role_environment(role: str, config: BotConfig, db: Database) -> None:
    # RuntimeDatabaseManager owns this marker; sandbox roles must never become
    # deployment configuration, which would grant Normal authority on reload.
    if getattr(db, "database_mode", "normal") != "normal":
        return

    env_name = "SYSADMIN_IDS" if role == "sysadmin" else "ADMIN_IDS"
    ids: set[int] = set()
    if role == "admin":
        ids.update(getattr(config, "admins", []) or [])
        try:
            ids.update(int(a) for a in db.list_admins())
        except Exception:
            pass
    else:
        ids.update(getattr(config, "sysadmins", []) or [])
        try:
            ids.update(int(a) for a in db.list_sysadmins())
        except Exception:
            pass
    value = ",".join(str(uid) for uid in sorted(ids))
    os.environ[env_name] = value
    _persist_environment_variable(env_name, value)


async def _export_environment_variables(
    query, context, translate: Translator, db: Database
) -> None:
    included_keys = ("ADMIN_IDS", "SYSADMIN_IDS", "PC_MODE")
    env_lines: List[str] = []
    included_keys_display = ", ".join(included_keys)
    for key in included_keys:
        value = os.environ.get(key)
        if value is not None:
            env_lines.append(f"{key}={value}")
    if not env_lines:
        try:
            await query.edit_message_text(
                translate(
                    "sysadmin_panel",
                    "env_empty",
                    default="No admin configuration environment variables found.",
                ),
                reply_markup=_sysadmin_panel_markup(db, translate),
            )
        except (BadRequest, TelegramError):
            try:
                await query.answer()
            except TelegramError:
                pass
        return
    payload = "\n".join(env_lines)
    if len(payload) < 3500:
        try:
            await query.edit_message_text(
                translate(
                    "sysadmin_panel",
                    "env_heading",
                    default=(
                        "Admin environment configuration "
                        f"({included_keys_display}):"
                    ),
                )
                + f"\n<pre>{escape(payload)}</pre>",
                parse_mode=ParseMode.HTML,
                reply_markup=_sysadmin_panel_markup(db, translate),
            )
        except (BadRequest, TelegramError):
            try:
                await query.answer()
            except TelegramError:
                pass
        return
    buffer = io.BytesIO(payload.encode("utf-8"))
    buffer.name = "environment.txt"
    await context.bot.send_document(
        chat_id=query.message.chat_id if query.message else query.from_user.id,
        document=InputFile(buffer, filename="environment.txt"),
        caption=translate(
            "sysadmin_panel",
            "env_file",
            default=(
                "Admin environment variables export "
                f"({included_keys_display})"
            ),
        ),
    )


def _role_label(role: str, translate: Translator) -> str:
    defaults = {"admin": "Admin", "sysadmin": "SysAdmin"}
    return translate(
        "sysadmin_roles", f"{role}_label", default=defaults.get(role, role)
    )


def _role_assignment_keyboard(
    context,
    translate: Translator,
    players: List[Dict[str, Any]],
    role: str,
    *,
    page: int,
    active_ids: set[int],
    locked_ids: set[int],
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(players, page)
    for info in visible:
        try:
            user_id = int(info.get("user_id") or info.get("id"))
        except Exception:
            continue
        name = info.get("name") or str(user_id)
        countries = info.get("countries", [])
        suffix = f" – {', '.join(campaign_text(country, translate) for country in countries)}" if countries else ""
        prefix = "🔒" if user_id in locked_ids else ("✅" if user_id in active_ids else "⬜️")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {name}{suffix}",
                    callback_data=f"sysadmin:assign_roles:{role}:toggle:{user_id}",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                f"sysadmin:assign_roles:{role}:page", current_page, total_pages, translate=translate
            )
        )
    manual_label = translate(
        "sysadmin_roles", "manual_entry", default="✍️ Enter ID"
    )
    back_label = translate("general", "back", default="⬅️ Back")
    rows.append(
        [
            InlineKeyboardButton(
                text=manual_label, callback_data=f"sysadmin:assign_roles:{role}:manual"
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text=back_label, callback_data="sysadmin:assign_roles")
        ]
    )
    return InlineKeyboardMarkup(rows)


def _role_assignment_overview(
    role: str,
    translate: Translator,
    assigned_labels: List[str],
) -> str:
    role_label = _role_label(role, translate)
    heading = translate(
        "sysadmin_roles",
        "role_heading",
        default="Manage {role} assignments",
        role=role_label,
    )
    assignees = ", ".join(assigned_labels) if assigned_labels else translate(
        "general", "none", default="None"
    )
    summary = translate(
        "sysadmin_roles",
        "current_assignees",
        default="Currently assigned: {assignees}. Tap to toggle.",
        assignees=assignees,
    )
    return f"{heading}\n\n{summary}"


async def _render_role_assignment(
    context,
    translate: Translator,
    state: Dict[str, Any],
    config: BotConfig,
    db: Database,
    role: str,
    *,
    query=None,
    page: Optional[int] = None,
) -> None:
    snapshot = db.snapshot()
    players = _sorted_players(snapshot)
    active_ids = _role_active_ids(role, config, db)
    locked_ids = _role_locked_ids(role, config, db)
    known_ids = {int(info.get("user_id") or 0) for info in players if info.get("user_id")}
    for uid in active_ids:
        if uid not in known_ids:
            players.append({"user_id": uid, "name": str(uid)})

    current_page = state.get("page", 0) if page is None else page
    state.update({"page": current_page, "role": role, "flow": "assign_roles"})
    keyboard = _role_assignment_keyboard(
        context,
        translate,
        players,
        role,
        page=current_page,
        active_ids=active_ids,
        locked_ids=locked_ids,
    )
    player_lookup = snapshot.get("players", {}) if isinstance(snapshot, dict) else {}
    assigned_labels: List[str] = []
    for uid in sorted(active_ids):
        entry = player_lookup.get(str(uid))
        label = entry.get("name") if isinstance(entry, dict) else None
        assigned_labels.append(escape(label or str(uid)))
    text = _role_assignment_overview(role, translate, assigned_labels)
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _role_menu_overview(
    query, context, translate: Translator, config: BotConfig, db: Database
) -> None:
    state = _sysadmin_state(context)
    active_admins = len(_role_active_ids("admin", config, db))
    active_sysadmins = len(_role_active_ids("sysadmin", config, db))
    overview = translate(
        "sysadmin_roles",
        "overview",
        default=(
            "Choose a role to manage.\n\n"
            "Admins: {admin_count}\nSysAdmins: {sysadmin_count}"
        ),
        admin_count=active_admins,
        sysadmin_count=active_sysadmins,
    )
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_role_label("admin", translate),
                    callback_data="sysadmin:assign_roles:admin",
                ),
                InlineKeyboardButton(
                    text=_role_label("sysadmin", translate),
                    callback_data="sysadmin:assign_roles:sysadmin",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="sysadmin:panel",
                )
            ],
        ]
    )
    _store_message_context(state, query)
    await query.edit_message_text(
        overview, parse_mode=ParseMode.HTML, reply_markup=keyboard
    )


async def _update_role_membership(
    context,
    config: BotConfig,
    db: Database,
    role: str,
    target_id: int,
    *,
    actor_user=None,
) -> tuple[bool, str]:
    translate = _sysadmin_translator(context, getattr(actor_user, "id", None))
    locked_ids = _role_locked_ids(role, config, db)
    if target_id in locked_ids:
        return False, translate(
            "sysadmin_roles",
            "locked_role",
            default="This role assignment cannot be changed for this user.",
        )

    active_ids = _role_active_ids(role, config, db)
    enable = target_id not in active_ids
    action_key = "role_assigned" if enable else "role_removed"
    if role == "admin":
        if enable:
            db.add_admin(target_id)
        else:
            db.remove_admin(target_id)
    else:
        if enable:
            db.add_sysadmin(target_id)
        else:
            db.remove_sysadmin(target_id)

    _sync_role_environment(role, config, db)

    timestamp = time.time()
    actor = actor_from_user(actor_user, role="sysadmin")
    log_game_event(
        f"sysadmin_{role}_{'add' if enable else 'remove'}",
        actor=actor,
        target_country=None,
        resources_before={},
        resources_after={},
        metadata={
            "role": role,
            "target": target_id,
            "enabled": enable,
            "handler": "_update_role_membership",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    message = translate(
        "sysadmin_roles",
        action_key,
        default=(
            "Assigned {role} role to {user}."
            if enable
            else "Removed {role} role from {user}."
        ),
        role=_role_label(role, translate),
        user=target_id,
    )
    return enable, message


async def _sysadmin_assign_roles(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _sysadmin_state(context)
    translate = _sysadmin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        await _role_menu_overview(query, context, translate, config, db)
        return

    role = params[0]
    if role not in {"admin", "sysadmin"}:
        await query.answer()
        return

    if len(params) > 1:
        action = params[1]
        if action == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            await _render_role_assignment(
                context, translate, state, config, db, role, query=query, page=page
            )
            return
        if action == "toggle" and len(params) > 2:
            try:
                target_id = int(params[2])
            except ValueError:
                await query.answer()
                return
            _, message = await _update_role_membership(
                context, config, db, role, target_id, actor_user=query.from_user
            )
            await query.answer(message, show_alert=True)
            await _render_role_assignment(
                context,
                translate,
                state,
                config,
                db,
                role,
                query=query,
                page=state.get("page", 0),
            )
            return
        if action == "manual":
            header = translate(
                "sysadmin_roles",
                "manual_prompt",
                default="Enter the Telegram user ID to toggle {role} access.",
                role=_role_label(role, translate),
            )
            state.update(
                {
                    "flow": "assign_roles",
                    "role": role,
                    "input_header": header,
                    "input_back_callback": f"sysadmin:assign_roles:{role}",
                    "input_cancel_callback": "sysadmin:panel",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "sysadmin",
                    "handler": "assign_role_manual",
                    "input_type": "int",
                    "state_key": "sysadmin_state",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return

    await _render_role_assignment(
        context, translate, state, config, db, role, query=query, page=state.get("page", 0)
    )
