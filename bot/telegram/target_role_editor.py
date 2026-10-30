"""Tokenized bilingual role-label drafts; parent editors own definition saves."""
from copy import deepcopy
from html import escape

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from ..domain.target_slots import normalize_target_slots
from ..domain.resolutions import localized
from ..presentation import paginate_html
from .admin_common import (_admin_state, _clear_awaiting_input, _register_keyboard_token,
                           _reset_keyboard_tokens, _resolve_keyboard_token, _store_message_context)
from .common import _set_awaiting_input
from .target_presentation import binding_labels, bound_preview

NAMESPACE = "target_roles"


def _tr(state, key, **values):
    return state["translator"]("target_roles", key, **values)


def _button(state, key, action, *, label=None):
    token = _register_keyboard_token(state, NAMESPACE, action)
    return Button(label or _tr(state, key), callback_data=f"admin:target_roles:{token}")


def _target(owner, kind):
    return owner["action"] if kind == "trigger" else owner


def _record(db, s):
    if s["kind"] == "trigger":
        return db.snapshot().get("trigger_definitions", {}).get(s["owner"].get("id"))
    return next((d for d in db.list_control_decisions(s["country"])
                 if d.get("id") == s["owner"].get("id")), None)


def _live(context, db):
    state = _admin_state(context)
    s = state.get(NAMESPACE)
    if not s or s["db"] is not db:
        return None
    owner = state.get("trigger_draft" if s["kind"] == "trigger" else "pending_decision")
    if owner is not s["owner"] or owner != s["baseline"] or state.get("country") != s["country"]:
        return None
    record = _record(db, s)
    if record != s["record"] or (owner.get("revision") is not None and
            (not record or owner["revision"] != record.get("revision"))):
        return None
    return s


def controls(context, db, owner, kind):
    state = _admin_state(context)
    if not _target(owner, kind).get("target_slots"):
        return []
    s = _live(context, db)
    if not s or s["owner"] is not owner:
        s = {"db": db, "owner": owner, "kind": kind, "country": state.get("country"),
             "baseline": deepcopy(owner), "form": deepcopy(_target(owner, kind)["target_slots"])}
        s["record"] = deepcopy(_record(db, s))
        state[NAMESPACE] = s
    _reset_keyboard_tokens(state, NAMESPACE)
    return [[_button(state, "edit", ("open", 0)), _button(state, "preview", ("preview", 0))]]


async def _show(context, text, rows, query=None):
    state = _admin_state(context)
    from .condition_editor import bounded_page
    text, markup = bounded_page(context, state, text, Markup(rows))
    if query:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode="HTML", reply_markup=markup)
    else:
        await context.bot.edit_message_text(**state["message_context"], text=text,
                                            parse_mode="HTML", reply_markup=markup)


