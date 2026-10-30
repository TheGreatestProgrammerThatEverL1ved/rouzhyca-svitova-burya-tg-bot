"""Session-only ordered typed-effect authoring; owning editors retain all saves."""
from __future__ import annotations

from copy import deepcopy
from html import escape
import json

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..campaign_localization import campaign_text
from ..domain.effects import normalize_effects
from ..domain.decision_branches import normalize_player_branch_effects
from ..domain.target_slots import normalize_target_slots, validate_slot_effects
from .admin_common import (_admin_state, _clear_awaiting_input, _register_keyboard_token,
                           _reset_keyboard_tokens, _resolve_keyboard_token, _store_message_context)
from .admin_primitives import parse_assignments, parse_branch_effects, render_effects_text, spirit_names
from .common import _set_awaiting_input

PREFIX = "admin:effects"
NAMESPACE = "guided_effects"
PAGE_SIZE = 6
HANDLERS = {"control_decision_exact", "control_decision_branch_effects",
            "control_decision_slot_effects", "control_decision_approval_effects",
            "campaign_effect_changes"}
KINDS = ("add_resource", "set_resource", "add_cap_exempt", "set_cap_exempt",
         "add_global", "set_country_flag", "activate_spirit", "deactivate_spirit")


def _tr(state, key, **values):
    return state["translator"]("effect_editor", key, **values)


def _target(state, awaiting):
    handler = awaiting["handler"]
    field = "effects"
    if handler.startswith("control_decision"):
        owner = state["pending_decision"]
        target = owner
        if handler == "control_decision_branch_effects":
            target = next(o for o in owner["player_branch"]["options"] if o["id"] == state["branch_option_id"])
        elif handler == "control_decision_slot_effects":
            field = "resolution_effects"
        elif handler == "control_decision_approval_effects":
            stage_id, path = state["approval_effect_target"]
            target = next(s for s in owner["approval_stages"] if s["id"] == stage_id)
            field = path + "_effects"
        return owner, target, field
    if handler == "campaign_effect_changes":
        return state["draft"], state["draft"], field
    if handler == "trigger_input" and awaiting.get("field") in {"effects", "option_effects"}:
        owner = state["trigger_draft"]
        target = owner["action"]
        if awaiting["field"] == "option_effects":
            index, option_id = state["trigger_option"]
            target = next(o for o in target["stages"][index]["options"] if o["id"] == option_id)
        return owner, target, field
    raise ValueError("not an effect field")


def _record(db, state, awaiting, owner):
    handler = awaiting["handler"]
    if handler.startswith("control_decision"):
        return next((d for d in db.list_control_decisions(state["country"])
                     if d.get("id") == owner.get("id") and d.get("number") == owner.get("number")), None)
    collection = "trigger_definitions" if handler == "trigger_input" else "scheduled_campaign_effects"
    records = db.snapshot().get(collection, {})
    if isinstance(records, list):
        return next((r for r in records if r.get("id") == owner.get("id")), None)
    return records.get(owner.get("id"))


def _live(context, db):
    state = _admin_state(context)
    session = state.get("effect_editor")
    if not session or session["db"] is not db:
        return None
    try:
        owner, target, field = _target(state, session["awaiting"])
        record = _record(db, state, session["awaiting"], owner)
        if owner.get("revision") is not None and record is None:
            return None
        if record and owner.get("revision", record.get("revision")) != record.get("revision"):
            return None
        if (owner is not session["owner"] or target is not session["target"]
                or field != session["field"] or owner != session["baseline"] or record != session["record"]):
            return None
    except (KeyError, ValueError, StopIteration, IndexError, TypeError):
        return None
    return session


