"""Bounded Admin controls for effects on declared Resolution country bindings."""
from __future__ import annotations

from copy import deepcopy
from html import escape
from typing import Mapping

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..domain.decision_branches import normalize_player_branch_effects
from ..domain.resources import BASE_RESOURCES
from ..domain.target_slots import normalize_target_slots, validate_slot_effects
from .admin_help import validation_text
from .admin_common import _clear_awaiting_input, _display_input_prompt
from .common import _set_awaiting_input
from .admin_decision_editor import editor_cancel
from .target_selectors import keyboard as selector_keyboard, resolve as resolve_selector
from .target_presentation import binding_labels


def _bindings(state):
    slots = normalize_target_slots(state["pending_decision"].get("target_slots"))
    return [name for slot in slots for name in slot["bindings"]]


def _resources(db):
    countries = db.snapshot().get("countries", {})
    extras = {name for country in countries.values()
              for name in country.get("extra_resources", {})}
    return sorted(set(BASE_RESOURCES) | extras)


def _back(state):
    return state["bound_effect"]["back"]


async def start(context, state, db, query, *, kind, key=None, path=None, back):
    try:
        names = _bindings(state)
    except ValueError:
        await query.answer(state["translator"]("resolution", "invalid_slots",
                                               default="Invalid target slots. Clear them to repair this definition."),
                           show_alert=True)
        return
    if not names:
        await query.answer(state["translator"]("resolution", "slots_required",
                                               default="Declare a country target slot first."), show_alert=True)
        return
    state["bound_effect"] = {"kind": kind, "key": key, "path": path, "back": back}
    await show_targets(query, state, page=0)


async def show_targets(query, state, *, page):
    translate = state["translator"]
    names = _bindings(state)
    markup = selector_keyboard(names, page=page,
        prefix="admin:control_decisions:binding:target", back=_back(state),
        labels={name: f"{label} [{name}]" for name, label in binding_labels(
            state["pending_decision"]["target_slots"], translate).items()},
        back_label=translate("general", "back", default="⬅️ Back"))
    await query.edit_message_text(translate("resolution", "bound_target_prompt",
                                            default="Choose a declared country binding:"),
                                  reply_markup=markup)


async def show_resources(query, state, db, *, page):
    translate = state["translator"]
    markup = selector_keyboard(_resources(db), page=page,
        prefix="admin:control_decisions:binding:resource", back=_back(state),
        back_label=translate("general", "back", default="⬅️ Back"))
    await query.edit_message_text(translate("resolution", "bound_resource_prompt",
                                            default="Choose the resource changed on the selected country:"),
                                  reply_markup=markup)


