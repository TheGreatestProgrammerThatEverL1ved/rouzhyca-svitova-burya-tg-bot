"""Bounded Admin authoring for next-move country target slots."""
from __future__ import annotations

from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..domain.target_slots import normalize_target_slots
from .admin_common import _clear_awaiting_input, _display_input_prompt, _store_message_context
from .admin_help import validation_text
from .admin_primitives import parse_branch_effects, render_effects_html, spirit_names
from .common import _set_awaiting_input
from .admin_decision_editor import editor_back, editor_cancel
from .admin_decision_bound_effects import start as start_bound_effect
from .target_presentation import guidance, role_title


def _next_names(slots, count):
    existing = {name for slot in slots for name in slot["bindings"]}
    names = []
    index = 1
    while len(names) < count:
        name = f"t{index}"
        if name not in existing:
            names.append(name)
        index += 1
    return names


def slot_summary(raw, translate):
    if raw is None:
        return ""
    try:
        slots = normalize_target_slots(raw)
    except (TypeError, ValueError):
        return translate("resolution", "invalid_slots",
                         default="Invalid target slots. Clear them to repair this definition.")
    return translate("resolution", "slots_list_summary", default="Next-move targets: {slots}",
                     slots="; ".join(f"{escape(role_title(slots, slot, translate))} ({slot['min']}–{slot['max']})"
                                     for slot in slots))


