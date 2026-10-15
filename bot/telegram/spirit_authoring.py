"""Shared Spirit picker for existing Decision, Resolution and Trigger drafts."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
from secrets import token_urlsafe

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..domain.decision_branches import normalize_player_branch_effects
from ..domain.effects import normalize_effects
from ..domain.structured_conditions import normalize_conditions
from .admin_common import _admin_state
from .spirit_selector import resolve, show


PREFIX = "admin:spirit_pick"


async def begin(query, context, db, *, target, operation, back):
    state = _admin_state(context)
    session = token_urlsafe(5)
    state["spirit_authoring"] = {"target": target, "operation": operation,
                                  "back": back, "session": session}
    await show(query, context, db, prefix=f"{PREFIX}:{session}", back=back)


def _append(state, target, operation, spirit_id):
    if operation in {"active", "inactive"}:
        item = {"spirit": {"id": spirit_id, "state": operation}}
        normalize_conditions([item])
    else:
        item = {"type": operation + "_spirit", "spirit_id": spirit_id}
        normalize_effects([item])
    kind = target[0]
    if kind == "decision_condition":
        state["pending_decision"].setdefault("conditions", []).append(item)
    elif kind == "decision_effect":
        state["pending_decision"].setdefault("effects", []).append(item)
    elif kind == "branch":
        options = state["pending_decision"]["player_branch"]["options"]
        option = next(value for value in options if value["id"] == target[1])
        option["effects"] = normalize_player_branch_effects(option.get("effects", []) + [item],
            allow_country_bindings=bool(state["pending_decision"].get("target_slots")))
    elif kind == "approval":
        stages = state["pending_decision"]["approval_stages"]
        stage = next(value for value in stages if value["id"] == target[1])
        path = target[2] + "_effects"
        stage[path] = normalize_player_branch_effects(stage.get(path, []) + [item],
            allow_country_bindings=bool(state["pending_decision"].get("target_slots")))
    elif kind == "trigger_condition":
        state["trigger_draft"].setdefault("conditions", []).append(item)
    elif kind == "trigger_effect":
        action = state["trigger_draft"]["action"]
        if action["kind"] != "effects":
            raise ValueError("Trigger effect action is no longer selected")
        action["effects"] = normalize_effects(action.get("effects", []) + [item])
    elif kind == "trigger_option":
        action = state["trigger_draft"]["action"]
        stages = action["stages"]
        stage = stages[target[1]]
        option = next(value for value in stage["options"] if value["id"] == target[2])
        option["effects"] = normalize_player_branch_effects(option.get("effects", []) + [item],
            allow_country_bindings=bool(action.get("target_slots")))
    else:
        raise ValueError("Spirit authoring target expired")


async def handle(query, params, context, db):
    state = _admin_state(context)
    selection = state.get("spirit_authoring")
    translate = state["translator"]
    if not isinstance(selection, dict):
        await query.answer(translate("spirits", "selection_expired"), show_alert=True)
        return
    if not params or params[0] != selection["session"]:
        await query.answer(translate("spirits", "selection_expired"), show_alert=True)
        return
    prefix = f"{PREFIX}:{selection['session']}"
    if len(params) == 3 and params[1] == "page" and params[2].isdigit():
        await show(query, context, db, prefix=prefix, back=selection["back"],
                   page=int(params[2]))
        return
    if len(params) != 3 or params[1] != "select":
        await query.answer(translate("spirits", "selection_expired"), show_alert=True)
        return
    spirit = resolve(context, db, prefix=prefix, token=params[2])
    if spirit is None:
        await query.answer(translate("spirits", "selection_expired"), show_alert=True)
        return
    try:
        _append(state, selection["target"], selection["operation"], spirit["id"])
    except (KeyError, ValueError, StopIteration, IndexError, TypeError):
        await query.answer(translate("spirits", "draft_expired"), show_alert=True)
        return
    state.pop("spirit_authoring", None)
    text = translate("spirits", "reference_added", name=escape(campaign_text(spirit["name"], translate)),
                     country=escape(campaign_text(spirit["country"], translate)), spirit_id=escape(spirit["id"]))
    await query.edit_message_text(text, parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup([[
                                      InlineKeyboardButton(
                                          translate("general", "back", default="⬅️ Back"),
                                          callback_data=selection["back"])
                                  ]]))