async def handle(query, params, context, db, state):
    translate = state["translator"]
    draft = state.get("bound_effect")
    if not isinstance(draft, dict) or not isinstance(state.get("pending_decision"), dict):
        await query.answer(translate("resolution", "editor_expired", default="Decision editor expired."),
                           show_alert=True)
        return
    try:
        current_bindings = _bindings(state)
    except (TypeError, ValueError):
        await query.answer(translate("resolution", "slot_changed", default="Slot changed."), show_alert=True)
        return
    if len(params) == 3 and params[0] in {"target", "resource"} and params[1] == "p" and params[2].isdigit():
        if params[0] == "target":
            await show_targets(query, state, page=int(params[2]))
        else:
            await show_resources(query, state, db, page=int(params[2]))
        return
    if len(params) == 3 and params[0] == "target" and params[1] == "s":
        name = resolve_selector(current_bindings, params[2])
        if name is None:
            await query.answer(translate("resolution", "slot_changed", default="Slot changed."), show_alert=True)
            return
        draft["binding"] = name
        await show_resources(query, state, db, page=0)
        return
    if len(params) == 3 and params[0] == "resource" and params[1] == "s":
        resource = resolve_selector(_resources(db), params[2])
        if resource is None or draft.get("binding") not in current_bindings:
            await query.answer(translate("resolution", "slot_changed", default="Slot changed."), show_alert=True)
            return
        draft["resource"] = resource
        rows = [[InlineKeyboardButton(translate("resolution", "bound_add", default="Add amount"),
                                     callback_data="admin:control_decisions:binding:op:add")],
                [InlineKeyboardButton(translate("resolution", "bound_set", default="Set exact amount"),
                                     callback_data="admin:control_decisions:binding:op:set")],
                [InlineKeyboardButton(translate("general", "back", default="⬅️ Back"),
                                     callback_data=_back(state))]]
        await query.edit_message_text(translate("resolution", "bound_operation_prompt",
                                                default="Choose the effect operation:"),
                                      reply_markup=InlineKeyboardMarkup(rows))
        return
    if len(params) == 2 and params[0] == "op" and params[1] in {"add", "set"}:
        if draft.get("binding") not in current_bindings or draft.get("resource") not in _resources(db):
            await query.answer(translate("resolution", "slot_changed", default="Slot changed."), show_alert=True)
            return
        draft["operation"] = params[1]
        header = translate("resolution", "bound_value_prompt", default="Enter the integer amount:")
        state.update(input_header=header, input_back_callback=_back(state),
                     input_cancel_callback=editor_cancel(state))
        _set_awaiting_input(context, {"flow": "admin", "handler": "control_decision_bound_value",
                                      "input_type": "int"})
        await _display_input_prompt(context, state, header, query=query)
        return
    await query.answer(translate("resolution", "invalid_callback", default="Invalid request button."),
                       show_alert=True)


def _effect_list(pending, draft):
    kind = draft["kind"]
    if kind == "resolution":
        if pending.get("resolution_effects") is None:
            pending["resolution_effects"] = []
        return pending["resolution_effects"]
    if kind == "branch":
        branch = pending.get("player_branch") or {}
        option = next((item for item in branch.get("options", [])
                       if isinstance(item, Mapping) and item.get("id") == draft["key"]), None)
        return option["effects"] if option else None
    if kind == "approval":
        stage = next((item for item in pending.get("approval_stages") or []
                      if isinstance(item, Mapping) and item.get("id") == draft["key"]), None)
        return stage[f"{draft['path']}_effects"] if stage and draft["path"] in {"accept", "decline"} else None
    return None


async def apply_value(context, db, value, user_message):
    state = context.user_data.get("admin_state", {})
    draft = state.get("bound_effect")
    pending = state.get("pending_decision")
    if not isinstance(draft, dict) or not isinstance(pending, dict):
        _clear_awaiting_input(context)
        return
    try:
        slots = normalize_target_slots(pending.get("target_slots"))
        if draft.get("binding") not in _bindings(state) or draft.get("resource") not in _resources(db):
            raise ValueError("target slot or resource changed")
        effects = _effect_list(pending, draft)
        if not isinstance(effects, list):
            raise ValueError("effect path changed")
        candidate = deepcopy(effects)
        candidate.append({"type": "add_resource" if draft.get("operation") == "add" else "set_resource",
                          "target": {"binding": draft["binding"]},
                          "resource": draft["resource"], "value": int(value)})
        normalized = normalize_player_branch_effects(candidate, allow_country_bindings=True)
        validate_slot_effects(slots, [normalized])
    except (ValueError, TypeError):
        await user_message.reply_text(escape(validation_text(state["translator"], "binding")), parse_mode=ParseMode.HTML)
        return
    effects[:] = normalized
    kind = draft["kind"]
    state.pop("bound_effect", None)
    _clear_awaiting_input(context)
    if kind == "resolution":
        from .admin_decision_slots import render_editor
        await render_editor(context, state, db, user_message=user_message)
    elif kind == "branch":
        from .admin_decision_branches import _render_control_decision_branch
        await _render_control_decision_branch(context, state, db, user_message=user_message)
    else:
        from .admin_decision_approvals import render_editor
        await render_editor(context, state, db, user_message=user_message)
