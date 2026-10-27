"""Admin editor for next-move player-choice options."""
from __future__ import annotations

from html import escape
from typing import Mapping
from uuid import uuid4

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from .admin_common import (_admin_state, _clear_awaiting_input,
                           _display_input_prompt, _store_message_context)
from .admin_help import validation_text
from .admin_primitives import parse_branch_effects, parse_conditions, spirit_names
from .branch_presentation import branch_summary
from .common import _set_awaiting_input
from .admin_decision_editor import editor_back, editor_cancel
from .admin_decision_bound_effects import start as start_bound_effect
from .spirit_authoring import begin as begin_spirit_authoring


def _draft_options(pending) -> list[dict]:
    branch = pending.get("player_branch")
    if not isinstance(branch, Mapping) or not isinstance(branch.get("options"), list):
        return []
    return [option for option in branch["options"]
            if isinstance(option, dict) and isinstance(option.get("id"), str)
            and 1 <= len(option["id"]) <= 12 and option["id"].isascii()
            and option["id"].isalnum()
            and isinstance(option.get("label"), Mapping)
            and all(isinstance(option["label"].get(language), str)
                    for language in ("en", "uk"))]


async def _render_control_decision_branch(context, state, db, *, query=None, user_message=None) -> None:
    translate = state["translator"]
    pending = state["pending_decision"]
    options = _draft_options(pending)
    user_id = (query.from_user.id if query is not None else
               user_message.from_user.id if user_message is not None else 0)
    language = db.get_player_language(user_id)
    lines = [translate("resolution", "editor_heading",
                       default="<b>Next-move player choice</b>"),
             translate("resolution", "editor_timing",
                       default="The Decision is consumed when this move closes. One current controller chooses in the next move. Branch gains and costs apply only then.")]
    summary = branch_summary(pending.get("player_branch"), language, translate,
                             allow_country_bindings=bool(pending.get("target_slots")),
                             spirit_names=spirit_names(db.snapshot()))
    lines.extend(["", summary or translate("resolution", "editor_empty",
                                            default="No branch options configured.")])
    rows = [[InlineKeyboardButton(
        text=f"✏️ {option['label'].get(language) or option['label']['en']}",
        callback_data=f"admin:control_decisions:branch:edit:{option['id']}")]
        for option in options]
    if pending.get("target_slots"):
        for option in options:
            rows.append([InlineKeyboardButton(
                text=translate("resolution", "add_bound_to_option", default="➕ Bound effect for {name}",
                               name=option["label"].get(language) or option["label"]["en"]),
                callback_data=f"admin:control_decisions:branch:bind:{option['id']}")])
    for option in options:
        rows.append([InlineKeyboardButton(
            text=f"{translate('triggers', 'edit_conditions')} · {option['label'].get(language) or option['label']['en']}",
            callback_data=f"admin:control_decisions:branch:conditions:{option['id']}")])
        rows.append([InlineKeyboardButton(
            translate("spirits", "effect_activate"),
            callback_data=f"admin:control_decisions:branch:sp:{option['id']}:activate"),
            InlineKeyboardButton(
            translate("spirits", "effect_deactivate"),
            callback_data=f"admin:control_decisions:branch:sp:{option['id']}:deactivate")])
    branch = pending.get("player_branch")
    editable_options = (branch is None or
                        isinstance(branch, Mapping) and isinstance(branch.get("options"), list)
                        and len(branch["options"]) == len(options))
    if editable_options and len(options) < 8:
        rows.append([InlineKeyboardButton(
            text=translate("resolution", "add_option", default="➕ Add option"),
            callback_data="admin:control_decisions:branch:add")])
    for option in options:
        rows.append([InlineKeyboardButton(
            text=f"🗑️ {option['label'].get(language) or option['label']['en']}",
            callback_data=f"admin:control_decisions:branch:remove:{option['id']}")])
    rows.append([InlineKeyboardButton(
        text=translate("resolution", "remove_branch", default="🗑️ Remove entire choice"),
        callback_data="admin:control_decisions:branch:clear")])
    rows.append([InlineKeyboardButton(
        text=translate("admin_help", "button", default="❓ Help"),
        callback_data="admin:control_decisions:help:branch"),
        InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"),
                             callback_data=editor_back(state))])
    from .option_editor import controls
    if editable_options and options:
        rows.extend(controls(context, db, pending, pending["player_branch"]["options"], "branch"))
    markup = InlineKeyboardMarkup(rows)
    from .condition_editor import bounded_page
    text, markup = bounded_page(context, state, "\n".join(lines), markup)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML,
                                      reply_markup=markup)
    elif state.get("message_context"):
        destination = state["message_context"]
        await context.bot.edit_message_text(chat_id=destination["chat_id"],
                                            message_id=destination["message_id"],
                                            text=text, parse_mode=ParseMode.HTML,
                                            reply_markup=markup)
    elif user_message is not None:
        message = await user_message.reply_text(text,
                                                parse_mode=ParseMode.HTML, reply_markup=markup)
        state["message_context"] = {"chat_id": message.chat_id,
                                    "message_id": message.message_id}


