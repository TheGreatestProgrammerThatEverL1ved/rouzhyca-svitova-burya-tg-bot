"""Session-only guided authoring over the authoritative condition AST.

The outer list remains the legacy conjunction. Groups are never flattened,
reordered or converted to legacy predicates. Only the owning editor saves data.
"""
from __future__ import annotations

from copy import deepcopy
import json
from html import escape
from typing import Any

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..campaign_localization import campaign_text
from ..domain.structured_conditions import MAX_DEPTH, MAX_NODES, normalize_conditions
from .admin_common import (_admin_state, _clear_awaiting_input, _register_keyboard_token,
                           _reset_keyboard_tokens, _resolve_keyboard_token, _store_message_context)
from .admin_primitives import parse_conditions, render_condition, spirit_names
from .common import _set_awaiting_input

PREFIX = "admin:conditions"
NAMESPACE = "guided_conditions"
HANDLERS = {"control_decision_conditions", "control_decision_branch_conditions",
            "campaign_effect_conditions", "campaign_modifier_conditions"}
PAGE_SIZE = 6


def _tr(state, key, **values):
    return state["translator"]("condition_editor", key, **values)


def _target(state, awaiting):
    handler = awaiting.get("handler")
    if handler in {"control_decision_conditions", "control_decision_branch_conditions"}:
        owner = state["pending_decision"]
        target = owner
        if handler.endswith("branch_conditions"):
            target = next(o for o in owner["player_branch"]["options"]
                          if o["id"] == state["branch_option_id"])
        return owner, target
    if handler in {"campaign_effect_conditions", "campaign_modifier_conditions"}:
        return state["draft"], state["draft"]
    if handler == "trigger_input" and awaiting.get("field") in {"conditions", "option_conditions"}:
        owner = state["trigger_draft"]
        target = owner
        if awaiting["field"] == "option_conditions":
            index, option_id = state["trigger_option"]
            target = next(o for o in owner["action"]["stages"][index]["options"] if o["id"] == option_id)
        return owner, target
    raise ValueError("not a condition field")


def _record(db, state, awaiting, owner):
    handler = awaiting["handler"]
    if handler.startswith("control_decision"):
        return next((d for d in db.list_control_decisions(state["country"])
                     if d.get("id") == owner.get("id") and d.get("number") == owner.get("number")), None)
    collection = ("trigger_definitions" if handler == "trigger_input" else
                  "scheduled_campaign_effects" if handler == "campaign_effect_conditions" else "campaign_modifiers")
    records = db.snapshot().get(collection, {})
    if isinstance(records, list):
        return next((record for record in records if record.get("id") == owner.get("id")), None)
    return records.get(owner.get("id"))


def attach(context, state):
    """Called only by an existing condition text prompt; keep its grammar intact."""
    awaiting = context.user_data.get("awaiting_input", {})
    if awaiting.get("handler") not in HANDLERS | {"trigger_input"}:
        return None
    try:
        owner, target = _target(state, awaiting)
        db = context.application.bot_data["db"]
        record = _record(db, state, awaiting, owner)
    except (KeyError, ValueError, StopIteration, IndexError, TypeError):
        return None
    existing = _live(context, db)
    if existing and existing["awaiting"] == awaiting:
        _reset_keyboard_tokens(state, NAMESPACE)
        token = _register_keyboard_token(state, NAMESPACE, ("open",))
        return Button(_tr(state, "open"), callback_data=f"{PREFIX}:{token}")
    session = {"db": db, "awaiting": dict(awaiting), "owner": owner, "target": target,
               "baseline": deepcopy(owner), "record": deepcopy(record),
               "items": deepcopy(target.get("conditions", [])), "path": (),
               "prompt": {key: state.get(key) for key in ("input_header", "input_back_callback",
                          "input_cancel_callback", "input_help_callback")}}
    state["condition_editor"] = session
    _reset_keyboard_tokens(state, NAMESPACE)
    token = _register_keyboard_token(state, NAMESPACE, ("open",))
    return Button(_tr(state, "open"), callback_data=f"{PREFIX}:{token}")


def _live(context, db):
    state = _admin_state(context)
    session = state.get("condition_editor")
    if not session or session["db"] is not db:
        return None
    try:
        owner, target = _target(state, session["awaiting"])
        record = _record(db, state, session["awaiting"], owner)
        if owner.get("revision") is not None and record is None:
            return None
        if record and owner.get("revision", record.get("revision")) != record.get("revision"):
            return None
        if (owner is not session["owner"] or target is not session["target"]
                or owner != session["baseline"]
                or record != session["record"]):
            return None
    except (KeyError, ValueError, StopIteration, IndexError, TypeError):
        return None
    return session


