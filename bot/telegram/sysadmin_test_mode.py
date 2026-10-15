"""Shared confirmed mode switches and independent pristine sandbox resets."""
from secrets import token_urlsafe

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..runtime_database import MODES, database_manager
from .admin_common import _sysadmin_state
from .common import get_translator
from .trades import reschedule_trade_timeouts


def active_mode_text(translate, mode):
    return translate("database_modes", "active", mode=translate("database_modes", mode))


def _sandbox_text(translate, control_mode, key, **kwargs):
    if control_mode == "testing":
        return translate("test_mode", key, **kwargs)
    return translate("showcase_mode", key, **kwargs)


async def show_test_mode(query, context, *, notice="", control_mode="testing", help=False):
    manager = database_manager(context)
    translate = get_translator(context, query.from_user.id)
    if manager is None:
        await query.edit_message_text(translate("test_mode", "unavailable"))
        return
    route = "test_mode" if control_mode == "testing" else "showcase_mode"
    text = active_mode_text(translate, manager.mode) + "\n\n"
    text += _sandbox_text(translate, control_mode, "status_on" if manager.mode == control_mode else "status_off")
    text += "\n\n" + _sandbox_text(translate, control_mode, "guidance")
    if help:
        text += "\n\n" + translate("database_modes", "help_text")
    if notice:
        text += "\n\n" + notice
    rows = [[Button(translate("database_modes", "switch_" + target),
                    callback_data=f"sysadmin:{route}:{target}")]
            for target in MODES if target != manager.mode]
    if manager.mode == control_mode:
        rows.append([Button(_sandbox_text(translate, control_mode, "reset"), callback_data=f"sysadmin:{route}:reset")])
    rows.extend([
        [Button(translate("database_modes", "export"), callback_data="sysadmin:database")],
        [Button(translate("database_modes", "help"), callback_data=f"sysadmin:{route}:help")],
        [Button(translate("test_mode", "back"), callback_data="sysadmin:panel")],
    ])
    await query.edit_message_text(text, reply_markup=Markup(rows), parse_mode=ParseMode.HTML)


async def handle_test_mode(query, params, context, *, control_mode="testing"):
    manager = database_manager(context)
    translate = get_translator(context, query.from_user.id)
    async def show(**kwargs):
        await show_test_mode(query, context, control_mode=control_mode, **kwargs)
    if manager is None:
        await show()
        return
    route = "test_mode" if control_mode == "testing" else "showcase_mode"
    action = params[0] if params else "home"
    state = _sysadmin_state(context)
    if action in {"home", "help"}:
        state.pop("database_mode_confirmation", None)
        await show(help=action == "help")
        return
    if action in {*MODES, "reset"} and len(params) == 1:
        if (action == "reset" and manager.mode != control_mode) or action == manager.mode:
            await show(notice=translate("test_mode", "expired"))
            return
        token = token_urlsafe(12)
        state["database_mode_confirmation"] = {
            "token": token, "action": action, "generation": manager.generation,
            "actor": query.from_user.id, "control_mode": control_mode,
        }
        if action == "reset":
            prompt = _sandbox_text(translate, control_mode, "confirm_reset")
        elif action == "showcase":
            prompt = translate("showcase_mode", "confirm_showcase")
        else:
            prompt = translate("test_mode", "confirm_" + action)
        await query.edit_message_text(
            prompt,
            reply_markup=Markup([
                [Button(translate("test_mode", "confirm"), callback_data=f"sysadmin:{route}:confirm:{token}")],
                [Button(translate("test_mode", "cancel"), callback_data=f"sysadmin:{route}")],
            ]), parse_mode=ParseMode.HTML,
        )
        return
    confirmation = state.pop("database_mode_confirmation", None)
    if action != "confirm" or len(params) != 2 or not confirmation or (
            confirmation["token"] != params[1] or confirmation["generation"] != manager.generation
            or confirmation["actor"] != query.from_user.id
            or confirmation["control_mode"] != control_mode):
        await show(notice=translate("test_mode", "expired"))
        return
    try:
        if confirmation["action"] == "reset":
            backup = manager.reset_sandbox(context.application, mode=control_mode,
                                           actor_user_id=query.from_user.id)
            notice_key = "reset_done"
        else:
            manager.switch(context.application, mode=confirmation["action"], actor_user_id=query.from_user.id)
            backup = None
            notice_key = "switched"
        manager.refresh_session(context)
        reschedule_trade_timeouts(context)
    except (OSError, ValueError):
        await show(notice=translate("test_mode", "failed"))
        return
    translate = get_translator(context, query.from_user.id)
    notice = (_sandbox_text(translate, control_mode, "reset_done", backup=backup.name)
              if notice_key == "reset_done" else translate("test_mode", "switched"))
    await show(notice=notice)
