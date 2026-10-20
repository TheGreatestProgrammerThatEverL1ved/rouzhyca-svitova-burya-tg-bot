"""Announcement delivery workflows shared by admin and sysadmin panels."""
from __future__ import annotations

import logging
from typing import Any, Callable, Dict, Iterable, List, Mapping

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..i18n import Translator
from .admin_common import (
    _announcement_state,
    _clear_announcement_state,
    _clear_awaiting_input,
    _display_input_prompt,
    _store_message_context,
)
from .auth import role_ids
from .common import _all_player_ids, _set_awaiting_input
from .error_diagnostics import log_exception


logger = logging.getLogger(__name__)


def _admin_recipient_ids(config: BotConfig, db: Database | None = None) -> set[int]:
    recipients = role_ids("admin", config, db)
    recipients.update(role_ids("sysadmin", config, db))
    return recipients


async def _broadcast_message(
    context,
    recipients: Iterable[int],
    text: str | Callable[[int], str],
    *,
    label: str,
    error_redactor=None,
) -> int:
    sent = 0
    for chat_id in set(recipients):
        try:
            message = text(chat_id) if callable(text) else text
            await context.bot.send_message(chat_id=chat_id, text=message)
            sent += 1
        except Exception as error:
            log_exception(logger, f"Failed to send {label}", error, error_redactor)
    return sent


async def _alert_sysadmins(
    context,
    message: str | Callable[[int], str],
    *,
    label: str = "sysadmin alert",
    error_redactor=None,
) -> int:
    config: BotConfig | None = context.application.bot_data.get("config")
    sysadmins: Iterable[int] = getattr(config, "sysadmins", []) if config else []
    recipients: List[int] = []
    for candidate in sysadmins:
        try:
            recipients.append(int(candidate))
        except Exception:
            continue
    if not recipients:
        return 0
    return await _broadcast_message(
        context, recipients, message, label=label, error_redactor=error_redactor,
    )


SYSADMIN_ANNOUNCEMENT_ROLES: list[tuple[str, str]] = [
    ("players", "Players"),
    ("admins", "Admins"),
    ("sysadmins", "SysAdmins"),
]


SYSADMIN_ANNOUNCEMENT_DEFAULT_ROLES = {"players"}


def _sysadmin_selected_roles(state: Mapping[str, Any]) -> set[str]:
    roles = state.get("announcement_roles")
    valid_roles = {role for role, _ in SYSADMIN_ANNOUNCEMENT_ROLES}
    if roles is None:
        return set(SYSADMIN_ANNOUNCEMENT_DEFAULT_ROLES)
    if isinstance(roles, (list, set, tuple)):
        selected = {r for r in roles if r in valid_roles}
    elif isinstance(roles, str):
        selected = {roles} if roles in valid_roles else set()
    else:
        selected = set()
    return selected


def _sysadmin_announcement_recipients(
    state: Mapping[str, Any], config: BotConfig | None, db: Database
) -> set[int]:
    selected_roles = _sysadmin_selected_roles(state)
    recipients: set[int] = set()
    if "players" in selected_roles:
        recipients.update(_all_player_ids(db))
    if "admins" in selected_roles:
        recipients.update(_admin_recipient_ids(config, db))
    if "sysadmins" in selected_roles:
        try:
            recipients.update(int(s) for s in getattr(config, "sysadmins", []) or [])
        except Exception:
            pass
    return recipients


async def _broadcast_sysadmin_announcement(
    context, recipients: Iterable[int], text: str
) -> int:
    return await _broadcast_message(
        context, recipients, text, label="sysadmin announcement"
    )


async def _apply_sysadmin_announcement(
    context,
    db: Database,
    announcement_text: str,
    translate: Translator,
    *,
    state_key: str = "sysadmin_state",
    message=None,
) -> None:
    state = _announcement_state(context, state_key)
    config: BotConfig | None = None
    if context.application:
        config_candidate = context.application.bot_data.get("config")
        if isinstance(config_candidate, BotConfig):
            config = config_candidate
    cleaned = announcement_text.strip()
    if not cleaned:
        if message is not None:
            await message.reply_text(
                translate("validation", "value_required", default="Value cannot be empty.")
            )
        roles_summary = _sysadmin_announcement_role_summary(
            translate, _sysadmin_selected_roles(state)
        )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "sysadmin_panel",
                    "announcement_prompt",
                    default="Enter an announcement to send to: {roles}.",
                    roles=roles_summary,
                ),
            ),
        )
        return

    recipients = _sysadmin_announcement_recipients(state, config, db)
    if not recipients:
        warning = translate(
            "sysadmin_panel",
            "announcement_no_recipients",
            default="No recipients match the selected roles. Update the selection and try again.",
        )
        if message is not None:
            await message.reply_text(warning)
        else:
            message_context = state.get("message_context")
            if message_context:
                await context.bot.edit_message_text(warning, **message_context)
        _clear_awaiting_input(context)
        return

    header = translate(
        "sysadmin_panel",
        "announcement_header",
        default="📢 Announcement",
    )
    payload = f"{header}\n\n{cleaned}"
    sent = await _broadcast_sysadmin_announcement(context, recipients, payload)
    message_context = state.get("message_context")
    _clear_awaiting_input(context)
    _clear_announcement_state(context, state_key)
    confirmation = translate(
        "sysadmin_panel",
        "announcement_sent",
        default="Announcement sent to {count} users.",
        count=sent,
    )
    if message is not None:
        await message.reply_text(confirmation)
        return
    if message_context:
        await context.bot.edit_message_text(confirmation, **message_context)