async def _handle_control_decision_branch(query, params, context, db, state) -> None:
    translate = state["translator"]
    pending = state.get("pending_decision")
    if not isinstance(pending, dict):
        await query.answer(translate("control_decisions", "country_missing",
                                     default="Decision editor expired."), show_alert=True)
        return
    action = params[0] if params else "list"
    options = _draft_options(pending)
    if action == "sp" and len(params) == 3 and params[2] in {"activate", "deactivate"}:
        if not any(option["id"] == params[1] for option in options):
            await query.answer(translate("resolution", "stale_option", default="Option no longer exists."), show_alert=True)
            return
        await begin_spirit_authoring(query, context, db, target=("branch", params[1]),
                                     operation=params[2],
                                     back="admin:control_decisions:branch:list")
        return
    if action == "clear":
        pending["player_branch"] = None
        state.pop("branch_option_id", None)
    elif action == "add":
        if pending.get("resolution_effects") is not None:
            await query.answer(translate("resolution", "clear_standalone_effects",
                                         default="Clear standalone delayed effects before adding branch options."),
                               show_alert=True)
            return
        branch = pending.get("player_branch")
        if branch is not None and (
            not isinstance(branch, Mapping) or not isinstance(branch.get("options"), list)
            or len(branch["options"]) != len(options)
        ):
            await query.answer(translate("resolution", "invalid_branch_edit",
                                         default="Remove the invalid choice before adding options."),
                               show_alert=True)
            return
        if len(options) >= 8:
            await query.answer(translate("resolution", "too_many_options",
                                         default="At most eight choices are supported."), show_alert=True)
            return
        state["branch_option_id"] = uuid4().hex[:8]
        header = translate("resolution", "name_prompt",
                           default="Enter option name as EN | UK (each up to 120 characters).")
        state.update(input_header=header,
                     input_back_callback="admin:control_decisions:branch:list",
                     input_cancel_callback=editor_cancel(state))
        _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_branch_name",
                                      "input_type": "string"})
        await _display_input_prompt(context, state, header, query=query)
        return
    elif action in {"edit", "remove", "conditions", "label", "effects"} and len(params) > 1:
        option_id = params[1]
        option = next((item for item in options if item["id"] == option_id), None)
        if option is None:
            await query.answer(translate("resolution", "stale_option",
                                         default="Option no longer exists."), show_alert=True)
            return
        if action == "effects":
            state["branch_option_id"] = option_id
            await _prompt_effects(context, state, query=query)
            return
        if action == "label":
            from .option_editor import capture
            capture(context, db, pending, pending["player_branch"]["options"], "branch")
            state["branch_option_id"] = option_id
            header = translate("resolution", "name_prompt")
            state.update(input_header=header, input_back_callback="admin:control_decisions:branch:list",
                         input_cancel_callback=editor_cancel(state))
            _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_branch_label", "input_type": "string"})
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "conditions":
            state["branch_option_id"] = option_id
            header = translate("triggers", "prompt_conditions")
            state.update(input_header=header,
                         input_back_callback="admin:control_decisions:branch:list",
                         input_cancel_callback=editor_cancel(state))
            _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_branch_conditions",
                                          "input_type": "string"})
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "remove":
            branch_options = pending["player_branch"]["options"]
            branch_options.remove(option)
            if not branch_options:
                pending["player_branch"] = None
        else:
            state["branch_option_id"] = option_id
            label = option["label"]
            header = translate("resolution", "name_edit_prompt",
                               default="Enter option name as EN | UK. Current: {en} | {uk}",
                               en=escape(label["en"]), uk=escape(label["uk"]))
            state.update(input_header=header,
                         input_back_callback="admin:control_decisions:branch:list",
                         input_cancel_callback=editor_cancel(state))
            _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_branch_name",
                                          "input_type": "string"})
            await _display_input_prompt(context, state, header, query=query)
            return
    elif action == "bind" and len(params) == 2:
        if not any(option["id"] == params[1] for option in options):
            await query.answer(translate("resolution", "stale_option", default="Option no longer exists."),
                               show_alert=True)
            return
        await start_bound_effect(context, state, db, query, kind="branch", key=params[1],
                                 back="admin:control_decisions:branch:list")
        return
    await _render_control_decision_branch(context, state, db, query=query)


