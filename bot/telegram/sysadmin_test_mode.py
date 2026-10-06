"""Confirmed SysAdmin switching and pristine Testing-only reset."""
from secrets import token_urlsafe

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..runtime_database import database_manager
from .admin_common import _sysadmin_state
from .common import get_translator
from .trades import reschedule_trade_timeouts


async def show_test_mode(query, context, *, notice=""):
    manager = database_manager(context)
    translate = get_translator(context, query.from_user.id)
    if manager is None:
        await query.edit_message_text(translate("test_mode", "unavailable"))
        return
    testing = manager.is_testing
    text = translate("test_mode", "status_on" if testing else "status_off") + "\n\n" + translate("test_mode", "guidance")
    if notice:
        text += "\n\n" + notice
    rows = [[Button(translate("test_mode", "switch_normal" if testing else "switch_testing"),
                    callback_data="sysadmin:test_mode:normal" if testing else "sysadmin:test_mode:testing")]]
    if testing:
        rows.extend([
            [Button(translate("test_mode", "reset"), callback_data="sysadmin:test_mode:reset")],
            [Button(translate("test_mode", "export"), callback_data="sysadmin:database")],
        ])
    rows.append([Button(translate("test_mode", "back"), callback_data="sysadmin:panel")])
    markup = Markup(rows)
    await query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)


async def handle_test_mode(query, params, context):
    manager = database_manager(context)
    translate = get_translator(context, query.from_user.id)
    if manager is None:
        await show_test_mode(query, context)
        return
    action = params[0] if params else "home"
    state = _sysadmin_state(context)
    if action == "home":
        state.pop("test_mode_confirmation", None)
        await show_test_mode(query, context)
        return
    if action in {"testing", "normal", "reset"}:
        if (action == "reset" and not manager.is_testing) or (
                action != "reset" and (action == "testing") == manager.is_testing):
            await show_test_mode(query, context, notice=translate("test_mode", "expired"))
            return
        token = token_urlsafe(12)
        state["test_mode_confirmation"] = {
            "token": token, "action": action, "generation": manager.generation,
            "actor": query.from_user.id,
        }
        await query.edit_message_text(
            translate("test_mode", "confirm_" + action),
            reply_markup=Markup([
                [Button(translate("test_mode", "confirm"), callback_data="sysadmin:test_mode:confirm:" + token)],
                [Button(translate("test_mode", "cancel"), callback_data="sysadmin:test_mode")],
            ]), parse_mode=ParseMode.HTML,
        )
        return
    confirmation = state.pop("test_mode_confirmation", None)
    if action != "confirm" or len(params) != 2 or not confirmation or (
            confirmation["token"] != params[1] or confirmation["generation"] != manager.generation
            or confirmation["actor"] != query.from_user.id):
        await show_test_mode(query, context, notice=translate("test_mode", "expired"))
        return
    try:
        if confirmation["action"] == "reset":
            backup = manager.reset_testing(context.application, actor_user_id=query.from_user.id)
            notice_key = "reset_done"
        else:
            manager.switch(context.application, testing=confirmation["action"] == "testing",
                           actor_user_id=query.from_user.id)
            backup = None
            notice_key = "switched"
        manager.refresh_session(context)
        reschedule_trade_timeouts(context)
    except (OSError, ValueError):
        await show_test_mode(query, context, notice=translate("test_mode", "failed"))
        return
    translate = get_translator(context, query.from_user.id)
    await show_test_mode(query, context, notice=translate("test_mode", notice_key,
                                                        backup=backup.name if backup else ""))
