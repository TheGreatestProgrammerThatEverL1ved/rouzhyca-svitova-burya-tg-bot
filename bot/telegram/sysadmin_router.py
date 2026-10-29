"""Top-level callback routing for sysadmin-only workflows."""
from __future__ import annotations

from ..keyboards import SYSADMIN_GROUPS, sysadmin_group_keyboard
from .sysadmin_test_mode import active_mode_text
from ..config import BotConfig
from ..database import Database
from ..runtime_database import database_manager
from .admin_common import _clear_sysadmin_state, _sysadmin_state, _sysadmin_translator
from .admin_localization import _admin_i18n, _sysadmin_change_password
from .announcements import (
    _sysadmin_announcement,
    _sysadmin_prompt_announcement_input,
    _sysadmin_toggle_announcement_role,
)
from .auth import is_sysadmin
from .sysadmin_database import (
    _render_sysadmin_panel,
    _send_database_export,
    _sysadmin_confirm_database_delete,
    _sysadmin_delete_database,
    _sysadmin_prompt_database_upload,
)
from .sysadmin_logs import _send_application_logs, _send_recent_logs
from .sysadmin_roles import _export_environment_variables, _sysadmin_assign_roles
from .sysadmin_self_test import handle_self_test
from .sysadmin_test_mode import handle_test_mode


async def handle_sysadmin_actions(
    query, action: str, context, config: BotConfig, db: Database
) -> None:
    user_id = query.from_user.id
    translate = _sysadmin_translator(context, user_id)
    if not is_sysadmin(user_id, config, db):
        await query.edit_message_text(
            translate("admin_panel", "not_admin", default="You are not an administrator.")
        )
        return

    state = _sysadmin_state(context)
    state["translator"] = translate
    parts = action.split(":") if action else []
    command = parts[0] if parts else "panel"
    if command in {"test_mode", "showcase_mode"}:
        await handle_test_mode(query, parts[1:], context,
                               control_mode="showcase" if command == "showcase_mode" else "testing")
        return
    if command in {"panel", ""}:
        _clear_sysadmin_state(context)
        _sysadmin_state(context)["translator"] = translate
        await _render_sysadmin_panel(query, translate, db)
        return

    if command == "group":
        group = parts[1] if len(parts) == 2 else ""
        if group not in SYSADMIN_GROUPS:
            await query.answer(translate("admin_panel", "group_expired"), show_alert=True)
            return
        _clear_sysadmin_state(context)
        _sysadmin_state(context)["translator"] = translate
        await query.edit_message_text(
            translate("sysadmin_panel", "group_" + group) + "\n\n"
            + active_mode_text(translate, getattr(db, "database_mode", "normal")),
            reply_markup=sysadmin_group_keyboard(
                group, translate, registration_password_required=db.get_registration_password_required(),
                test_mode=getattr(db, "database_mode", "normal") == "testing",
                showcase_mode=getattr(db, "database_mode", "normal") == "showcase"),
        )
        return

    if command == "change_password":
        await _sysadmin_change_password(query, context)
        return

    if command == "password_required":
        if len(parts) > 1 and parts[1] == "toggle":
            current_value = db.get_registration_password_required()
            new_value = db.set_registration_password_required(not current_value)
            status_key = (
                "password_required_status_on" if new_value else "password_required_status_off"
            )
            status_label = translate(
                "sysadmin_panel",
                status_key,
                default="On" if new_value else "Off",
            )
            confirmation = translate(
                "sysadmin_panel",
                "password_required_confirmation",
                default="Registration password requirement is now {status}.",
                status=status_label,
            )
            await query.answer(confirmation, show_alert=True)
            await _render_sysadmin_panel(query, translate, db)
            return
        await _render_sysadmin_panel(query, translate, db)
        return

    if command == "self_test":
        await handle_self_test(query, parts[1:], context, db, translate)
        return

    if command == "i18n":
        await _admin_i18n(
            query,
            parts[1:],
            context,
            config,
            db,
            prefix="sysadmin",
            state_key="sysadmin_state",
            translator_factory=_sysadmin_translator,
            back_callback="sysadmin:panel",
        )
        return

    if command == "announcement":
        if len(parts) > 1:
            subcommand = parts[1]
            if subcommand == "role" and len(parts) > 2:
                await _sysadmin_toggle_announcement_role(
                    query, context, translate, parts[2]
                )
                return
            if subcommand == "compose":
                await _sysadmin_prompt_announcement_input(query, context, translate)
                return
        await _sysadmin_announcement(query, context, translate)
        return

    if command == "database":
        await _send_database_export(query, context, db, translate)
        return

    if command == "database_delete":
        if len(parts) > 1:
            confirmation = state.pop("database_delete_confirmation", None)
            manager = database_manager(context)
            generation = manager.generation if manager else None
            if (len(parts) != 3 or parts[1] != "confirm" or not confirmation
                    or confirmation["token"] != parts[2] or confirmation["database"] is not db
                    or confirmation["actor"] != user_id or confirmation["generation"] != generation):
                await query.answer(translate("test_mode", "expired"), show_alert=True)
                return
            try:
                await _sysadmin_delete_database(query, context, config, db, translate)
            except (OSError, ValueError):
                await query.edit_message_text(translate("test_mode", "failed"))
            return
        await _sysadmin_confirm_database_delete(query, context, db, translate)
        return

    if command == "database_upload":
        await _sysadmin_prompt_database_upload(query, context, translate)
        return

    if command == "env":
        await _export_environment_variables(query, context, translate, db)
        return

    if command == "logs":
        await _send_recent_logs(query, context, translate, db)
        return

    if command == "app_logs":
        await _send_application_logs(query, context, translate, db)
        return

    if command == "assign_roles":
        await _sysadmin_assign_roles(query, parts[1:], context, config, db)
        return
