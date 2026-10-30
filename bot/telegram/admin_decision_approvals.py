"""Bounded approval authoring inside the Control Decision draft."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from copy import deepcopy
from html import escape
from uuid import uuid4

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..domain.decision_approvals import normalize_approval_stages
from .admin_common import (_clear_awaiting_input, _display_input_prompt,
                           _store_message_context)
from .admin_help import validation_text
from .admin_primitives import parse_branch_effects, spirit_names
from .target_selectors import keyboard as selector_keyboard, resolve as resolve_selector
from .approval_presentation import approval_summary
from .common import _set_awaiting_input
from .admin_decision_editor import editor_back, editor_cancel
from .admin_decision_bound_effects import start as start_bound_effect
from .spirit_authoring import begin as begin_spirit_authoring


async def _show_country_selector(query, db, page, translate, selected=None):
    countries = db.snapshot().get("countries", {})
    prefix = "admin:control_decisions:approval:country"
    markup = selector_keyboard(
        list(countries), page=page, prefix=prefix,
        back="admin:control_decisions:approval:list",
        selected=[selected] if selected else [],
        labels={key: f"{item.get('flag', '🏳️')} {campaign_text(item.get('name', key), translate)}"
                for key, item in countries.items()})
    await query.edit_message_text(translate("resolution", "target_prompt",
                                            default="Select the approving country:"),
                                  parse_mode=ParseMode.HTML, reply_markup=markup)


async def render_editor(context, state, db, *, query=None, user_message=None):
    translate = state["translator"]
    pending = state["pending_decision"]
    raw = pending.get("approval_stages")
    try:
        stages = normalize_approval_stages(raw, allow_country_bindings=bool(pending.get("target_slots"))) if raw is not None else []
        valid = True
    except (TypeError, ValueError):
        stages, valid = [], False
    lines = [translate("resolution", "approval_editor_heading", default="<b>Ordered approvals</b>"),
             approval_summary(raw, translate, allow_country_bindings=bool(pending.get("target_slots")),
                              spirit_names=spirit_names(db.snapshot())) or translate("resolution", "approval_empty", default="No approvals configured.")]
    rows = []
    if valid:
        for index, stage in enumerate(stages):
            target = stage.get("country", translate("resolution", "sysadmin", default="SysAdmin"))
            rows.append([InlineKeyboardButton(text=translate("resolution", "edit_accept", default="✅ {stage} Accept effects", stage=index + 1),
                                              callback_data=f"admin:control_decisions:approval:effects:{stage['id']}:accept"),
                         InlineKeyboardButton(text=translate("resolution", "edit_decline", default="❌ {stage} Decline effects", stage=index + 1),
                                              callback_data=f"admin:control_decisions:approval:effects:{stage['id']}:decline")])
            for path in ("accept", "decline"):
                rows.append([InlineKeyboardButton(
                    text=translate("spirits", "effect_activate"),
                    callback_data=f"admin:control_decisions:approval:sp:{stage['id']}:{path}:activate"),
                    InlineKeyboardButton(
                    text=translate("spirits", "effect_deactivate"),
                    callback_data=f"admin:control_decisions:approval:sp:{stage['id']}:{path}:deactivate")])
            if pending.get("target_slots"):
                rows.append([InlineKeyboardButton(
                    text=translate("resolution", "add_bound_accept", default="➕ Bound Accept effect"),
                    callback_data=f"admin:control_decisions:approval:bind:{stage['id']}:accept"),
                    InlineKeyboardButton(
                    text=translate("resolution", "add_bound_decline", default="➕ Bound Decline effect"),
                    callback_data=f"admin:control_decisions:approval:bind:{stage['id']}:decline")])
            controls = []
            if stage["kind"] == "country_approval":
                controls.append(InlineKeyboardButton(text=translate("resolution", "edit_target", default="🏳️ Target"),
                    callback_data=f"admin:control_decisions:approval:target:{stage['id']}"))
            if index:
                controls.append(InlineKeyboardButton(text="⬆️", callback_data=f"admin:control_decisions:approval:up:{stage['id']}"))
            if index + 1 < len(stages):
                controls.append(InlineKeyboardButton(text="⬇️", callback_data=f"admin:control_decisions:approval:down:{stage['id']}"))
            controls.append(InlineKeyboardButton(text="🗑️", callback_data=f"admin:control_decisions:approval:remove:{stage['id']}"))
            rows.append(controls)
        if len(stages) < 8:
            rows.append([InlineKeyboardButton(text=translate("resolution", "add_country_approval", default="➕ Country Approval"),
                          callback_data="admin:control_decisions:approval:addcountry"),
                         InlineKeyboardButton(text=translate("resolution", "add_admin_approval", default="➕ Admin Approval"),
                          callback_data="admin:control_decisions:approval:addadmin")])
    rows.append([InlineKeyboardButton(text=translate("resolution", "clear_approvals", default="🗑️ Clear approvals"),
                                      callback_data="admin:control_decisions:approval:clear")])
    rows.append([InlineKeyboardButton(text=translate("admin_help", "button", default="❓ Help"),
                                      callback_data="admin:control_decisions:help:approval"),
                 InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"),
                                      callback_data=editor_back(state))])
    markup = InlineKeyboardMarkup(rows)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text("\n".join(lines), parse_mode=ParseMode.HTML, reply_markup=markup)
    elif state.get("message_context"):
        dest = state["message_context"]
        await context.bot.edit_message_text(chat_id=dest["chat_id"], message_id=dest["message_id"],
                                            text="\n".join(lines), parse_mode=ParseMode.HTML,
                                            reply_markup=markup)
    elif user_message is not None:
        message = await user_message.reply_text("\n".join(lines), parse_mode=ParseMode.HTML,
                                                reply_markup=markup)
        state["message_context"] = {"chat_id": message.chat_id, "message_id": message.message_id}


async def handle_editor(query, params, context, db, state):
    translate = state["translator"]
    pending = state.get("pending_decision")
    if not isinstance(pending, dict):
        await query.answer(translate("control_decisions", "country_missing", default="Decision editor expired."), show_alert=True)
        return
    action = params[0] if params else "list"
    raw = pending.get("approval_stages")
    try:
        stages = normalize_approval_stages(raw, allow_country_bindings=bool(pending.get("target_slots"))) if raw is not None else []
    except (TypeError, ValueError):
        stages = None
    if (action == "sp" and len(params) == 4
            and params[2] in {"accept", "decline"}
            and params[3] in {"activate", "deactivate"}):
        if stages is None or not any(stage["id"] == params[1] for stage in stages):
            await query.answer(translate("resolution", "stale_option", default="Stage no longer exists."), show_alert=True)
            return
        await begin_spirit_authoring(query, context, db,
                                     target=("approval", params[1], params[2]),
                                     operation=params[3],
                                     back="admin:control_decisions:approval:list")
        return
    if action == "clear":
        pending["approval_stages"] = None
        state.pop("approval_target_id", None)
        state.pop("approval_target_new", None)
        state.pop("approval_effect_target", None)
    elif action in {"addcountry", "addadmin"}:
        if stages is None or len(stages) >= 8:
            await query.answer(translate("resolution", "invalid_approval_edit", default="Clear the invalid or full approval list first."), show_alert=True)
            return
        stage_id = uuid4().hex[:8]
        if action == "addcountry":
            state["approval_target_id"] = stage_id
            state["approval_target_new"] = True
            await _show_country_selector(query, db, 0, translate)
            return
        stages.append({"id": stage_id, "kind": "admin_approval", "accept_effects": [], "decline_effects": []})
        pending["approval_stages"] = stages
    elif action in {"target", "remove", "up", "down", "effects", "bind"} and len(params) > 1:
        if stages is None:
            await query.answer(translate("resolution", "invalid_approval_edit", default="Clear the invalid approval list first."), show_alert=True)
            return
        index = next((i for i, stage in enumerate(stages) if stage["id"] == params[1]), None)
        if index is None:
            await query.answer(translate("resolution", "stale_option", default="Stage no longer exists."), show_alert=True)
            return
        if action == "target" and stages[index]["kind"] == "country_approval":
            state["approval_target_id"] = params[1]
            state["approval_target_new"] = False
            await _show_country_selector(query, db, 0, translate, selected=stages[index]["country"])
            return
        if action == "remove":
            stages.pop(index)
            pending["approval_stages"] = stages or None
        elif action == "up" and index:
            stages[index - 1], stages[index] = stages[index], stages[index - 1]
            pending["approval_stages"] = stages
        elif action == "down" and index + 1 < len(stages):
            stages[index + 1], stages[index] = stages[index], stages[index + 1]
            pending["approval_stages"] = stages
        elif action == "effects" and len(params) == 3 and params[2] in {"accept", "decline"}:
            state["approval_effect_target"] = (params[1], params[2])
            header = translate("resolution", "approval_effect_prompt_bindings" if pending.get("target_slots") else "approval_effect_prompt",
                               default="Enter {path} typed effects, one per line, or none. Declared country target bindings are available when slots exist.", path=params[2])
            state.update(input_header=header, input_back_callback="admin:control_decisions:approval:list",
                         input_cancel_callback=editor_cancel(state))
            _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_approval_effects",
                                          "input_type": "string"})
            await _display_input_prompt(context, state, header, query=query)
            return
        elif action == "bind" and len(params) == 3 and params[2] in {"accept", "decline"}:
            await start_bound_effect(context, state, db, query, kind="approval", key=params[1],
                                     path=params[2], back="admin:control_decisions:approval:list")
            return
    elif action == "country" and len(params) > 1:
        subaction = params[1]
        if subaction == "p" and len(params) == 3 and params[2].isdigit():
            await _show_country_selector(query, db, int(params[2]), translate)
            return
        if subaction == "s" and len(params) == 3 and stages is not None:
            country = resolve_selector(db.snapshot().get("countries", {}), params[2])
            if country not in db.snapshot().get("countries", {}):
                await query.answer(translate("resolution", "stale_option", default="Country no longer exists."), show_alert=True)
                return
            stage_id = state.get("approval_target_id")
            creating = state.get("approval_target_new") is True
            stage = next((stage for stage in stages if stage["id"] == stage_id), None)
            if not isinstance(stage_id, str) or (creating and (stage is not None or len(stages) >= 8)) or (
                    not creating and (stage is None or stage["kind"] != "country_approval")):
                await query.answer(translate("resolution", "stale_option", default="Stage no longer exists."), show_alert=True)
                return
            state.pop("approval_target_id", None)
            state.pop("approval_target_new", None)
            if creating:
                stages.append({"id": stage_id, "kind": "country_approval",
                               "country": country, "accept_effects": [], "decline_effects": []})
            else:
                stage["country"] = country
            pending["approval_stages"] = stages
    await render_editor(context, state, db, query=query)


async def apply_effects(context, db, value, user_message):
    state = context.user_data.get("admin_state", {})
    target = state.get("approval_effect_target")
    stages = (state.get("pending_decision") or {}).get("approval_stages")
    if not target or not isinstance(stages, list):
        _clear_awaiting_input(context)
        return
    candidate = deepcopy(stages)
    stage = next((item for item in candidate if item.get("id") == target[0]), None)
    if stage is None:
        _clear_awaiting_input(context)
        return
    try:
        allow_bindings = bool(state["pending_decision"].get("target_slots"))
        stage[f"{target[1]}_effects"] = parse_branch_effects(
            value, allow_country_bindings=allow_bindings)
        normalize_approval_stages(candidate, allow_country_bindings=allow_bindings)
    except ValueError:
        await user_message.reply_text(escape(validation_text(state["translator"], "effects")), parse_mode=ParseMode.HTML)
        return
    state["pending_decision"]["approval_stages"] = candidate
    state.pop("approval_effect_target", None)
    _clear_awaiting_input(context)
    await render_editor(context, state, db, user_message=user_message)