def _node(items, path):
    node = items
    for part in path:
        node = node[part]
    return node


def _put(items, path, value):
    _node(items, path[:-1])[path[-1]] = value


def _children(session):
    node = _node(session["items"], session["path"])
    if isinstance(node, list):
        return list(enumerate(node))
    if isinstance(node, dict):
        tag, value = next(iter(node.items()))
        if tag in {"all", "any"}:
            return [((tag, i), child) for i, child in enumerate(value)]
        if tag == "not":
            return [((tag,), value)]
    return []


def _child_path(path, part):
    return path + (part if isinstance(part, tuple) else (part,))


def _button(state, label, action):
    token = _register_keyboard_token(state, NAMESPACE, action)
    return Button(label, callback_data=f"{PREFIX}:{token}")


async def _show(context, state, text, rows, query=None):
    markup = Markup(rows)
    if query:
        _store_message_context(state, query)
        await query.edit_message_text(text, reply_markup=markup, parse_mode=ParseMode.HTML)
    else:
        await context.bot.edit_message_text(**state["message_context"], text=text,
                                            reply_markup=markup, parse_mode=ParseMode.HTML)


def _label(node, state):
    try:
        return render_condition(node, state["translator"])
    except (ValueError, KeyError, TypeError, StopIteration):
        return json.dumps(node, ensure_ascii=False)


