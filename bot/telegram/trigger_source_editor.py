"""Guided source drafts over the existing Trigger schema and save boundary."""
from __future__ import annotations

from copy import deepcopy
from html import escape
from typing import Mapping
from uuid import uuid4

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup

from ..campaign_localization import campaign_text
from ..domain.moves import current_move
from ..domain.triggers import (COUNTER_KINDS, RESOURCE_SOURCES, TRANSITION_KINDS,
                               normalize_source, source_candidates)
from ..presentation import paginate_html
from ..utils import format_resource_label
from .admin_common import (_admin_state, _clear_awaiting_input, _register_keyboard_token,
                           _reset_keyboard_tokens, _resolve_keyboard_token, _store_message_context)
from .common import _set_awaiting_input

NAMESPACE = "trigger_source_editor"
PREFIX = "admin:triggers:guided"
KINDS = ("opening_move", "spirit_changed", "spirit_tick", "world_war_changed",
         "war_started", "war_ended", "world_war_war_active", "war_duration",
         "wt_threshold_fired", "resource_gain", "construction_count", "completed_trade_count")
WAR_KINDS = {"war_started", "war_ended", "world_war_war_active", "war_duration"}
MULTIPLE = {"source_kinds", "types"}
PAGE_SIZE = 6


def _tr(state, key, **values):
    return state["translator"]("trigger_source_editor", key, **values)


def _button(state, key, action, *, label=None):
    token = _register_keyboard_token(state, NAMESPACE, action)
    return Button(label if label is not None else _tr(state, key), callback_data=f"{PREFIX}:{token}")


def _record(db, owner):
    return db.snapshot().get("trigger_definitions", {}).get(owner.get("id"))


def _live(context, db):
    state = _admin_state(context)
    s = state.get(NAMESPACE)
    owner = state.get("trigger_draft")
    if not s or s["db"] is not db or owner is not s["owner"] or owner != s["baseline"]:
        return None
    record = _record(db, owner)
    if (record != s["record"] or owner.get("revision") is not None and
            (record is None or record.get("revision") != owner["revision"])):
        return None
    return s


async def begin(query, context, db):
    state = _admin_state(context)
    owner = state.get("trigger_draft")
    if not isinstance(owner, dict):
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    if not _live(context, db):
        state[NAMESPACE] = {"db": db, "owner": owner, "baseline": deepcopy(owner),
                            "record": deepcopy(_record(db, owner)),
                            "form": deepcopy(owner.get("source", {}))}
    # A stale saved draft cannot be renewed simply by reopening the form.
    if not _live(context, db):
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    await render(context, query)


async def _show(context, text, rows, query=None):
    if query:
        _store_message_context(_admin_state(context), query)
        await query.edit_message_text(text, reply_markup=Markup(rows), parse_mode="HTML")
    else:
        await context.bot.edit_message_text(**_admin_state(context)["message_context"],
                                            text=text, reply_markup=Markup(rows), parse_mode="HTML")


def _template(kind, country):
    fields = {
        "opening_move": {"move": 1},
        "spirit_changed": {"spirit_id": "", "active": True},
        "spirit_tick": {"spirit_id": "", "anchor": "campaign", "first_move": 1, "interval_moves": 1},
        "world_war_changed": {"to": 1},
        "war_duration": {"minimum_moves": 1, "repeat": "once_per_war"},
        "wt_threshold_fired": {"threshold": ""},
        "resource_gain": {"resource": "", "pool": "regular", "accumulation": "positive_applied_per_move",
                          "source_kinds": ["production"], "threshold": 1, "repeat": "each_threshold"},
        "construction_count": {"types": ["factories"], "threshold": 1, "repeat": "each_threshold"},
        "completed_trade_count": {"types": ["standard"], "threshold": 1, "repeat": "each_threshold"},
    }
    return {"kind": kind, "country": country, **deepcopy(fields.get(kind, {}))}


def _fields(form):
    if form.get("kind") == "decision_used":
        return []
    fields = [k for k in form if k != "kind"]
    if form.get("kind") in WAR_KINDS and "with" not in fields:
        fields.append("with")
    if form.get("kind") == "completed_trade_count" and "counterparty" not in fields:
        fields.append("counterparty")
    if form.get("kind") in TRANSITION_KINDS and "repeat" not in fields:
        fields.append("repeat")
    return fields