async def render(context, query=None, page=0):
    state = _admin_state(context)
    s = state[NAMESPACE]
    _clear_awaiting_input(context)
    s.pop("input", None)
    _reset_keyboard_tokens(state, NAMESPACE)
    labels = binding_labels(s["form"], state["translator"])
    names = list(labels)
    page = max(0, min(page, (len(names) - 1) // 4))
    s["page"] = page
    rows = []
    lines = [_tr(state, "heading"), _tr(state, "draft")]
    for binding in names[page * 4:page * 4 + 4]:
        slot = next(slot for slot in s["form"] if binding in slot["bindings"])
        lines.append(f"<b>{escape(labels[binding])}</b> [<code>{escape(binding)}</code>]")
        for language in ("en", "uk"):
            value = slot.get("labels", {}).get(binding, {}).get(language, "—")
            lines.append(f"{language.upper()}: {escape(value)}")
        rows.append([_button(state, "edit", ("field", binding, language),
            label=f"{labels[binding][:35]} · {language.upper()}") for language in ("en", "uk")])
    rows.append([_button(state, "page", ("open", p), label=str(p + 1))
                 for p in range(max(0, page - 1), min((len(names) + 3) // 4, page + 2))])
    rows += [[_button(state, "apply", ("apply",)), _button(state, "preview", ("preview", 0))],
             [_button(state, "back", ("leave",)), _button(state, "cancel", ("cancel",))],
             [_button(state, "help", ("help",))]]
    await _show(context, "\n".join(lines), rows, query)


async def _prompt(context, query=None):
    state = _admin_state(context)
    binding, language = state[NAMESPACE]["input"]
    _set_awaiting_input(context, {"flow": "admin", "handler": "target_role_label", "input_type": "string"})
    _reset_keyboard_tokens(state, NAMESPACE)
    await _show(context, _tr(state, "prompt", binding=escape(binding), label_language=language.upper()),
        [[_button(state, "back", ("open", state[NAMESPACE]["page"])),
          _button(state, "help", ("help",)), _button(state, "cancel", ("cancel",))]], query)


def _bundles(s, translate):
    target = _target(s["owner"], s["kind"])
    language = getattr(translate, "language", "en")
    if s["kind"] == "trigger":
        return [(f"{index + 1}. " + localized(option["label"], language), option["effects"])
                for index, stage in enumerate(target.get("stages", [])) for option in stage["options"]]
    bundles = [("", target.get("resolution_effects") or [])]
    bundles += [(localized(option["label"], language), option["effects"])
                for option in (target.get("player_branch") or {}).get("options", [])]
    bundles += [(translate("resolution", "edit_accept" if key == "accept_effects" else "edit_decline", stage=index + 1), stage[key])
                for index, stage in enumerate(target.get("approval_stages") or [])
                for key in ("accept_effects", "decline_effects")]
    return bundles


async def _leave(query, context, db, s):
    if s["kind"] == "trigger":
        from .admin_triggers import _slots
        await _slots(query, context, _admin_state(context))
    else:
        from .admin_decision_slots import render_editor
        await render_editor(context, _admin_state(context), db, query=query)


async def handle(query, params, context, db):
    state = _admin_state(context)
    s = _live(context, db)
    action = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    if not s or not action:
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    kind, *args = action
    if kind != "help":
        _clear_awaiting_input(context)
    if kind == "open":
        await render(context, query, args[0])
    elif kind == "field":
        s["input"] = tuple(args)
        await _prompt(context, query)
    elif kind == "help":
        _reset_keyboard_tokens(state, NAMESPACE)
        await _show(context, _tr(state, "help_text"), [[_button(state, "back", ("resume",))]], query)
    elif kind == "resume":
        if "input" in s:
            await _prompt(context, query)
        else:
            await render(context, query, s.get("page", 0))
    elif kind == "preview":
        _reset_keyboard_tokens(state, NAMESPACE)
        try:
            groups = []
            for title, bundle in _bundles(s, state["translator"]):
                preview = bound_preview(bundle, s["form"], state["translator"])
                if preview:
                    groups.append((f"<b>{escape(title)}</b>\n" if title else "") + preview)
            text = "\n\n".join(groups) or _tr(state, "empty")
        except (ValueError, TypeError, KeyError):
            text = _tr(state, "invalid_preview")
        pages = paginate_html(text, limit=3000)
        page = max(0, min(args[0], len(pages) - 1))
        rows = [[_button(state, "page", ("preview", p), label=str(p + 1))
                 for p in range(max(0, page - 1), min(len(pages), page + 2))]]
        rows.append([_button(state, "back", ("open", s.get("page", 0)))])
        await _show(context, pages[page], rows, query)
    elif kind in {"apply", "cancel", "leave"}:
        if kind == "apply":
            _target(s["owner"], s["kind"])["target_slots"] = normalize_target_slots(s["form"])
        if kind != "leave":
            state.pop(NAMESPACE, None)
        await _leave(query, context, db, s)


async def apply_input(context, db, value, message):
    state = _admin_state(context)
    s = _live(context, db)
    awaiting = context.user_data.get("awaiting_input", {})
    if (not s or "input" not in s or awaiting.get("handler") != "target_role_label"
            or not state.get("keyboard_tokens", {}).get(NAMESPACE, {}).get("values")):
        _clear_awaiting_input(context)
        await message.reply_text(_tr(state, "stale"))
        return
    binding, language = s["input"]
    candidate = deepcopy(s["form"])
    slot = next(slot for slot in candidate if binding in slot["bindings"])
    if value == "-":
        texts = slot.get("labels", {}).get(binding, {})
        texts.pop(language, None)
        if not texts:
            slot.get("labels", {}).pop(binding, None)
        if not slot.get("labels"):
            slot.pop("labels", None)
    else:
        slot.setdefault("labels", {}).setdefault(binding, {})[language] = value
    try:
        s["form"] = normalize_target_slots(candidate)
    except ValueError:
        await message.reply_text(_tr(state, "invalid"))
        return
    await render(context, page=s["page"])