def attach(context, state):
    awaiting = context.user_data.get("awaiting_input", {})
    if awaiting.get("handler") not in HANDLERS | {"trigger_input"}:
        return None
    try:
        owner, target, field = _target(state, awaiting)
        db = context.application.bot_data["db"]
        record = _record(db, state, awaiting, owner)
    except (KeyError, ValueError, StopIteration, IndexError, TypeError):
        return None
    existing = _live(context, db)
    if not existing or existing["awaiting"] != awaiting:
        state["effect_editor"] = {
            "db": db, "awaiting": dict(awaiting), "owner": owner, "target": target, "field": field,
            "baseline": deepcopy(owner), "record": deepcopy(record),
            "items": deepcopy(target.get(field) or []), "selected": None,
            "prompt": {key: state.get(key) for key in ("input_header", "input_back_callback",
                       "input_cancel_callback", "input_help_callback")}}
    _reset_keyboard_tokens(state, NAMESPACE)
    return _button(state, _tr(state, "open"), ("open",))


def _button(state, label, action):
    token = _register_keyboard_token(state, NAMESPACE, action)
    return Button(label, callback_data=f"{PREFIX}:{token}")


async def _show(context, text, rows, query=None):
    state = _admin_state(context)
    if query:
        _store_message_context(state, query)
        await query.edit_message_text(text, reply_markup=Markup(rows), parse_mode=ParseMode.HTML)
    else:
        await context.bot.edit_message_text(**state["message_context"], text=text,
                                            reply_markup=Markup(rows), parse_mode=ParseMode.HTML)


def _slots(s):
    owner = s["owner"]
    if s["awaiting"]["handler"] == "trigger_input":
        owner = owner["action"]
    raw = owner.get("target_slots")
    return normalize_target_slots(raw) if raw is not None else []


def _delayed(s):
    return s["awaiting"]["handler"] in {
        "control_decision_branch_effects", "control_decision_slot_effects", "control_decision_approval_effects"} or (
        s["awaiting"]["handler"] == "trigger_input" and s["awaiting"].get("field") == "option_effects")


def _branch_schema(s):
    return _delayed(s) or s["awaiting"]["handler"] == "trigger_input"


def _normalize(s, items):
    result = normalize_effects(items)
    if _branch_schema(s):
        result = normalize_player_branch_effects(result, allow_country_bindings=bool(_slots(s)) if _delayed(s) else False)
        validate_slot_effects(_slots(s), [result])
    if s["awaiting"]["handler"] == "campaign_effect_changes":
        global_scope = s["owner"].get("scope") == "global"
        if any((item["type"] == "add_global") != global_scope for item in result):
            raise ValueError("scope mismatch")
    return result