async def _apply_control_decision_branch_name(context, db, value, user_message=None, *, label_only=False) -> None:
    state = _admin_state(context)
    translate = state["translator"]
    parts = [part.strip() for part in value.split("|", 1)]
    if len(parts) != 2 or any(not part or len(part) > 120 for part in parts):
        await user_message.reply_text(translate("resolution", "invalid_name",
                                                default="Enter both EN and UK names as EN | UK (up to 120 characters each)."))
        return
    pending = state["pending_decision"]
    if label_only and not any(o["id"] == state.get("branch_option_id") for o in _draft_options(pending)):
        _clear_awaiting_input(context)
        return
    if pending.get("player_branch") is None:
        pending["player_branch"] = {"options": []}
    options = pending["player_branch"]["options"]
    option_id = state["branch_option_id"]
    option = next((item for item in options if item["id"] == option_id), None)
    if option is None:
        option = {"id": option_id, "label": {}, "effects": []}
        options.append(option)
    option["label"] = {"en": parts[0], "uk": parts[1]}
    if label_only:
        state.pop("branch_option_id", None)
        _clear_awaiting_input(context)
        await _render_control_decision_branch(context, state, db, user_message=user_message)
        return
    await _prompt_effects(context, state)


async def _apply_control_decision_branch_label(context, db, value, user_message=None):
    from .option_editor import live
    state = _admin_state(context)
    if not live(context, db):
        _clear_awaiting_input(context)
        await user_message.reply_text(state["translator"]("effect_editor", "stale"))
        return
    await _apply_control_decision_branch_name(context, db, value, user_message, label_only=True)


async def _prompt_effects(context, state, query=None):
    pending, translate = state["pending_decision"], state["translator"]
    header = translate("resolution", "effects_prompt_bindings" if pending.get("target_slots") else "effects_prompt",
                       default="Enter delayed typed effects, one per line, or effects: JSON. Declared country target bindings are available when slots exist; runtime resource selection is unavailable.")
    state.update(input_header=header, input_back_callback="admin:control_decisions:branch:list",
                 input_cancel_callback=editor_cancel(state))
    _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_branch_effects",
                                  "input_type": "string"})
    await _display_input_prompt(context, state, header, query=query)


async def _apply_control_decision_branch_effects(context, db, value, user_message=None) -> None:
    state = _admin_state(context)
    try:
        effects = parse_branch_effects(value, allow_country_bindings=bool(
            state["pending_decision"].get("target_slots")))
    except ValueError:
        await user_message.reply_text(escape(validation_text(state["translator"], "effects")), parse_mode=ParseMode.HTML)
        return
    options = state["pending_decision"]["player_branch"]["options"]
    option = next((item for item in options if item["id"] == state["branch_option_id"]), None)
    if option is None:
        _clear_awaiting_input(context)
        return
    option["effects"] = effects
    state.pop("branch_option_id", None)
    _clear_awaiting_input(context)
    await _render_control_decision_branch(context, state, db, user_message=user_message)


async def _apply_control_decision_branch_conditions(context, db, value, user_message=None) -> None:
    state = _admin_state(context)
    try:
        conditions = parse_conditions(value)
    except ValueError:
        await user_message.reply_text(escape(validation_text(state["translator"], "conditions")), parse_mode=ParseMode.HTML)
        return
    option = next((item for item in _draft_options(state["pending_decision"])
                   if item["id"] == state.get("branch_option_id")), None)
    if option is not None:
        option["conditions"] = conditions
    state.pop("branch_option_id", None)
    _clear_awaiting_input(context)
    await _render_control_decision_branch(context, state, db, user_message=user_message)