async def render_editor(context, state, db, *, query=None, user_message=None):
    pending = state["pending_decision"]
    translate = state["translator"]
    slots = pending.get("target_slots")
    try:
        normalized = normalize_target_slots(slots) if slots is not None else []
        valid = True
    except ValueError:
        normalized, valid = [], False
    lines = [translate("resolution", "slots_heading", default="<b>Next-move target slots</b>"),
             translate("resolution", "slots_explain", default="The player selects countries in the Resolution. Bind effects to declared country names such as t1.")]
    rows = []
    if valid:
        for index, slot in enumerate(normalized):
            lines.append(f"<b>{escape(role_title(normalized, slot, translate))}</b>\n" +
                         escape(guidance(slot, translate)))
            lines.append(translate("resolution", "slot_summary",
                                   default="{index}. {names}: {min}–{max} distinct countries; self target {self_state}",
                                   index=index + 1, names=escape(', '.join(slot['bindings'])),
                                   min=slot["min"], max=slot["max"],
                                   self_state=translate("resolution", "self_allowed" if slot["allow_self"]
                                                  else "self_excluded", default="allowed" if slot["allow_self"]
                                                  else "excluded")))
            if slot["kind"] == "countries":
                for start in range(1, slot["max"] + 1, 4):
                    rows.append([InlineKeyboardButton(
                        translate("resolution", "minimum", default="Minimum {number}", number=number),
                        callback_data=f"admin:control_decisions:slots:min:{index}:{number}")
                        for number in range(start, min(start + 4, slot["max"] + 1))])
            rows.append([InlineKeyboardButton(
                translate("resolution", "toggle_self", default="Toggle self target"),
                callback_data=f"admin:control_decisions:slots:self:{index}"),
                InlineKeyboardButton("🗑️", callback_data=f"admin:control_decisions:slots:remove:{index}")])
        if len(normalized) < 8:
            rows.append([InlineKeyboardButton(translate("resolution", "add_one_target", default="➕ One country"),
                                              callback_data="admin:control_decisions:slots:add:1")])
            rows.append([InlineKeyboardButton(
                translate("resolution", "add_many_targets", default="➕ {number} countries", number=number),
                callback_data=f"admin:control_decisions:slots:add:{number}")
                for number in range(2, 5)])
            rows.append([InlineKeyboardButton(
                translate("resolution", "add_many_targets", default="➕ {number} countries", number=number),
                callback_data=f"admin:control_decisions:slots:add:{number}")
                for number in range(5, 9)])
    else:
        lines.append(translate("resolution", "invalid_slots", default="Invalid target slots. Clear them to repair this definition."))
    effects = pending.get("resolution_effects") or []
    if effects:
        lines.append(translate("resolution", "delayed_success_heading", default="<b>Delayed success effects</b>")
                     + "\n" + render_effects_html(effects, translate,
                                                    spirit_names(db.snapshot())))
    if pending.get("player_branch"):
        lines.append(translate("resolution", "branch_slot_effects_note",
                               default="This Decision has branch options. Add bound effects to each option."))
        if pending.get("resolution_effects") is not None:
            rows.append([InlineKeyboardButton(
                translate("resolution", "clear_delayed_effects", default="🗑️ Clear standalone delayed effects"),
                callback_data="admin:control_decisions:slots:clear_effects")])
    else:
        rows.append([InlineKeyboardButton(translate("resolution", "edit_delayed_success", default="✏️ Delayed success effects"),
                                          callback_data="admin:control_decisions:slots:effects")])
        if normalized:
            rows.append([InlineKeyboardButton(translate("resolution", "add_bound_effect", default="➕ Bound country effect"),
                                              callback_data="admin:control_decisions:slots:bind")])
    rows.append([InlineKeyboardButton(translate("resolution", "clear_slots", default="🗑️ Clear slots and delayed effects"),
                                      callback_data="admin:control_decisions:slots:clear")])
    rows.append([InlineKeyboardButton(translate("admin_help", "button", default="❓ Help"),
                                      callback_data="admin:control_decisions:help:slots")])
    rows.append([InlineKeyboardButton(translate("general", "back", default="⬅️ Back"),
                                      callback_data=editor_back(state))])
    from .target_role_editor import controls
    rows[0:0] = controls(context, db, pending, "decision") if valid else []
    markup = InlineKeyboardMarkup(rows)
    from .condition_editor import bounded_page
    text, markup = bounded_page(context, state, "\n".join(lines), markup)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    elif state.get("message_context"):
        dest = state["message_context"]
        await context.bot.edit_message_text(chat_id=dest["chat_id"], message_id=dest["message_id"],
                                            text=text, parse_mode=ParseMode.HTML,
                                            reply_markup=markup)
    elif user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def handle_editor(query, params, context, db, state):
    translate = state["translator"]
    pending = state.get("pending_decision")
    if not isinstance(pending, dict):
        await query.answer(translate("resolution", "editor_expired", default="Decision editor expired."), show_alert=True)
        return
    action = params[0] if params else "list"
    slots = pending.get("target_slots")
    try:
        slots = normalize_target_slots(slots) if slots is not None else []
    except ValueError:
        if action != "clear":
            await query.answer(translate("resolution", "clear_invalid_slots", default="Clear invalid slots first."), show_alert=True)
            return
    if action == "clear":
        pending["target_slots"] = None
        pending["resolution_effects"] = None
    elif action == "clear_effects":
        pending["resolution_effects"] = None
    elif action == "add" and len(params) == 2 and params[1].isdigit():
        count = int(params[1])
        if not 1 <= count <= 8 or len(slots) >= 8:
            await query.answer(translate("resolution", "slot_limit", default="Slot limit reached."), show_alert=True)
            return
        slots.append({"kind": "country" if count == 1 else "countries",
                      "bindings": _next_names(slots, count), "min": count, "max": count,
                      "allow_self": True})
        pending["target_slots"] = slots
    elif action in {"min", "self", "remove"} and len(params) >= 2 and params[1].isdigit():
        index = int(params[1])
        if index >= len(slots):
            await query.answer(translate("resolution", "slot_changed", default="Slot changed."), show_alert=True)
            return
        if action == "remove":
            slots.pop(index)
        elif action == "self":
            slots[index]["allow_self"] = not slots[index]["allow_self"]
        elif len(params) == 3 and params[2].isdigit() and 1 <= int(params[2]) <= slots[index]["max"]:
            slots[index]["min"] = int(params[2])
        else:
            await query.answer(translate("resolution", "invalid_cardinality", default="Invalid cardinality."), show_alert=True)
            return
        if slots:
            pending["target_slots"] = slots
        else:
            pending["target_slots"] = None
    elif action == "effects":
        if pending.get("player_branch"):
            await query.answer(translate("resolution", "branch_slot_effects_note",
                                         default="This Decision has branch options. Add bound effects to each option."),
                               show_alert=True)
            return
        header = translate("resolution", "slot_effect_prompt", default=(
            "Enter delayed success effects, one per line, or effects: JSON. "
            "Use declared country bindings such as t1 in Phase 2 operations; send none to clear."))
        state.update(input_header=header, input_back_callback="admin:control_decisions:slots:list",
                     input_cancel_callback=editor_cancel(state))
        _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_slot_effects",
                                      "input_type": "string"})
        await _display_input_prompt(context, state, header, query=query)
        return
    elif action == "bind":
        if pending.get("player_branch"):
            await query.answer(translate("resolution", "branch_slot_effects_note",
                                         default="This Decision has branch options. Add bound effects to each option."),
                               show_alert=True)
            return
        await start_bound_effect(context, state, db, query, kind="resolution",
                                 back="admin:control_decisions:slots:list")
        return
    await render_editor(context, state, db, query=query)


async def apply_effects(context, db, value, user_message):
    state = context.user_data.get("admin_state", {})
    try:
        effects = parse_branch_effects(value, allow_country_bindings=bool(
            state["pending_decision"].get("target_slots")))
    except ValueError:
        await user_message.reply_text(escape(validation_text(state["translator"], "effects")), parse_mode=ParseMode.HTML)
        return
    state["pending_decision"]["resolution_effects"] = effects or None
    _clear_awaiting_input(context)
    await render_editor(context, state, db, user_message=user_message)