async def render(context, query=None, page=0):
    state = _admin_state(context)
    s = state["effect_editor"]
    _clear_awaiting_input(context)
    _reset_keyboard_tokens(state, NAMESPACE)
    page = min(max(0, page), max(0, (len(s["items"]) - 1) // PAGE_SIZE))
    rows = []
    for index in range(page * PAGE_SIZE, min(len(s["items"]), (page + 1) * PAGE_SIZE)):
        label = render_effects_text([s["items"][index]], state["translator"], spirit_names(s["db"].snapshot()))
        rows.append([_button(state, f"{index + 1}. {label[:80]}", ("select", index))])
    nav = [_button(state, label, ("page", p)) for label, p in (("‹", page - 1), ("›", page + 1))
           if 0 <= p <= (len(s["items"]) - 1) // PAGE_SIZE]
    if nav:
        rows.append(nav)
    rows.append([_button(state, _tr(state, "add"), ("kinds",)),
                 _button(state, _tr(state, "inspect"), ("inspect", 0))])
    if s.get("form"):
        rows.append([_button(state, _tr(state, "resume"), ("form",)),
                     _button(state, _tr(state, "discard_form"), ("discard_form",))])
    rows.extend([[_button(state, _tr(state, "apply"), ("apply",))],
                 [_button(state, _tr(state, "back"), ("leave",)),
                  _button(state, _tr(state, "cancel"), ("cancel",))],
                 [_button(state, _tr(state, "help"), ("help",))]])
    await _show(context, _tr(state, "heading"), rows, query)


async def _choices(context, choices, query=None, page=0, back=("form",)):
    state = _admin_state(context)
    _reset_keyboard_tokens(state, NAMESPACE)
    rows = [[_button(state, label[:90], action)] for label, action in choices[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
    nav = [_button(state, label, ("choices", choices, p, back)) for label, p in (("‹", page - 1), ("›", page + 1))
           if 0 <= p and p * PAGE_SIZE < len(choices)]
    if nav:
        rows.append(nav)
    rows.append([_button(state, _tr(state, "back"), back)])
    await _show(context, _tr(state, "choose"), rows, query)


def _template(kind):
    if kind in {"activate_spirit", "deactivate_spirit"}:
        return {"type": kind, "spirit_id": ""}
    if kind == "add_global":
        return {"type": kind, "name": "tension", "value": 0}
    if kind == "set_country_flag":
        return {"type": kind, "target": "acting", "flag": "can_trade", "value": True}
    return {"type": kind, "target": "acting", "resource": "divisions" if "cap_exempt" in kind else "money", "value": 0}


async def _form(context, query=None):
    state = _admin_state(context)
    s = state["effect_editor"]
    _clear_awaiting_input(context)
    s.pop("input", None)
    _reset_keyboard_tokens(state, NAMESPACE)
    fields = [key for key in s["form"] if key not in {"type", "clamp_at_zero"}]
    if s["form"]["type"] == "add_resource":
        fields.append("clamp_at_zero")
    rows = [[_button(state, _tr(state, key) + ": " + str(s["form"].get(key, _tr(state, "default")))[:60],
                     ("field", key))] for key in fields]
    rows.extend([[_button(state, _tr(state, "save_operation"), ("save_form",))],
                 [_button(state, _tr(state, "back"), ("open",)), _button(state, _tr(state, "help"), ("help",))]])
    await _show(context, _tr(state, "operation") + " · " + _tr(state, s["form"]["type"]), rows, query)


async def _field(context, db, query, key):
    from .admin_decision_bound_effects import _resources
    state = _admin_state(context)
    s = state["effect_editor"]
    form = s["form"]
    choices = []
    if key == "target":
        choices = [(_tr(state, "acting"), ("value", key, "acting"))]
        choices += [(campaign_text(name, state["translator"]), ("value", key, {"fixed": name})) for name in db.snapshot()["countries"]]
        if _delayed(s):
            from .target_presentation import binding_labels
            choices += [(f"{label} [{name}]", ("value", key, {"binding": name}))
                        for name, label in binding_labels(_slots(s), state["translator"]).items()]
        elif not _branch_schema(s):
            choices.append((_tr(state, "binding"), ("text", key, "binding")))
    elif key == "resource":
        names = ("divisions", "ships") if "cap_exempt" in form["type"] else _resources(db)
        choices = [(name, ("value", key, name)) for name in names]
        if not _branch_schema(s) and "cap_exempt" not in form["type"]:
            choices.append((_tr(state, "binding"), ("text", key, "binding")))
    elif key == "spirit_id":
        choices = [(f"{campaign_text(name, state['translator'])} [{sid}]", ("value", key, sid)) for sid, name in spirit_names(db.snapshot()).items()]
    elif key == "name":
        choices = [(name, ("value", key, name)) for name, value in db.snapshot().get("global_variables", {}).items()
                   if type(value) is int and name not in {"move_number", "world_war"}]
    elif key == "flag":
        choices = [(_tr(state, "can_trade"), ("value", key, "can_trade"))]
    elif key == "clamp_at_zero" or (key == "value" and form["type"] == "set_country_flag"):
        choices = [(_tr(state, "clamp_" + label if key == "clamp_at_zero" else label), ("value", key, value)) for label, value in (("true", True), ("false", False))]
        if key == "clamp_at_zero":
            choices.insert(0, (_tr(state, "default"), ("omit", key)))
    else:
        await _prompt(context, query, ("text", key, "integer"))
        return
    await _choices(context, choices, query)


async def _prompt(context, query, action):
    state = _admin_state(context)
    state["effect_editor"]["input"] = action
    _set_awaiting_input(context, {"flow": "admin", "handler": "guided_effect", "input_type": "string"})
    _reset_keyboard_tokens(state, NAMESPACE)
    await _show(context, _tr(state, "binding_prompt" if action[-1] == "binding" else "value_prompt"),
                [[_button(state, _tr(state, "back"), ("form",)), _button(state, _tr(state, "help"), ("help",))]], query)


async def _restore(context, query, discard=False):
    from .admin_common import _display_input_prompt
    state = _admin_state(context)
    s = state["effect_editor"]
    if discard:
        state.pop("effect_editor")
    state.update(s["prompt"])
    _set_awaiting_input(context, s["awaiting"])
    await _display_input_prompt(context, state, state["input_header"], query=query)


async def handle(query, params, context, db):
    state = _admin_state(context)
    s = _live(context, db)
    action = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    if not s or not action:
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    try:
        await _handle(query, action, context, db, s)
    except (ValueError, TypeError, KeyError, IndexError):
        await query.answer(_tr(state, "invalid"), show_alert=True)


async def _handle(query, action, context, db, s):
    state = _admin_state(context)
    kind, *args = action
    if kind != "help":
        _clear_awaiting_input(context)
    if kind in {"open", "page", "discard_form"}:
        if kind == "discard_form":
            s.pop("form", None)
        await render(context, query, args[0] if kind == "page" else 0)
    elif kind == "select":
        s["selected"] = args[0]
        _reset_keyboard_tokens(state, NAMESPACE)
        rows = [[_button(state, _tr(state, key), (key,))] for key in ("edit", "up", "down", "remove")]
        rows.append([_button(state, _tr(state, "back"), ("open",))])
        await _show(context, escape(render_effects_text([s["items"][args[0]]], state["translator"], spirit_names(db.snapshot()))[:450]), rows, query)
    elif kind in {"up", "down", "remove"}:
        index = s["selected"]
        candidate = deepcopy(s["items"])
        if kind == "remove":
            candidate.pop(index)
        else:
            other = index + (-1 if kind == "up" else 1)
            if 0 <= other < len(candidate):
                candidate[index], candidate[other] = candidate[other], candidate[index]
        s["items"] = _normalize(s, candidate)
        form_index = s.get("form_index") if s.get("form") else None
        if form_index is not None:
            if kind == "remove":
                if form_index == index:
                    s.pop("form")
                elif form_index > index:
                    s["form_index"] -= 1
            elif 0 <= other < len(candidate):
                if form_index == index:
                    s["form_index"] = other
                elif form_index == other:
                    s["form_index"] = index
        await render(context, query)
    elif kind == "kinds":
        kinds = KINDS
        if s["awaiting"]["handler"] == "campaign_effect_changes":
            kinds = ("add_global",) if s["owner"].get("scope") == "global" else tuple(k for k in kinds if k != "add_global")
        await _choices(context, [(_tr(state, k), ("new", k)) for k in kinds], query, back=("open",))
    elif kind in {"new", "edit"}:
        if s.get("form"):
            await query.answer(_tr(state, "unfinished"), show_alert=True)
            return
        s["form"] = _template(args[0]) if kind == "new" else deepcopy(s["items"][s["selected"]])
        s["form_index"] = None if kind == "new" else s["selected"]
        await _form(context, query)
    elif kind == "form":
        await _form(context, query)
    elif kind == "field":
        await _field(context, db, query, args[0])
    elif kind == "choices":
        await _choices(context, args[0], query, args[1], args[2])
    elif kind in {"value", "omit"}:
        key = args[0]
        if kind == "omit":
            s["form"].pop(key, None)
        else:
            value = args[1]
            if key == "spirit_id" and value not in spirit_names(db.snapshot()):
                raise ValueError("Spirit expired")
            if key == "target" and isinstance(value, dict) and "fixed" in value and value["fixed"] not in db.snapshot()["countries"]:
                raise ValueError("country expired")
            s["form"][key] = value
        await _form(context, query)
    elif kind == "text":
        await _prompt(context, query, action)
    elif kind == "save_form":
        form = s["form"]
        if "spirit_id" in form and form["spirit_id"] not in spirit_names(db.snapshot()):
            raise ValueError("Spirit expired")
        candidate = deepcopy(s["items"])
        if s["form_index"] is None:
            candidate.append(deepcopy(form))
        else:
            candidate[s["form_index"]] = deepcopy(form)
        s["items"] = _normalize(s, candidate)
        s.pop("form")
        await render(context, query)
    elif kind == "inspect":
        raw = json.dumps(s["items"], ensure_ascii=False, indent=2)
        page = args[0]
        _reset_keyboard_tokens(state, NAMESPACE)
        rows = [[_button(state, label, ("inspect", p)) for label, p in (("‹", page - 1), ("›", page + 1))
                 if 0 <= p and p * 450 < len(raw)]]
        rows = [row for row in rows if row]
        rows.append([_button(state, _tr(state, "back"), ("open",))])
        await _show(context, "<pre>" + escape(raw[page * 450:(page + 1) * 450]) + "</pre>", rows, query)
    elif kind == "help":
        _reset_keyboard_tokens(state, NAMESPACE)
        from .admin_help import render_admin_help
        back = _button(state, _tr(state, "back"), ("resume",)).callback_data
        await render_admin_help(query, state["translator"], "guided_effects",
                                back_callback=back, context=context, global_only=s["owner"].get("scope") == "global")
    elif kind == "resume":
        if s.get("input"):
            await _prompt(context, query, s["input"])
        elif s.get("form"):
            await _form(context, query)
        else:
            await render(context, query)
    elif kind in {"leave", "cancel"}:
        await _restore(context, query, discard=kind == "cancel")
    elif kind == "apply":
        if s.get("form"):
            await query.answer(_tr(state, "unfinished"), show_alert=True)
            return
        _normalize(s, s["items"])
        await _apply(context, db, query, s)


async def apply_input(context, db, value, message):
    state = _admin_state(context)
    s = _live(context, db)
    if not s:
        _clear_awaiting_input(context)
        await message.reply_text(_tr(state, "stale"))
        return
    try:
        _, key, mode = s["input"]
        parsed = {"binding": value.strip()} if mode == "binding" else int(value.strip())
        candidate = dict(s["form"], **{key: parsed})
        _normalize(s, [candidate])
    except (ValueError, TypeError):
        await message.reply_text(_tr(state, "invalid"))
        return
    s["form"] = candidate
    await _form(context)


async def _apply(context, db, query, s):
    from .admin_decisions import _apply_control_decision_exact
    from .admin_decision_branches import _apply_control_decision_branch_effects
    from .admin_decision_slots import apply_effects as slot_effects
    from .admin_decision_approvals import apply_effects as approval_effects
    from .admin_campaign_effects import _apply_campaign_effect_changes
    from .admin_triggers import apply_trigger_input
    handlers = {"control_decision_exact": _apply_control_decision_exact,
                "control_decision_branch_effects": _apply_control_decision_branch_effects,
                "control_decision_slot_effects": slot_effects,
                "control_decision_approval_effects": approval_effects,
                "campaign_effect_changes": _apply_campaign_effect_changes,
                "trigger_input": apply_trigger_input}
    state = _admin_state(context)
    state.update(s["prompt"])
    _set_awaiting_input(context, s["awaiting"])
    await handlers[s["awaiting"]["handler"]](context, db, "effects:" + json.dumps(s["items"], ensure_ascii=False), query.message)
    if context.user_data.get("awaiting_input") != s["awaiting"]:
        state.pop("effect_editor", None)
        _reset_keyboard_tokens(state, NAMESPACE)