def _label(state, key, value):
    if value is None or value == "":
        return _tr(state, "omitted")
    if isinstance(value, list):
        return ", ".join(_label(state, key, v) for v in value)
    if key in {"country", "with", "counterparty"}:
        if value == "Non-player country":
            return _tr(state, "non_player_country")
        return campaign_text(value, state["translator"])
    if key in {"kind", "pool", "accumulation", "anchor", "repeat", "source_kinds", "types"}:
        return _tr(state, str(value))
    if key == "active":
        return _tr(state, "active_yes" if value else "active_no")
    if key == "to":
        return _tr(state, "world_on" if value else "world_off")
    if key == "resource":
        return format_resource_label(value, translator=state["translator"])
    if key == "spirit_id":
        spirit = state[NAMESPACE]["db"].snapshot().get("spirits", {}).get(value)
        if isinstance(spirit, Mapping):
            return campaign_text(spirit.get("name", value), state["translator"]) + f" [{value}]"
    return str(value)


async def render(context, query=None):
    state = _admin_state(context)
    s = state[NAMESPACE]
    _clear_awaiting_input(context)
    s.pop("input", None)
    _reset_keyboard_tokens(state, NAMESPACE)
    form = s["form"]
    rows = [[_button(state, "kind", ("kinds",))]]
    rows += [[_button(state, key, ("field", key), label=(_tr(state, key) + ": " +
              _label(state, key, form.get(key)))[:90])] for key in _fields(form)]
    if form.get("kind") in KINDS:
        rows.append([_button(state, "preview", ("preview", 0)), _button(state, "apply", ("apply",))])
    rows += [[_button(state, "back", ("leave",)), _button(state, "cancel", ("cancel",))],
             [_button(state, "help", ("help",))]]
    await _show(context, _tr(state, "heading") + "\n" + escape(_label(state, "kind", form.get("kind"))) +
                "\n" + _tr(state, "draft_only"), rows, query)


def _options(db, form, key):
    snapshot = db.snapshot()
    kind = form.get("kind")
    if key in {"country", "counterparty", "with"}:
        values = sorted(snapshot.get("countries", {}))
        if key == "with" and "Non-player country" not in values:
            values.append("Non-player country")
        return values
    if key == "spirit_id":
        return sorted(sid for sid, s in snapshot.get("spirits", {}).items()
                      if isinstance(s, Mapping) and s.get("country") == form.get("country"))
    if key == "resource":
        country = snapshot.get("countries", {}).get(form.get("country"), {})
        return sorted(set(country.get("resources", {})) | set(country.get("extra_resources", {})))
    if key == "threshold" and kind == "wt_threshold_fired":
        return sorted(snapshot.get("wt_thresholds", {}))
    if key == "pool":
        return ["regular", "aggregate", "cap_exempt"] if form.get("resource") in {"divisions", "ships"} else ["regular"]
    if key == "accumulation":
        return ["positive_applied_per_move", "positive_requested_per_move"]
    if key == "source_kinds":
        return sorted(RESOURCE_SOURCES)
    if key == "types":
        return (["factories", "military_factories", "shipyards"] if kind == "construction_count" else
                ["standard", "silent", "peace"])
    if key == "anchor":
        return ["campaign", "activation"]
    if key == "active":
        return [True, False]
    if key == "to":
        return [0, 1]
    if key == "repeat":
        return (["once"] if kind in TRANSITION_KINDS else ["once_per_war", "each_move"] if kind == "war_duration"
                else ["once", "each_threshold"])
    return None


def _validate_refs(db, source):
    # The application service remains authoritative at final Save. These current
    # selector memberships also reject references removed while a form is open.
    for key in ("country", "spirit_id", "resource", "with", "counterparty"):
        if key in source and source[key] not in _options(db, source, key):
            raise ValueError("expired reference")
    if source["kind"] == "wt_threshold_fired" and source["threshold"] not in _options(db, source, "threshold"):
        raise ValueError("expired threshold")


