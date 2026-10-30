"""Missing option controls over definition drafts, never accepted choices."""
from copy import deepcopy

from telegram import InlineKeyboardButton as Button

from .admin_common import _admin_state, _register_keyboard_token, _reset_keyboard_tokens, _resolve_keyboard_token
from .effect_editor import _record

NAMESPACE = "option_fields"


def capture(context, db, owner, options, kind, *, index=None):
    state = _admin_state(context)
    awaiting = {"handler": "control_decision_exact" if kind == "branch" else "trigger_input"}
    state["option_editor"] = {"db": db, "owner": owner, "options": options,
                              "baseline": deepcopy(owner), "kind": kind, "index": index,
                              "awaiting": awaiting, "record": deepcopy(_record(db, state, awaiting, owner))}


def controls(context, db, owner, options, kind, *, index=None, option_id=None):
    capture(context, db, owner, options, kind, index=index)
    state = _admin_state(context)
    _reset_keyboard_tokens(state, NAMESPACE)
    tr = lambda key: state["translator"]("effect_editor", key)
    rows = []
    for position, option in enumerate(options):
        if option_id is not None and option["id"] != option_id:
            continue
        actions = [("up", "up"), ("down", "down")]
        if kind == "branch":
            actions += [("label", "label"), ("effects", "open")]
        if "conditions" in option:
            actions.append(("omit_conditions", "omit_conditions"))
        row = []
        for action, label in actions:
            if action == "up" and position == 0 or action == "down" and position == len(options) - 1:
                continue
            token = _register_keyboard_token(state, NAMESPACE, (action, option["id"]))
            row.append(Button(f"{option['id']} · {tr(label)}", callback_data=f"admin:option_fields:{token}"))
        if row:
            rows.append(row)
    return rows


def live(context, db):
    state = _admin_state(context)
    s = state.get("option_editor")
    valid = s and s["db"] is db
    if valid:
        try:
            owner = state["pending_decision"] if s["kind"] == "branch" else state["trigger_draft"]
            options = owner["player_branch"]["options"] if s["kind"] == "branch" else owner["action"]["stages"][s["index"]]["options"]
            record = _record(db, state, s["awaiting"], owner)
            valid = (owner is s["owner"] and options is s["options"] and owner == s["baseline"]
                     and record == s["record"] and (owner.get("revision") is None or record is not None)
                     and (not record or owner.get("revision", record.get("revision")) == record.get("revision")))
        except (KeyError, TypeError, IndexError):
            valid = False
    return s if valid else None


async def handle(query, params, context, db):
    state = _admin_state(context)
    s = live(context, db)
    action = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    if not s or not action:
        await query.answer(state["translator"]("effect_editor", "stale"), show_alert=True)
        return
    kind, option_id = action
    options = s["options"]
    position = next(i for i, o in enumerate(options) if o["id"] == option_id)
    if kind in {"label", "effects"}:
        from .admin_decision_branches import _handle_control_decision_branch
        await _handle_control_decision_branch(query, [kind, option_id], context, db, state)
        return
    if kind == "omit_conditions":
        options[position].pop("conditions", None)
    elif kind in {"up", "down"}:
        other = position + (-1 if kind == "up" else 1)
        if 0 <= other < len(options):
            options[position], options[other] = options[other], options[position]
    if s["kind"] == "branch":
        from .admin_decision_branches import _render_control_decision_branch
        await _render_control_decision_branch(context, state, db, query=query)
    else:
        from .admin_triggers import _option
        await _option(query, context, db, state, s["index"], option_id)