async def _sysadmin_announcement(
    query,
    context,
    translate: Translator,
    *,
    prefix: str = "sysadmin",
    state_key: str = "sysadmin_state",
    back_callback: str = "sysadmin:panel",
) -> None:
    state = _announcement_state(context, state_key)
    state["translator"] = translate
    _store_message_context(state, query)
    await _render_sysadmin_announcement_selector(
        context,
        translate,
        state,
        query=query,
        prefix=prefix,
        back_callback=back_callback,
    )


def _sysadmin_announcement_role_label(role: str, translate: Translator) -> str:
    default_label = next(
        (label for key, label in SYSADMIN_ANNOUNCEMENT_ROLES if key == role), role
    )
    return translate(
        "sysadmin_panel",
        f"announcement_role_{role}",
        default=default_label,
    )


def _sysadmin_announcement_roles_keyboard(
    translate: Translator,
    selected_roles: set[str],
    *,
    prefix: str = "sysadmin",
    back_callback: str = "sysadmin:panel",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for role, _ in SYSADMIN_ANNOUNCEMENT_ROLES:
        selected = role in selected_roles
        label = _sysadmin_announcement_role_label(role, translate)
        indicator = "✅" if selected else "⬜️"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{indicator} {label}",
                    callback_data=f"{prefix}:announcement:role:{role}",
                )
            ]
        )

    compose_label = translate(
        "sysadmin_panel",
        "announcement_compose",
        default="✏️ Compose announcement",
    )
    back_label = translate("general", "back", default="⬅️ Back")
    rows.append(
        [InlineKeyboardButton(text=compose_label, callback_data=f"{prefix}:announcement:compose")]
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def _sysadmin_announcement_role_summary(
    translate: Translator, selected_roles: set[str]
) -> str:
    labels = [
        _sysadmin_announcement_role_label(role, translate)
        for role, _ in SYSADMIN_ANNOUNCEMENT_ROLES
        if role in selected_roles
    ]
    return ", ".join(labels) if labels else translate("general", "none", default="None")


async def _render_sysadmin_announcement_selector(
    context,
    translate: Translator,
    state: Dict,
    *,
    query=None,
    prefix: str = "sysadmin",
    back_callback: str = "sysadmin:panel",
) -> None:
    selected_roles = _sysadmin_selected_roles(state)
    state["announcement_roles"] = list(selected_roles)
    prompt = translate(
        "sysadmin_panel",
        "announcement_recipient_prompt",
        default="Choose which roles should receive the announcement.",
    )
    summary = translate(
        "sysadmin_panel",
        "announcement_recipient_summary",
        default="Currently selected: {roles}.",
        roles=_sysadmin_announcement_role_summary(translate, selected_roles),
    )
    text = f"{prompt}\n\n{summary}" if summary else prompt
    markup = _sysadmin_announcement_roles_keyboard(
        translate, selected_roles, prefix=prefix, back_callback=back_callback
    )
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


async def _sysadmin_toggle_announcement_role(
    query,
    context,
    translate: Translator,
    role: str,
    *,
    prefix: str = "sysadmin",
    state_key: str = "sysadmin_state",
    back_callback: str = "sysadmin:panel",
) -> None:
    state = _announcement_state(context, state_key)
    selected_roles = _sysadmin_selected_roles(state)
    if role not in {name for name, _ in SYSADMIN_ANNOUNCEMENT_ROLES}:
        await query.answer()
        return
    if role in selected_roles:
        selected_roles.remove(role)
    else:
        selected_roles.add(role)
    state["announcement_roles"] = list(selected_roles)
    if not selected_roles:
        await query.answer(
            translate(
                "sysadmin_panel",
                "announcement_no_roles_selected",
                default="No roles selected. Announcements will not be sent until a role is chosen.",
            ),
            show_alert=True,
        )
    else:
        await query.answer()
    await _render_sysadmin_announcement_selector(
        context,
        translate,
        state,
        query=query,
        prefix=prefix,
        back_callback=back_callback,
    )


async def _sysadmin_prompt_announcement_input(
    query,
    context,
    translate: Translator,
    *,
    prefix: str = "sysadmin",
    state_key: str = "sysadmin_state",
    back_callback: str = "sysadmin:panel",
) -> None:
    state = _announcement_state(context, state_key)
    selected_roles = _sysadmin_selected_roles(state)
    if not selected_roles:
        await query.answer(
            translate(
                "sysadmin_panel",
                "announcement_no_roles_selected",
                default="No roles selected. Please choose at least one audience.",
            ),
            show_alert=True,
        )
        await _render_sysadmin_announcement_selector(
            context,
            translate,
            state,
            query=query,
            prefix=prefix,
            back_callback=back_callback,
        )
        return
    roles_summary = _sysadmin_announcement_role_summary(translate, selected_roles)
    header = translate(
        "sysadmin_panel",
        "announcement_prompt",
        default="Enter an announcement to send to: {roles}.",
        roles=roles_summary,
    )
    state.update(
        {
            "flow": f"{prefix}_announcement",
            "input_header": header,
            "input_back_callback": f"{prefix}:announcement",
            "input_cancel_callback": back_callback,
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin" if state_key == "admin_state" else "sysadmin",
            "handler": "announcement",
            "state_key": state_key,
        },
    )
    await _display_input_prompt(context, state, header, query=query)