async def _choices(context, key, query=None, page=0):
    state = _admin_state(context)
    form = state[NAMESPACE]["form"]
    _clear_awaiting_input(context)
    state[NAMESPACE].pop("input", None)
    _reset_keyboard_tokens(state, NAMESPACE)
    options = list(KINDS) if key == "kind" else _options(state[NAMESPACE]["db"], form, key)
    page = min(max(0, page), max(0, (len(options) - 1) // PAGE_SIZE))
    rows = []
    for value in options[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]:
        selected = key in MULTIPLE and value in form.get(key, [])
        label = ("✓ " if selected else "") + _label(state, key, value)
        rows.append([_button(state, key, ("value", key, value), label=label[:90])])
    nav = [_button(state, "back", ("choices", key, p), label=label)
           for p, label in ((page - 1, "‹"), (page + 1, "›")) if 0 <= p * PAGE_SIZE < len(options)]
    if nav:
        rows.append(nav)
    if key in {"with", "counterparty"} or key == "repeat" and form.get("kind") in TRANSITION_KINDS:
        rows.append([_button(state, "omit", ("omit", key))])
    rows.append([_button(state, "done" if key in MULTIPLE else "back", ("open",)),
                 _button(state, "help", ("help", key, page))])
    await _show(context, _tr(state, key) + "\n" + _tr(state, "multi_hint" if key in MULTIPLE else "choose"), rows, query)


def _number_minimum(form, key):
    return 0 if (key == "first_move" and form.get("kind") == "spirit_tick"
                 and form.get("anchor") == "activation") else 1


async def _prompt(context, key, query=None):
    state = _admin_state(context)
    s = state[NAMESPACE]
    s["input"] = key
    s["awaiting"] = {"flow": "admin", "handler": "trigger_source_field", "input_type": "string", "token": uuid4().hex}
    _set_awaiting_input(context, s["awaiting"])
    _reset_keyboard_tokens(state, NAMESPACE)
    prompt = "activation_offset_prompt" if _number_minimum(s["form"], key) == 0 else "number_prompt"
    await _show(context, _tr(state, prompt, field=_tr(state, key)),
                [[_button(state, "back", ("open",)), _button(state, "help", ("help",))]], query)


def preview_lines(db, state, source, owner):
    """Snapshot explanation only; never dispatch facts or advance counter cursors."""
    from .admin_triggers import _counter_lines
    source = normalize_source(source)
    snapshot = db.snapshot()
    lines = [_tr(state, "preview_heading"), _tr(state, "prospective"), _tr(state, "rule_" + source["kind"])]
    lines += [escape(_tr(state, key) + ": " + _label(state, key, value)) for key, value in source.items()]
    try:
        _validate_refs(db, source)
        lines.append(_tr(state, "references_ok"))
    except ValueError:
        lines.append(_tr(state, "references_missing"))
    lines.append(_tr(state, "snapshot", move=current_move(snapshot),
                     world=snapshot.get("world_war", 0), enabled=_tr(state, "yes" if owner.get("enabled") else "no")))
    if source["kind"] in {"spirit_changed", "spirit_tick"}:
        spirit = snapshot.get("spirits", {}).get(source["spirit_id"], {})
        anchor = snapshot.get("spirit_timer_anchors", {}).get(source["spirit_id"], {}).get("move")
        lines.append(_tr(state, "spirit_state", active=_tr(state, "yes" if spirit.get("active") else "no"),
                         anchor=anchor if anchor is not None else "–"))
    if source["kind"] in {"opening_move", "spirit_tick", "war_duration"}:
        matches = list(source_candidates(snapshot, {"source": source},
                       {"kind": "move_opened", "id": "preview", "move": current_move(snapshot)}))
        lines.append(_tr(state, "timing_matches", count=len(matches)))
    if source["kind"] in WAR_KINDS:
        from ..domain.triggers import _active_wars
        lines.append(_tr(state, "matching_wars", count=len(list(_active_wars(snapshot, source)))))
    if source["kind"] == "wt_threshold_fired":
        lines.append(_tr(state, "wt_consumed", consumed=_tr(state, "yes" if source["threshold"] in
                                                           snapshot.get("wt_threshold_receipts", {}) else "no")))
    definition_id = owner.get("id")
    saved = snapshot.get("trigger_definitions", {}).get(definition_id, {})
    progress = snapshot.get("trigger_counter_progress", {}).get(definition_id)
    if source["kind"] in COUNTER_KINDS:
        lines.extend(_counter_lines(db, state, source, definition_id))
        if saved.get("source") == source:
            lines.append(state["translator"]("triggers", "counter_current_coverage",
                         event_coverage=escape(snapshot["event_fact_coverage"]["status"]),
                         trade_coverage=escape(snapshot["completed_trade_coverage"]["status"])))
        if saved.get("source") != source:
            lines.append(_tr(state, "prospective_cursor", event=snapshot.get("sequence", {}).get("event_fact_id", 0),
                             trade=snapshot.get("sequence", {}).get("trade_completion_id", 0)))
    if isinstance(progress, Mapping) and saved.get("source") != source:
        lines.append(_tr(state, "prior_progress", total=progress["total"], remainder=progress["remainder"],
                         move=progress["move"] or "–", event=progress["cutover_event_fact_id"],
                         trade=progress["cutover_trade_sequence"]))
    receipts = [o for o in snapshot.get("trigger_occurrences", {}).values() if isinstance(o, Mapping)
                and o.get("trigger", {}).get("id") == definition_id and o.get("source", {}).get("kind") == source["kind"]]
    once = any(o["source"].get("id") == "once" for o in receipts)
    lines.append(_tr(state, "receipts", count=len(receipts), consumed=_tr(state, "yes" if once else "no")))
    lines.append(_tr(state, "conditions_note"))
    return lines


async def _preview(context, query, page):
    state = _admin_state(context)
    s = state[NAMESPACE]
    pages = paginate_html("\n\n".join(preview_lines(s["db"], state, s["form"], s["owner"])), limit=3200)
    page = min(max(0, page), len(pages) - 1)
    _reset_keyboard_tokens(state, NAMESPACE)
    nav = [_button(state, "back", ("preview", p), label=label) for p, label in ((page - 1, "‹"), (page + 1, "›"))
           if 0 <= p < len(pages)]
    rows = [nav] if nav else []
    rows.append([_button(state, "back", ("open",))])
    await _show(context, pages[page] + f"\n\n{page + 1}/{len(pages)}", rows, query)


async def handle(query, params, context, db):
    state = _admin_state(context)
    s = _live(context, db)
    action = _resolve_keyboard_token(context, NAMESPACE, params[0]) if len(params) == 1 else None
    if not s or not action:
        await query.answer(_tr(state, "stale"), show_alert=True)
        return
    try:
        await _handle(query, action, context, db, s)
    except (ValueError, TypeError, KeyError):
        await query.answer(_tr(state, "invalid"), show_alert=True)


async def _handle(query, action, context, db, s):
    from .admin_triggers import _editor
    state = _admin_state(context)
    kind, *args = action
    if kind != "help":
        _clear_awaiting_input(context)
    if kind == "open":
        await render(context, query)
    elif kind == "kinds":
        await _choices(context, "kind", query)
    elif kind == "choices":
        await _choices(context, args[0], query, args[1])
    elif kind == "field":
        if _options(db, s["form"], args[0]) is None:
            await _prompt(context, args[0], query)
        else:
            await _choices(context, args[0], query)
    elif kind in {"value", "omit"}:
        key = args[0]
        candidate = deepcopy(s["form"])
        if kind == "omit":
            candidate.pop(key, None)
        else:
            value = args[1]
            options = list(KINDS) if key == "kind" else _options(db, candidate, key)
            if value not in options:
                raise ValueError("expired selection")
            if key == "kind":
                if candidate.get("kind") != value:
                    candidate = _template(value, candidate.get("country", ""))
            elif key in MULTIPLE:
                values = candidate.get(key, [])
                candidate[key] = sorted(v for v in values if v != value) if value in values else sorted([*values, value])
            else:
                candidate[key] = value
        # Incomplete forms remain editable; Apply always uses normalize_source.
        s["form"] = candidate
        if key in MULTIPLE:
            await _choices(context, key, query)
        else:
            await render(context, query)
    elif kind == "preview":
        await _preview(context, query, args[0])
    elif kind == "help":
        _reset_keyboard_tokens(state, NAMESPACE)
        back = ("resume",) if s.get("input") else (("choices", args[0], args[1]) if args else ("open",))
        await _show(context, _tr(state, "help_text"), [[_button(state, "back", back)]], query)
    elif kind == "resume":
        await _prompt(context, s["input"], query)
    elif kind in {"leave", "cancel"}:
        _reset_keyboard_tokens(state, NAMESPACE)
        if kind == "cancel":
            state.pop(NAMESPACE)
        await _editor(query, context, db, state)
    elif kind == "apply":
        source = normalize_source(s["form"])
        # Match the service's compatibility allowance for an unchanged source on
        # a disabled definition whose old reference no longer exists.
        if not (s["record"] and not s["owner"]["enabled"] and source == s["record"]["source"]):
            _validate_refs(db, source)
        s["owner"]["source"] = source
        if source["kind"] == "decision_used":
            s["owner"].setdefault("delay_moves", 1)
        else:
            s["owner"].pop("delay_moves", None)
        state.pop(NAMESPACE)
        _reset_keyboard_tokens(state, NAMESPACE)
        await _editor(query, context, db, state)


async def apply_input(context, db, value, message):
    state = _admin_state(context)
    s = _live(context, db)
    if not s or not s.get("input") or context.user_data.get("awaiting_input") != s.get("awaiting"):
        _clear_awaiting_input(context)
        await message.reply_text(_tr(state, "stale"))
        return
    try:
        number = int(value)
        if number < _number_minimum(s["form"], s["input"]):
            raise ValueError("below minimum")
    except (ValueError, TypeError):
        error = "invalid_activation_offset" if _number_minimum(s["form"], s["input"]) == 0 else "invalid_number"
        await message.reply_text(_tr(state, error))
        return
    s["form"][s["input"]] = number
    await render(context)