async def render(context, *, query=None, page=0):
    state = _admin_state(context)
    s = state["condition_editor"]
    _clear_awaiting_input(context)
    s.pop("input", None)
    _reset_keyboard_tokens(state, NAMESPACE)
    node = _node(s["items"], s["path"])
    text = _tr(state, "heading") + "\n" + _tr(state, "draft")
    label = _tr(state, "root") if not s["path"] else _label(node, state)
    text += "\n\n<code>" + escape(label[:450]) + "</code>"
    if s.get("form"):
        rows = [[_button(state, _tr(state, "resume_predicate"), ("form",))],
                [_button(state, _tr(state, "discard_predicate"), ("discard_form",))],
                [_button(state, _tr(state, "help"), ("help",))],
                [_button(state, _tr(state, "back"), ("leave",)),
                 _button(state, _tr(state, "cancel"), ("cancel",))]]
        await _show(context, state, text, rows, query)
        return
    children = _children(s)
    rows = []
    for part, child in children[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        rows.append([_button(state, _label(child, state)[:70] or "…",
                             ("visit", _child_path(s["path"], part)))])
    if len(children) > PAGE_SIZE:
        rows.append([_button(state, str(p + 1), ("page", p))
                     for p in range(max(0, page - 2), min((len(children) - 1) // PAGE_SIZE + 1, page + 3))])
    group = isinstance(node, list) or isinstance(node, dict) and next(iter(node)) in {"all", "any"}
    if isinstance(node, dict) and next(iter(node)) in {"all", "any"}:
        rows.append([_button(state, _tr(state, tag), ("group", tag)) for tag in ("all", "any")])
    if group:
        rows.append([_button(state, _tr(state, "add"), ("kinds",))])
    elif isinstance(node, str) or isinstance(node, dict) and next(iter(node)) not in {"not"}:
        rows.append([_button(state, _tr(state, "edit"), ("edit",))])
    if s["path"]:
        if isinstance(node, dict):
            rows.append([_button(state, _tr(state, "wrap") + " " + _tr(state, tag), ("wrap", tag))
                         for tag in ("all", "any", "not")])
        rows.append([_button(state, _tr(state, "remove"), ("remove",))])
    rows += [[_button(state, _tr(state, "inspect"), ("inspect", 0)),
              _button(state, _tr(state, "advanced"), ("advanced",))],
             [_button(state, _tr(state, "help"), ("help",))],
             [_button(state, _tr(state, "back"), ("up",)),
              _button(state, _tr(state, "apply"), ("apply",)),
              _button(state, _tr(state, "cancel"), ("cancel",))]]
    await _show(context, state, text, rows, query)


TEMPLATES = {
    "compare": {"left": {"resource": {"country": "acting", "name": "money"}}, "op": ">=", "right": {"number": 0}},
    "war": {"country": "acting"},
    "war_duration": {"country": "acting", "op": ">=", "moves": 1},
    "spirit": {"id": "", "state": "active"},
    "decision": {"country": "acting", "number": 1, "test": "used"},
    "completed_trade_count": {"country": "acting", "op": ">=", "value": 0},
}


def _fields(tag, data):
    if tag == "compare":
        return [(key,) for key in ("left", "op", "right")]
    if tag == "decision":
        keys = ["country", "test"]
        keys += ["op", "value"] if data["test"] == "total_count" else ["number", "definition_id"]
        if data["test"] == "count":
            keys += ["op", "value"]
        if data["test"] == "used_in_move":
            keys += ["move"]
        return [(key,) for key in keys]
    return [(key,) for key in {"war": ["country", "with"], "war_duration": ["country", "with", "op", "moves"],
            "spirit": ["id", "state"], "completed_trade_count": ["country", "op", "value", "type", "counterparty"]}[tag]]


async def _form(context, query=None):
    state = _admin_state(context)
    s = state["condition_editor"]
    _clear_awaiting_input(context)
    s.pop("input", None)
    _reset_keyboard_tokens(state, NAMESPACE)
    tag, data = next(iter(s["form"].items()))
    fields = _fields(tag, data)
    for key in ("left", "right"):
        if isinstance(data.get(key), dict) and "resource" in data[key]:
            fields += [(key, "resource", child) for child in ("country", "name")]
    rows = [[_button(state, _tr(state, field[-1]) + ": " + str(_node(data, field) if len(field) > 1 else data.get(field[0], "—"))[:60],
                     ("field", field))] for field in fields]
    rows += [[_button(state, _tr(state, "apply_predicate"), ("save_form",)),
              _button(state, _tr(state, "back"), ("form_back",))],
             [_button(state, _tr(state, "help"), ("help",))]]
    await _show(context, state, _tr(state, "predicate") + " · " + _tr(state, tag), rows, query)


async def _choices(context, query, choices, *, page=0, back=("form",)):
    state = _admin_state(context)
    _reset_keyboard_tokens(state, NAMESPACE)
    rows = [[_button(state, label[:90], action)] for label, action in choices[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]]
    nav = []
    if page:
        nav.append(_button(state, "‹", ("choices", choices, page - 1, back)))
    if (page + 1) * PAGE_SIZE < len(choices):
        nav.append(_button(state, "›", ("choices", choices, page + 1, back)))
    if nav:
        rows.append(nav)
    rows.append([_button(state, _tr(state, "back"), back)])
    await _show(context, state, _tr(state, "choose"), rows, query)


def _form_data(s):
    return next(iter(s["form"].values()))


async def _field(context, db, query, path):
    state = _admin_state(context)
    s = state["condition_editor"]
    key = path[-1]
    choices = []
    if key in {"country", "with", "counterparty"}:
        choices = [(_tr(state, "acting"), ("value", path, "acting"))]
        choices += [(campaign_text(name, state["translator"]), ("value", path, {"fixed": name})) for name in db.snapshot()["countries"]]
        if key == "with":
            from ..domain.wars import NON_PLAYER_COUNTRY
            choices.append((NON_PLAYER_COUNTRY, ("value", path, {"fixed": NON_PLAYER_COUNTRY})))
        choices.append((_tr(state, "binding"), ("text", path, "binding")))
    elif key in {"left", "right", "move"}:
        kinds = ("number", "global", "resource", "current", "source", "since_source") if key != "move" else ("number", "current", "source")
        choices = [(_tr(state, kind), ("operand", path, kind)) for kind in kinds]
    elif key == "op":
        choices = [(op, ("value", path, op)) for op in (">", ">=", "<", "<=", "==", "!=")]
    elif key == "state":
        choices = [(_tr(state, v), ("value", path, v)) for v in ("active", "inactive")]
    elif key == "test":
        choices = [(_tr(state, v), ("test", v)) for v in ("used", "not_used", "count", "total_count", "used_in_move")]
    elif key == "type":
        from ..domain.completed_trades import TRADE_TYPES
        choices = [(_tr(state, "trade_" + v), ("value", path, v)) for v in sorted(TRADE_TYPES)]
    elif key == "id":
        choices = [(f"{campaign_text(name, state['translator'])} [{sid}]", ("value", path, sid))
                   for sid, name in spirit_names(db.snapshot()).items()]
    elif key == "name":
        choices = [(_tr(state, "binding"), ("text", path, "binding"))]
    if key not in {"op", "state", "test", "type", "left", "right", "move", "country", "with", "counterparty"}:
        choices.append((_tr(state, "enter"), ("text", path, "scalar")))
    if key in {"with", "counterparty", "type", "definition_id"}:
        choices.append((_tr(state, "omit"), ("omit", path)))
    await _choices(context, query, choices)


async def _text_prompt(context, query, action):
    state = _admin_state(context)
    s = state["condition_editor"]
    s["input"] = action
    _set_awaiting_input(context, {"flow": "admin", "handler": "guided_condition", "input_type": "string"})
    _reset_keyboard_tokens(state, NAMESPACE)
    await _show(context, state, _tr(state, "advanced_prompt" if action[0] == "advanced" else "value_prompt"),
                [[_button(state, _tr(state, "back"), ("input_back",)),
                  _button(state, _tr(state, "help"), ("help",))]], query)


async def _restore(context, query=None, *, discard=False):
    from .admin_common import _display_input_prompt
    state = _admin_state(context)
    s = state["condition_editor"]
    if discard:
        state.pop("condition_editor")
    _reset_keyboard_tokens(state, NAMESPACE)
    state.update(s["prompt"])
    _set_awaiting_input(context, s["awaiting"])
    await _display_input_prompt(context, state, state["input_header"], query=query)


def _check_draft_limits(items):
    # Empty groups are useful transient drafts. Count their shape without
    # relaxing the authoritative validator used before Apply.
    stack = [(item, 1) for item in items if isinstance(item, dict)]
    count = 0
    while stack:
        node, depth = stack.pop()
        count += 1
        if count > MAX_NODES or depth > MAX_DEPTH:
            raise ValueError("draft limit")
        tag, data = next(iter(node.items()))
        if tag in {"all", "any"}:
            stack.extend((child, depth + 1) for child in data)
        elif tag == "not":
            stack.append((data, depth + 1))


def _replace_node(s, node):
    candidate = deepcopy(s["items"])
    _put(candidate, s["path"], node)
    _check_draft_limits(candidate)
    s["items"] = candidate


async def handle(query, params, context, db):
    try:
        await _handle(query, params, context, db)
    except (ValueError, TypeError):
        await query.answer(_tr(_admin_state(context), "invalid"), show_alert=True)


async def _handle(query, params, context, db):
    state = _admin_state(context)
    action = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    s = _live(context, db)
    if not s or not action:
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    kind, *args = action
    if kind != "help":
        _clear_awaiting_input(context)
    if kind in {"open", "page", "visit", "up", "form_back"}:
        if kind == "visit":
            s["path"] = args[0]
        elif kind == "up":
            path = s["path"]
            s["path"] = path[:-2] if len(path) > 1 and isinstance(path[-1], int) and isinstance(path[-2], str) else path[:-1]
            if not path:
                await _restore(context, query)
                return
        await render(context, query=query, page=args[0] if kind == "page" else 0)
    elif kind == "discard_form":
        s.pop("form", None)
        await render(context, query=query)
    elif kind == "leave":
        await _restore(context, query)
    elif kind == "cancel":
        await _restore(context, query, discard=True)
    elif kind == "apply":
        try:
            normalize_conditions(s["items"], global_only=s["owner"].get("scope") == "global")
        except (ValueError, TypeError):
            await query.answer(_tr(state, "invalid"), show_alert=True)
            return
        await _apply(context, db, query)
    elif kind == "kinds":
        tags = ("all", "any", "not", *TEMPLATES)
        if s["owner"].get("scope") == "global":
            tags = ("all", "any", "not", "compare", "spirit")
        await _choices(context, query, [(_tr(state, tag), ("new", tag)) for tag in tags], back=("open",))
    elif kind == "new":
        tag = args[0]
        if tag in {"all", "any", "not"}:
            node = {tag: {"all": []} if tag == "not" else []}
            _append(s, node)
            await render(context, query=query)
        else:
            s["form"] = {tag: deepcopy(TEMPLATES[tag])}
            if tag == "compare" and s["owner"].get("scope") == "global":
                s["form"][tag]["left"] = {"global": "tension"}
            s["form_new"] = True
            await _form(context, query)
    elif kind == "edit":
        node = _node(s["items"], s["path"])
        if isinstance(node, str):
            await _text_prompt(context, query, ("advanced",))
        else:
            s["form"], s["form_new"] = deepcopy(node), False
            await _form(context, query)
    elif kind in {"form", "input_back"}:
        if kind == "input_back" and s.get("input", (None,))[0] == "advanced":
            await render(context, query=query)
        else:
            await _form(context, query)
    elif kind == "field":
        await _field(context, db, query, args[0])
    elif kind == "choices":
        await _choices(context, query, args[0], page=args[1], back=args[2])
    elif kind in {"value", "omit"}:
        path = args[0]
        if kind == "omit":
            _node(_form_data(s), path[:-1]).pop(path[-1], None)
        else:
            value = args[1]
            if path[-1] == "id" and value not in spirit_names(db.snapshot()):
                raise ValueError("Spirit selection expired")
            if path[-1] in {"country", "with", "counterparty"} and isinstance(value, dict) and "fixed" in value:
                from ..domain.wars import NON_PLAYER_COUNTRY
                if value["fixed"] not in db.snapshot()["countries"] and not (
                        path[-1] == "with" and value["fixed"] == NON_PLAYER_COUNTRY):
                    raise ValueError("country selection expired")
            _put(_form_data(s), path, value)
        # Resource operands have two separately guided fields.
        await _form(context, query)
    elif kind == "operand":
        path, operand = args
        if operand == "resource":
            if "resource" not in _node(_form_data(s), path):
                _put(_form_data(s), path, {"resource": {"country": "acting", "name": "money"}})
            await _choices(context, query, [(_tr(state, key), ("field", path + ("resource", key))) for key in ("country", "name")])
        elif operand in {"current", "source", "since_source"}:
            _put(_form_data(s), path, {"move": operand})
            await _form(context, query)
        else:
            await _text_prompt(context, query, ("text", path, operand))
    elif kind == "test":
        data = _form_data(s)
        test = args[0]
        replacement = {"country": data["country"], "test": test}
        if test != "total_count":
            replacement["number"] = data.get("number", 1)
            if "definition_id" in data:
                replacement["definition_id"] = data["definition_id"]
        if test in {"count", "total_count"}:
            replacement.update(op=data.get("op", ">="), value=data.get("value", 0))
        if test == "used_in_move":
            replacement["move"] = data.get("move", {"move": "current"})
        s["form"] = {"decision": replacement}
        await _form(context, query)
    elif kind == "save_form":
        try:
            normalize_conditions([s["form"]], global_only=s["owner"].get("scope") == "global")
        except (ValueError, TypeError):
            await query.answer(_tr(state, "invalid"), show_alert=True)
            return
        if s["form_new"]:
            _append(s, deepcopy(s["form"]))
        else:
            _replace_node(s, deepcopy(s["form"]))
        s.pop("form")
        await render(context, query=query)
    elif kind == "group":
        node = _node(s["items"], s["path"])
        _replace_node(s, {args[0]: next(iter(node.values()))})
        await render(context, query=query)
    elif kind == "wrap":
        node = _node(s["items"], s["path"])
        _replace_node(s, {args[0]: node if args[0] == "not" else [node]})
        await render(context, query=query)
    elif kind == "remove":
        path = s["path"]
        # NOT has exactly one child. Removing it also removes every enclosing
        # NOT in a direct chain, so no malformed empty NOT can remain.
        while path[-1] == "not":
            path = path[:-1]
        del _node(s["items"], path[:-1])[path[-1]]
        s["path"] = path[:-2] if len(path) > 1 and isinstance(path[-2], str) else path[:-1]
        await render(context, query=query)
    elif kind in {"text", "advanced"}:
        await _text_prompt(context, query, action)
    elif kind == "help":
        _reset_keyboard_tokens(state, NAMESPACE)
        from .admin_help import render_admin_help
        back = _button(state, _tr(state, "back"), ("resume",)).callback_data
        await render_admin_help(query, state["translator"], "guided_conditions",
                                back_callback=back, context=context, global_only=s["owner"].get("scope") == "global")
    elif kind == "resume":
        if s.get("input"):
            await _text_prompt(context, query, s["input"])
        elif s.get("form"):
            await _form(context, query)
        else:
            await render(context, query=query)
    elif kind == "inspect":
        _reset_keyboard_tokens(state, NAMESPACE)
        raw = json.dumps(_node(s["items"], s["path"]), ensure_ascii=False, indent=2)
        page = args[0]
        rows = [[_button(state, str(p + 1), ("inspect", p)) for p in range(max(0, page - 2), min((len(raw) - 1) // 450 + 1, page + 3))],
                [_button(state, _tr(state, "back"), ("open",))]]
        await _show(context, state, "<pre>" + escape(raw[page * 450:(page + 1) * 450]) + "</pre>", rows, query)


def _append(s, node):
    candidate = deepcopy(s["items"])
    parent = _node(candidate, s["path"])
    if isinstance(parent, dict):
        parent = parent[next(iter(parent))]
    parent.append(node)
    _check_draft_limits(candidate)
    s["items"] = candidate


async def apply_input(context, db, value, message):
    state = _admin_state(context)
    s = _live(context, db)
    if not s:
        _clear_awaiting_input(context)
        await message.reply_text(_tr(state, "stale"))
        return
    action = s["input"]
    try:
        if not value.strip():
            raise ValueError("empty input")
        if action[0] == "advanced":
            entries = parse_conditions(value, global_only=s["owner"].get("scope") == "global")
            if not s["path"]:
                s["items"] = entries
            elif len(entries) == 1:
                _replace_node(s, entries[0])
            else:
                raise ValueError("one node required")
        else:
            _, path, mode = action
            text = value.strip()
            if not text:
                raise ValueError("empty")
            if mode in {"number", "global", "binding"}:
                parsed: Any = {mode: json.loads(text) if mode == "number" else text}
            elif path[-1] in {"number", "moves", "value"}:
                parsed = int(text)
            else:
                parsed = text
            # Validate the entire candidate before replacing a scalar field.
            candidate = deepcopy(s["form"])
            _put(next(iter(candidate.values())), path, parsed)
            normalize_conditions([candidate], global_only=s["owner"].get("scope") == "global")
            s["form"] = candidate
    except (ValueError, TypeError, KeyError):
        await message.reply_text(_tr(state, "invalid"))
        return
    s.pop("input", None)
    if action[0] == "advanced":
        await render(context)
    else:
        await _form(context)


async def _apply(context, db, query):
    """Reuse the original editor's field validation and continuation."""
    from .admin_decisions import _apply_control_decision_conditions
    from .admin_decision_branches import _apply_control_decision_branch_conditions
    from .admin_campaign_effects import _apply_campaign_effect_conditions
    from .admin_campaign_modifiers import _apply_campaign_modifier_conditions
    from .admin_triggers import apply_trigger_input
    state = _admin_state(context)
    s = state["condition_editor"]
    handlers = {"control_decision_conditions": _apply_control_decision_conditions,
                "control_decision_branch_conditions": _apply_control_decision_branch_conditions,
                "campaign_effect_conditions": _apply_campaign_effect_conditions,
                "campaign_modifier_conditions": _apply_campaign_modifier_conditions,
                "trigger_input": apply_trigger_input}
    text = "tree:" + json.dumps(s["items"], ensure_ascii=False)
    _set_awaiting_input(context, s["awaiting"])
    state.update(s["prompt"])
    await handlers[s["awaiting"]["handler"]](context, db, text, query.message)
    if (s["target"].get("conditions", []) == s["items"]
            and context.user_data.get("awaiting_input") != s["awaiting"]):
        state.pop("condition_editor", None)
        _reset_keyboard_tokens(state, NAMESPACE)


RESULT_NAMESPACE = "condition_pages"


def bounded_page(context, state, text, markup):
    """Keep existing field/continuation controls usable for maximum-size trees."""
    from ..presentation import paginate_html
    pages = paginate_html(text, limit=3300)
    _reset_keyboard_tokens(state, RESULT_NAMESPACE)
    if len(pages) == 1:
        return text, markup
    state["condition_pages"] = {"pages": pages, "markup": markup,
                                "db": context.application.bot_data["db"]}
    return _result_page(state, 0)


def _result_page(state, page):
    result = state["condition_pages"]
    _reset_keyboard_tokens(state, RESULT_NAMESPACE)
    navigation = []
    for target, label in ((page - 1, "‹"), (page + 1, "›")):
        if 0 <= target < len(result["pages"]):
            token = _register_keyboard_token(state, RESULT_NAMESPACE, target)
            navigation.append(Button(label, callback_data=f"admin:conditions_page:{token}"))
    text = result["pages"][page] + f"\n\n{page + 1}/{len(result['pages'])}"
    return text, Markup([navigation, *result["markup"].inline_keyboard])


async def handle_page(query, params, context, db):
    state = _admin_state(context)
    page = _resolve_keyboard_token(context, RESULT_NAMESPACE, params[0]) if len(params) == 1 else None
    result = state.get("condition_pages")
    if page is None or not result or result["db"] is not db:
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    text, markup = _result_page(state, page)
    await _show(context, state, text, list(markup.inline_keyboard), query)
