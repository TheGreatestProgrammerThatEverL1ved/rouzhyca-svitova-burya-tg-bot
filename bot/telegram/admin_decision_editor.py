"""Overview and navigation for an existing Decision's atomic edit draft."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from .admin_common import _clear_awaiting_input, _store_message_context


def editor_back(state) -> str:
    return ("admin:control_decisions:edit_menu" if state.get("decision_edit")
            else "admin:control_decisions:changes:editor")


def editor_cancel(state) -> str:
    return ("admin:control_decisions:discard" if state.get("decision_edit")
            else "admin:panel:back")


async def render_editor(context, state, *, query=None) -> None:
    pending = state["pending_decision"]
    translate = state["translator"]
    tr = lambda key, **kwargs: translate("control_decisions", key, **kwargs)
    _clear_awaiting_input(context)
    state["stage"] = "edit_menu"
    status = tr("status_enabled" if pending.get("enabled", True) else "status_disabled")
    uses = pending.get("max_uses", 1)
    uses_text = tr("uses_unlimited") if uses == 0 else str(uses)
    changes = sum(len(pending.get(key) or {}) for key in (
        "resource_changes", "global_changes", "country_resource_changes", "effects"))
    branches = len((pending.get("player_branch") or {}).get("options", []))
    text = tr("edit_overview", country=escape(campaign_text(state["country"], translate)[:100]),
              number=pending["number"], name=escape(campaign_text(str(pending.get("name", "")), translate)[:100]),
              description=escape(campaign_text(str(pending.get("description", "")), translate)[:300]),
              status=escape(status), uses=escape(uses_text), changes=changes,
              conditions=len(pending.get("conditions") or []), branches=branches,
              approvals=len(pending.get("approval_stages") or []),
              targets=len(pending.get("target_slots") or []),
              delayed=len(pending.get("resolution_effects") or []))
    manual = pending.get("manual_action", {})
    if manual:
        text += "\n\n" + escape(translate("campaign_display", "manual_heading")) + "\n" + "\n".join(f"{lang.upper()}: {escape(manual[lang][:300])}" for lang in ("uk", "en"))
    def button(label, action):
        return InlineKeyboardButton(label, callback_data=f"admin:control_decisions:{action}")
    rows = [
        [button(tr("edit_name"), "field:name"), button(tr("edit_description"), "field:description")],
        [button(tr("edit_uses"), "field:uses"), button(tr("disable_button" if pending.get("enabled", True) else "enable_button"), "field:enabled")],
        [button(translate("campaign_display", "edit_manual"), "field:manual_action")],
        [button(tr("edit_changes"), "changes:editor")],
        [button(tr("branch_button"), "branch:list")],
        [button(translate("resolution", "approval_editor_button"), "approval:list")],
        [button(translate("resolution", "slots_editor_button"), "slots:list")],
        [button(tr("edit_save"), "save"), button(translate("admin_help", "button"), "help:edit_menu")],
        [button(tr("edit_discard"), "discard")],
    ]
    markup = InlineKeyboardMarkup(rows)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    elif state.get("message_context"):
        destination = state["message_context"]
        await context.bot.edit_message_text(chat_id=destination["chat_id"],
                                            message_id=destination["message_id"], text=text,
                                            parse_mode=ParseMode.HTML, reply_markup=markup)
