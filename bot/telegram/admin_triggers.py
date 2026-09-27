"""Admin authoring and persisted diagnostics for Control Decision triggers."""
from __future__ import annotations

from copy import deepcopy
from html import escape
import re
from typing import Any, Mapping
from uuid import uuid4

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..application.triggers import TriggerService
from ..domain.decision_branches import normalize_player_branch_effects
from ..domain.target_slots import normalize_target_slots, validate_slot_effects
from ..domain.triggers import TriggerError, normalize_definition, normalize_occurrence
from .admin_common import (_admin_state, _build_list_keyboard, _clear_awaiting_input,
                           _display_input_prompt, _resolve_keyboard_token, _store_message_context)
from .admin_help import render_admin_help
from .admin_primitives import (parse_branch_effects, parse_conditions,
                               render_conditions_html, render_effects_html)
from .admin_decision_bound_effects import _resources as _bound_resources
from .admin_decision_slots import _next_names
from .common import _set_awaiting_input
from .target_selectors import keyboard as selector_keyboard, resolve as resolve_selector


ROOT = "admin:triggers"


def _t(state, key, en, uk):
    return state["translator"]("triggers", key, default=en)


def _button(label, route):
    return Button(label, callback_data=f"{ROOT}:{route}")


def _markup(*rows):
    return Markup([[_button(label, route) for label, route in row] for row in rows])


def _safe(value: Any) -> str:
    return escape(str(value))


async def _alert(query, message):
    await query.answer(message, show_alert=True)


def _diagnostic(raw: Any, normalizer) -> tuple[dict | None, str]:
    try:
        value = normalizer(raw)
        return value, ""
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        return None, str(exc)


def _records(raw: Any, normalizer) -> list[tuple[str, dict | None, str]]:
    if not isinstance(raw, Mapping):
        valid, problem = _diagnostic(raw, normalizer)
        return [("collection", valid, problem or "malformed collection")]
    records = []
    for key, value in raw.items():
        valid, problem = _diagnostic(value, normalizer)
        if valid is not None and valid["id"] != key:
            problem, valid = "collection key differs from record ID", None
        records.append((str(key), valid, problem))
    return records


async def _show(query, context, state, text, markup):
    _clear_awaiting_input(context)
    _store_message_context(state, query)
    if len(text) > 4096:
        text = escape(re.sub(r"<[^>]*>", "", text)[:4000]) + "\n…"
    await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def _list(query, context, db, state, kind, page=0):
    actor = query.from_user.id
    service = TriggerService(db, config=context.application.bot_data["config"])
    collection = (service.definition_evidence(actor_user_id=actor) if kind == "definitions"
                  else service.occurrence_evidence(actor_user_id=actor))
    items = _records(collection, normalize_definition if kind == "definitions" else normalize_occurrence)
    namespace = f"{ROOT}:{kind}"
    def label(item):
        key, record, _ = item
        if record is None:
            return f"⚠️ {key[:52]}", key
        if kind == "definitions":
            icon = "✅" if record["enabled"] else "⏸️"
            return f"{icon} {record['name'][:50]}", key
        return (f"{record['status']} · {record['trigger']['name'][:32]} "
                f"N{record['source']['use_move']}→{record['due_move']}"), key
    keyboard = _build_list_keyboard(context, items, page, prefix=namespace,
                                    back_callback=ROOT, label_builder=label,
                                    empty_label=_t(state, "empty", "No records", "Немає записів"),
                                    token_prefix="tr", translate=state["translator"])
    rows = list(keyboard.inline_keyboard[:-1])
    if kind == "definitions":
        rows.append([_button(_t(state, "new", "➕ New Trigger", "➕ Новий тригер"), "new")])
    rows.append(keyboard.inline_keyboard[-1])
    heading = _t(state, "definitions", "<b>Trigger definitions</b>", "<b>Визначення тригерів</b>") if kind == "definitions" else _t(state, "occurrences", "<b>Trigger occurrences</b>", "<b>Випадки тригерів</b>")
    await _show(query, context, state, heading, Markup(rows))


def _lookup(db, kind, key):
    raw = db.snapshot().get("trigger_definitions" if kind == "definitions" else "trigger_occurrences", {})
    if not isinstance(raw, Mapping):
        return None, "malformed top-level collection"
    if key not in raw:
        return None, "Record unavailable"
    value, problem = _diagnostic(raw[key], normalize_definition if kind == "definitions" else normalize_occurrence)
    if value is not None and value["id"] != key:
        return None, "collection key differs from record ID"
    return value, problem


def _source_name(db, definition):
    source = definition["source"]
    collection = db.snapshot().get("control_decisions", {})
    decisions = collection.get(source["country"], []) if isinstance(collection, Mapping) else []
    if not isinstance(decisions, list):
        decisions = []
    match = next((item for item in decisions if isinstance(item, Mapping) and item.get("id") == source["decision_id"]), None)
    return (f"{source['country']} / #{match.get('number', '?')} {match.get('name', '?')}" if match
            else f"{source['country']} / {source['decision_id']} (missing)")


async def _definition(query, context, db, state, key):
    value, problem = _lookup(db, "definitions", key)
    state["selected_trigger"] = key
    if value is None:
        raw = db.snapshot().get("trigger_definitions", {})
        evidence = raw.get(key) if isinstance(raw, Mapping) else raw
        lines = ["<b>Malformed Trigger definition</b>", f"Key: <code>{_safe(key)}</code>",
                 f"Issue: {_safe(problem)}", f"Evidence: <code>{_safe(repr(evidence)[:1400])}</code>"]
        await _show(query, context, state, "\n".join(lines), _markup([("⬅️ Back", "definitions")]))
        return
    lines = [f"<b>{_safe(value['name'])}</b> · <code>{_safe(value['id'])}</code> · r{value['revision']}",
             _safe(_source_name(db, value)), f"Delay: {value['delay_moves']} move(s)",
             f"Status: {'enabled' if value['enabled'] else 'disabled'}",
             f"Action: {value['action']['kind']}"]
    state["selected_trigger_revision"] = value["revision"]
    rows = [[("✏️ Edit", "edit"), ("⏸️ Disable" if value["enabled"] else "▶️ Enable", "toggle")],
            [("🗑️ Delete", "delete")], [("⬅️ Back", "definitions")]]
    await _show(query, context, state, "\n".join(lines), _markup(*rows))


async def _occurrence(query, context, db, state, key):
    value, problem = _lookup(db, "occurrences", key)
    if value is None:
        raw = db.snapshot().get("trigger_occurrences", {})
        evidence = raw.get(key) if isinstance(raw, Mapping) else raw
        lines = ["<b>Malformed Trigger occurrence</b>", f"Key: <code>{_safe(key)}</code>",
                 f"Issue: {_safe(problem)}", f"Evidence: <code>{_safe(repr(evidence)[:1400])}</code>"]
    else:
        trigger, source = value["trigger"], value["source"]
        lines = [f"<b>{_safe(trigger['name'])}</b> · <code>{_safe(trigger['id'])}</code> · r{trigger['revision']}",
                 f"Occurrence: <code>{_safe(value['id'])}</code>",
                 f"Decision: {_safe(source['country'])} / #{source['decision_number']} {_safe(source['decision_name'])}",
                 f"Decision ID: <code>{_safe(source['decision_id'])}</code> · r{source['decision_revision']}",
                 f"Use ID: <code>{_safe(source['use_id'])}</code>",
                 f"Source move: {source['use_move']} · Due move: {value['due_move']}",
                 f"Status: <b>{_safe(value['status'])}</b>"]
        result = value["result"] or {}
        if result:
            lines.append(f"Result move: {_safe(result.get('move', '?'))}")
            if result.get("reason"):
                lines.append(f"Reason: {_safe(result['reason'].replace('_', ' '))}")
            if result.get("detail"):
                lines.append(f"Detail: {_safe(result['detail'])}")
            if result.get("effects"):
                lines.append("Applied effects (immediate result; the move's cap pass may constrain balances later):")
                for effect in result["effects"]:
                    if isinstance(effect, Mapping) and {"before", "after"} <= set(effect):
                        target = (f"{effect['country']}.{effect['resource']}" if "country" in effect
                                  else f"global.{effect.get('name', '?')}")
                        lines.append(f"• <code>{_safe(target)}: {_safe(effect['before'])} → {_safe(effect['after'])}</code>")
                    else:
                        lines.append(f"• <code>{_safe(effect)}</code>")
        if value["resolution_id"]:
            lines.append(f"Resolution: <code>{_safe(value['resolution_id'])}</code> (normal Phase-3 inbox)")
    await _show(query, context, state, "\n".join(lines), _markup([("⬅️ Back", "occurrences")]))


async def _editor(query, context, db, state, *, message=None):
    draft = state.get("trigger_draft")
    if not isinstance(draft, dict):
        await _alert(query, "Trigger draft expired")
        return
    source = draft.get("source") or {}
    action = draft.get("action") or {}
    lines = ["<b>Trigger editor</b>", f"Name: {_safe(draft.get('name') or '—')}",
             f"Source: {_safe(source.get('country') or '—')} / {_safe(source.get('decision_id') or '—')}",
             f"Delay: {draft.get('delay_moves', 1)} move(s)",
             f"Conditions: {len(draft.get('conditions', []))}",
             f"Action: {_safe(action.get('kind', '—'))}"]
    if draft.get("conditions"):
        lines.append(render_conditions_html(draft["conditions"], state["translator"]))
    if action.get("kind") == "effects":
        lines.append(render_effects_html(action.get("effects", []), state["translator"]))
    elif action.get("kind") == "resolution":
        lines.append(f"Stages: {len(action.get('stages', []))}")
        lines.append(f"Target slots: {len(action.get('target_slots', []))}")
    rows = [[("✏️ Name", "input:name"), ("🏳️ Source", "source")],
            [("⏱️ Delay", "input:delay"), ("🔎 Conditions", "input:conditions")],
            [("➕ Effect action", "action:effects"), ("📨 Resolution action", "action:resolution")]]
    if action.get("kind") == "effects":
        rows.append([("✏️ Effects", "input:effects")])
    elif action.get("kind") == "resolution":
        rows.append([("✏️ Title", "input:title"), ("✏️ Description", "input:description")])
        rows.append([("🧩 Stages", "stages"), ("🎯 Target slots", "slots")])
    rows.extend([[ ("💾 Save", "save")], [("❓ Help", "help:editor"), ("⬅️ Back", "definitions")]])
    text = "\n".join(lines)
    markup = _markup(*rows)
    if message is None:
        await _show(query, context, state, text, markup)
    else:
        _clear_awaiting_input(context)
        dest = state.get("message_context")
        if dest:
            await context.bot.edit_message_text(chat_id=dest["chat_id"], message_id=dest["message_id"],
                                                text=text, parse_mode=ParseMode.HTML, reply_markup=markup)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


def _new_stage(kind, country):
    scope = {"kind": "sysadmin"} if kind == "admin_approval" else {"kind": "country", "country": country}
    if kind == "choice":
        options = [{"id": "yes", "label": {"en": "Yes", "uk": "Так"}, "result": "success", "effects": []},
                   {"id": "no", "label": {"en": "No", "uk": "Ні"}, "result": "failure", "effects": []}]
    else:
        options = [{"id": "accept", "label": {"en": "Accept", "uk": "Прийняти"}, "result": "success", "effects": []},
                   {"id": "decline", "label": {"en": "Decline", "uk": "Відхилити"}, "result": "failure", "effects": []}]
    return {"id": uuid4().hex[:8], "kind": kind, "scope": scope, "options": options}


async def _stages(query, context, state):
    action = state["trigger_draft"].get("action", {})
    stages = action.get("stages", [])
    lines = ["<b>Phase-3 Resolution stages</b>"]
    rows = []
    for index, stage in enumerate(stages):
        lines.append(f"{index + 1}. {_safe(stage['kind'])} · {_safe(stage['scope'].get('country', 'SysAdmin'))}")
        for option in stage["options"]:
            lines.append(f"   {_safe(option['id'])}: {_safe(option['label']['en'])} → {_safe(option['result'])}")
            rows.append([(f"✏️ {index + 1} / {option['id']}", f"option:{index}:{option['id']}")])
            if stage["kind"] == "choice" and len(stage["options"]) > 2:
                rows.append([(f"🗑️ Remove {option['id']}", f"option_remove:{index}:{option['id']}")])
        if stage["kind"] == "choice" and len(stage["options"]) < 8:
            rows.append([("➕ Choice option", f"option_add:{index}")])
        controls = [("🏳️ Responding country", f"stage:target:{index}")] if stage["kind"] != "admin_approval" else []
        if index:
            controls.append(("⬆️", f"stage:up:{index}"))
        if index + 1 < len(stages):
            controls.append(("⬇️", f"stage:down:{index}"))
        if controls:
            rows.append(controls)
        rows.append([(f"🗑️ Remove stage {index + 1}", f"stage:remove:{index}")])
    if len(stages) < 8:
        rows.extend([[("➕ Player choice", "stage:add:choice"), ("➕ Country approval", "stage:add:country_approval")],
                     [("➕ Admin approval", "stage:add:admin_approval")]])
    rows.append([("⬅️ Back", "editor")])
    await _show(query, context, state, "\n".join(lines), _markup(*rows))


async def _option(query, context, state, index, option_id):
    stages = state["trigger_draft"]["action"]["stages"]
    if index < 0 or index >= len(stages):
        await _alert(query, "Stage unavailable")
        return
    option = next((o for o in stages[index]["options"] if o["id"] == option_id), None)
    if option is None:
        await _alert(query, "Option unavailable")
        return
    state["trigger_option"] = (index, option_id)
    lines = [f"<b>{_safe(option['label']['en'])}</b> / {_safe(option['label']['uk'])}",
             f"Result: {_safe(option['result'])}", render_effects_html(option["effects"], state["translator"])]
    rows = [[("✏️ EN | UK label", "input:option_label"), ("✏️ Effects", "input:option_effects")]]
    if state["trigger_draft"]["action"].get("target_slots"):
        rows.append([("➕ Bound country effect", "bound:start")])
    rows.extend([[ ("✅ Success", "result:success"), ("➡️ Continue", "result:continue"), ("❌ Failure", "result:failure")],
                 [("⬅️ Back", "stages")]])
    await _show(query, context, state, "\n".join(lines), _markup(*rows))


async def _slots(query, context, state):
    action = state["trigger_draft"]["action"]
    slots = action.get("target_slots", [])
    lines = ["<b>Resolution country target slots</b>",
             "The player selects countries in the first choice stage. Bind option effects to t1, t2, …"]
    rows = []
    for index, slot in enumerate(slots):
        lines.append(f"{index + 1}. {_safe(', '.join(slot['bindings']))} · {slot['min']}–{slot['max']} countries · self {'allowed' if slot['allow_self'] else 'excluded'}")
        if slot["kind"] == "countries":
            rows.append([(f"Min {number}", f"slots:min:{index}:{number}") for number in range(1, slot["max"] + 1)])
        rows.append([("🔁 Self target", f"slots:self:{index}"), ("🗑️ Remove", f"slots:remove:{index}")])
    if len(slots) < 8:
        rows.append([("➕ One country", "slots:add:1"), ("➕ Two countries", "slots:add:2")])
        rows.append([("➕ Three countries", "slots:add:3"), ("➕ Four countries", "slots:add:4")])
        rows.append([("➕ Five countries", "slots:add:5"), ("➕ Six countries", "slots:add:6")])
        rows.append([("➕ Seven countries", "slots:add:7"), ("➕ Eight countries", "slots:add:8")])
    rows.append([("🗑️ Clear slots", "slots:clear"), ("⬅️ Back", "editor")])
    await _show(query, context, state, "\n".join(lines), _markup(*rows))


async def _bound_selector(query, context, db, state, kind, page=0):
    action = state["trigger_draft"]["action"]
    values = ([name for slot in action.get("target_slots", []) for name in slot["bindings"]]
              if kind == "binding" else _bound_resources(db))
    markup = selector_keyboard(values, page=page, prefix=f"{ROOT}:bound:{kind}",
                               back=f"{ROOT}:stages")
    title = "Choose a declared country binding" if kind == "binding" else "Choose its resource"
    await _show(query, context, state, title, markup)


async def _selector(query, context, db, state, kind, page=0):
    snapshot = db.snapshot()
    if kind in {"source_country", "stage_country"}:
        values = sorted(snapshot.get("countries", {}))
        labels = {country: country for country in values}
        back = "editor" if kind == "source_country" else "stages"
    else:
        country = state["trigger_draft"].get("source", {}).get("country")
        collection = snapshot.get("control_decisions", {})
        decisions = collection.get(country, []) if isinstance(collection, Mapping) else []
        if not isinstance(decisions, list):
            decisions = []
        values = [item["id"] for item in decisions if isinstance(item, Mapping) and isinstance(item.get("id"), str)]
        labels = {item["id"]: f"#{item.get('number', '?')} {item.get('name', '?')}" for item in decisions if isinstance(item, Mapping) and item.get("id") in values}
        back = "editor"
    namespace = f"{ROOT}:select:{kind}"
    items = [(labels[value][:52], value) for value in values]
    keyboard = _build_list_keyboard(context, items, page, prefix=namespace, back_callback=f"{ROOT}:{back}",
                                    label_builder=lambda item: item, empty_label="No available records",
                                    token_prefix="s", translate=state["translator"])
    await _show(query, context, state, "<b>Select " + _safe(kind.replace("_", " ")) + "</b>", keyboard)


async def _prompt(query, context, state, field):
    labels = {"name": "Trigger name", "delay": "Positive delay in moves", "conditions": "Conditions, one per line; none clears",
              "effects": "Effects: add money:-30, set money=0, or effects: validated JSON",
              "title": "Resolution title as EN | UK", "description": "Resolution description as EN | UK",
              "option_label": "Option label as EN | UK", "option_effects": "Option effects; none clears",
              "bound_value": "Integer amount for the selected bound country effect"}
    if field not in labels:
        await _alert(query, "Unknown field")
        return
    state.update(input_header=labels[field], input_back_callback=f"{ROOT}:stages" if field.startswith("option_") or field == "bound_value" else f"{ROOT}:editor",
                 input_cancel_callback=f"{ROOT}:editor")
    _set_awaiting_input(context, {"flow": "admin", "handler": "trigger_input", "input_type": "string", "field": field})
    await _display_input_prompt(context, state, labels[field], query=query)


async def apply_trigger_input(context, db, value, message):
    state = _admin_state(context)
    draft = state.get("trigger_draft")
    awaiting = context.user_data.get("awaiting_input", {})
    field = awaiting.get("field")
    if not isinstance(draft, dict) or field not in {"name", "delay", "conditions", "effects", "title", "description", "option_label", "option_effects", "bound_value"}:
        _clear_awaiting_input(context)
        error = "Trigger editor expired"
        await message.reply_text(error)
        return
    try:
        if field == "name":
            if not value.strip():
                raise ValueError("Name is required")
            draft["name"] = value.strip()
        elif field == "delay":
            delay = int(value)
            if delay < 1:
                raise ValueError("Delay must be positive")
            draft["delay_moves"] = delay
        elif field == "conditions":
            draft["conditions"] = parse_conditions(value)
        elif field == "effects":
            draft["action"]["effects"] = parse_branch_effects(value)
        elif field in {"title", "description", "option_label"}:
            pieces = [piece.strip() for piece in value.split("|", 1)]
            if len(pieces) != 2 or not all(pieces):
                raise ValueError("Provide EN | UK text")
            localized = {"en": pieces[0], "uk": pieces[1]}
            if field == "option_label":
                index, option_id = state["trigger_option"]
                option = next(o for o in draft["action"]["stages"][index]["options"] if o["id"] == option_id)
                option["label"] = localized
            else:
                draft["action"][field] = localized
        elif field == "option_effects":
            index, option_id = state["trigger_option"]
            option = next(o for o in draft["action"]["stages"][index]["options"] if o["id"] == option_id)
            option["effects"] = parse_branch_effects(value, allow_country_bindings=bool(draft["action"].get("target_slots")))
        else:
            bound = state["trigger_bound"]
            index, option_id = state["trigger_option"]
            option = next(o for o in draft["action"]["stages"][index]["options"] if o["id"] == option_id)
            slots = normalize_target_slots(draft["action"].get("target_slots"))
            if bound["binding"] not in {name for slot in slots for name in slot["bindings"]}:
                raise ValueError("country binding changed")
            if bound["resource"] not in _bound_resources(db):
                raise ValueError("resource changed")
            effect = {"type": "add_resource" if bound["operation"] == "add" else "set_resource",
                      "target": {"binding": bound["binding"]}, "resource": bound["resource"], "value": int(value)}
            candidate = normalize_player_branch_effects(option["effects"] + [effect], allow_country_bindings=True)
            validate_slot_effects(slots, [candidate])
            option["effects"] = candidate
            state.pop("trigger_bound", None)
    except (ValueError, KeyError, IndexError, StopIteration) as exc:
        error = f"Invalid Trigger field: {exc}"
        await message.reply_text(error)
        return
    _clear_awaiting_input(context)
    await _editor(None, context, db, state, message=message)


async def handle_admin_triggers(query, params, context, config, db):
    state = _admin_state(context)
    service = TriggerService(db, config=config)
    action = params[0] if params else "home"
    if action == "home":
        await _show(query, context, state, "<b>Control Decision Triggers</b>", Markup([
            [_button("📋 Definitions", "definitions"), _button("🧾 Occurrences", "occurrences")],
            [_button("❓ Help", "help:home"), Button("⬅️ Back", callback_data="admin:panel")]]))
        return
    if action in {"definitions", "occurrences"}:
        page = int(params[2]) if len(params) > 2 and params[1] == "page" and params[2].isdigit() else 0
        if len(params) > 2 and params[1] == "select":
            key = _resolve_keyboard_token(context, f"{ROOT}:{action}", params[2])
            if key is None:
                await _alert(query, "Selection expired")
            elif action == "definitions":
                await _definition(query, context, db, state, key)
            else:
                await _occurrence(query, context, db, state, key)
            return
        await _list(query, context, db, state, action, page)
        return
    if action == "new":
        state["trigger_draft"] = {"name": "", "enabled": True, "source": {"kind": "decision_used", "country": "", "decision_id": ""},
                                  "delay_moves": 1, "conditions": [], "action": {"kind": "effects", "effects": []}}
        state["trigger_expected_revision"] = 0
        await _editor(query, context, db, state)
        return
    if action in {"detail", "edit", "toggle", "delete"}:
        key = state.get("selected_trigger")
        definition, issue = _lookup(db, "definitions", key)
        if definition is None:
            await _alert(query, f"Definition unavailable: {issue}")
            return
        if action == "detail":
            await _definition(query, context, db, state, key)
            return
        if action == "edit":
            state["trigger_draft"] = deepcopy(definition)
            state["trigger_expected_revision"] = definition["revision"]
            await _editor(query, context, db, state)
            return
        if state.get("selected_trigger_revision") != definition["revision"]:
            await _alert(query, "Trigger changed by another Admin; reopen it")
            return
        try:
            result = service.delete(actor_user_id=query.from_user.id, trigger_id=key,
                                    expected_revision=definition["revision"]) if action == "delete" else service.save(
                actor_user_id=query.from_user.id, candidate={**definition, "enabled": not definition["enabled"]},
                expected_revision=definition["revision"])
        except TriggerError as exc:
            await _alert(query, str(exc))
            return
        if result.status == "deleted":
            await _list(query, context, db, state, "definitions")
        elif result.status in {"updated", "created"}:
            await _definition(query, context, db, state, key)
        else:
            await _alert(query, result.status.replace("_", " "))
        return
    if action == "editor":
        await _editor(query, context, db, state)
        return
    if action in {"stages", "stage", "option", "option_add", "option_remove", "result", "slots", "bound"}:
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict) or draft.get("action", {}).get("kind") != "resolution":
            await _alert(query, "Trigger Resolution draft expired")
            return
    if action == "save":
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict):
            await _alert(query, "Trigger draft expired")
            return
        try:
            action_draft = draft.get("action", {})
            if action_draft.get("kind") == "resolution":
                slots = normalize_target_slots(action_draft["target_slots"]) if "target_slots" in action_draft else []
                validate_slot_effects(slots, [option["effects"] for stage in action_draft.get("stages", [])
                                              for option in stage.get("options", [])])
            result = service.save(actor_user_id=query.from_user.id, candidate=draft,
                                  expected_revision=state.get("trigger_expected_revision", 0))
        except (TriggerError, ValueError, TypeError, KeyError, AttributeError) as exc:
            await _alert(query, str(exc)[:180])
            return
        if result.status not in {"created", "updated"}:
            await _alert(query, result.status.replace("_", " "))
            return
        state.pop("trigger_draft", None)
        await _definition(query, context, db, state, result.definition["id"])
        return
    if action == "source":
        if not isinstance(state.get("trigger_draft"), dict):
            await _alert(query, "Trigger draft expired")
            return
        await _selector(query, context, db, state, "source_country")
        return
    if action == "select" and len(params) > 2:
        kind, sub = params[1], params[2]
        if kind not in {"source_country", "source_decision", "stage_country"}:
            await _alert(query, "Invalid selector")
            return
        if sub == "page" and len(params) > 3 and params[3].isdigit():
            await _selector(query, context, db, state, kind, int(params[3]))
            return
        if sub != "select" or len(params) < 4:
            await _alert(query, "Selection expired")
            return
        value = _resolve_keyboard_token(context, f"{ROOT}:select:{kind}", params[3])
        if value is None:
            await _alert(query, "Selection expired")
            return
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict):
            await _alert(query, "Trigger draft expired")
            return
        if kind == "source_country":
            if value not in db.snapshot().get("countries", {}):
                await _alert(query, "Country unavailable")
                return
            draft["source"] = {"kind": "decision_used", "country": value, "decision_id": ""}
            await _selector(query, context, db, state, "source_decision")
        elif kind == "source_decision":
            country = draft["source"]["country"]
            collection = db.snapshot().get("control_decisions", {})
            decisions = collection.get(country, []) if isinstance(collection, Mapping) else []
            if not isinstance(decisions, list):
                decisions = []
            if not any(isinstance(item, Mapping) and item.get("id") == value for item in decisions):
                await _alert(query, "Decision unavailable")
                return
            draft["source"]["decision_id"] = value
            await _editor(query, context, db, state)
        else:
            if value not in db.snapshot().get("countries", {}):
                await _alert(query, "Country unavailable")
                return
            stages = draft["action"]["stages"]
            index = state.pop("trigger_stage_target_index", None)
            if type(index) is int and 0 <= index < len(stages):
                stages[index]["scope"]["country"] = value
            else:
                if stages:
                    stages[-1]["options"][0]["result"] = "continue"
                stages.append(_new_stage("country_approval", value))
            await _stages(query, context, state)
        return
    if action == "input" and len(params) > 1:
        await _prompt(query, context, state, params[1])
        return
    if action == "action" and len(params) > 1:
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict):
            await _alert(query, "Trigger draft expired")
            return
        kind = params[1]
        if kind == "effects" and draft["action"].get("kind") != kind:
            draft["action"] = {"kind": "effects", "effects": []}
        elif kind == "resolution" and draft["action"].get("kind") != kind:
            draft["action"] = {"kind": "resolution", "title": {"en": "", "uk": ""},
                               "description": {"en": "", "uk": ""}, "stages": []}
        await _editor(query, context, db, state)
        return
    if action == "stages":
        await _stages(query, context, state)
        return
    if action == "slots":
        draft = state["trigger_draft"]["action"]
        slots = draft.get("target_slots", [])
        command = params[1] if len(params) > 1 else "list"
        if command == "clear":
            draft.pop("target_slots", None)
        elif command == "add" and len(params) > 2 and params[2].isdigit():
            count = int(params[2])
            if not 1 <= count <= 8 or len(slots) >= 8:
                await _alert(query, "Target slot limit reached")
                return
            slots.append({"kind": "country" if count == 1 else "countries",
                          "bindings": _next_names(slots, count), "min": count, "max": count,
                          "allow_self": True})
            draft["target_slots"] = slots
        elif command in {"min", "self", "remove"} and len(params) > 2 and params[2].isdigit():
            index = int(params[2])
            if index >= len(slots):
                await _alert(query, "Target slot changed")
                return
            if command == "remove":
                slots.pop(index)
                if not slots:
                    draft.pop("target_slots", None)
            elif command == "self":
                slots[index]["allow_self"] = not slots[index]["allow_self"]
            elif len(params) > 3 and params[3].isdigit() and 1 <= int(params[3]) <= slots[index]["max"]:
                slots[index]["min"] = int(params[3])
            else:
                await _alert(query, "Invalid target cardinality")
                return
        await _slots(query, context, state)
        return
    if action == "bound":
        bound = state.get("trigger_bound")
        if len(params) > 1 and params[1] == "start":
            if not state["trigger_draft"]["action"].get("target_slots") or "trigger_option" not in state:
                await _alert(query, "Select an option and target slot first")
                return
            state["trigger_bound"] = {}
            await _bound_selector(query, context, db, state, "binding")
            return
        if not isinstance(bound, dict) or len(params) < 3 or params[1] not in {"binding", "resource", "op"}:
            await _alert(query, "Bound effect editor expired")
            return
        kind = params[1]
        if kind == "op" and params[2] in {"add", "set"}:
            if not {"binding", "resource"} <= set(bound):
                await _alert(query, "Bound effect selection expired")
                return
            bound["operation"] = params[2]
            await _prompt(query, context, state, "bound_value")
            return
        if len(params) < 4:
            await _alert(query, "Bound effect selection expired")
            return
        if params[2] == "p" and params[3].isdigit():
            await _bound_selector(query, context, db, state, kind, int(params[3]))
            return
        if params[2] != "s":
            await _alert(query, "Bound effect selection expired")
            return
        values = ([name for slot in state["trigger_draft"]["action"].get("target_slots", [])
                   for name in slot["bindings"]] if kind == "binding" else _bound_resources(db))
        value = resolve_selector(values, params[3])
        if value is None:
            await _alert(query, "Bound effect selection changed")
            return
        if kind == "binding":
            bound["binding"] = value
            await _bound_selector(query, context, db, state, "resource")
        else:
            bound["resource"] = value
            await _show(query, context, state, "Choose effect operation", _markup(
                [("➕ Add", "bound:op:add"), ("🎯 Set", "bound:op:set")],
                [("⬅️ Back", "stages")]))
        return
    if action == "stage" and len(params) > 2:
        draft = state["trigger_draft"]
        stages = draft["action"]["stages"]
        if params[1] == "add" and len(stages) < 8:
            kind = params[2]
            if kind == "country_approval":
                state.pop("trigger_stage_target_index", None)
                await _selector(query, context, db, state, "stage_country")
                return
            if kind not in {"choice", "admin_approval"}:
                await _alert(query, "Invalid stage")
                return
            if stages:
                stages[-1]["options"][0]["result"] = "continue"
            stages.append(_new_stage(kind, draft["source"].get("country", "")))
        elif params[1] == "remove" and params[2].isdigit() and int(params[2]) < len(stages):
            stages.pop(int(params[2]))
            if stages and stages[-1]["options"][0]["result"] == "continue":
                stages[-1]["options"][0]["result"] = "success"
        elif params[1] == "target" and params[2].isdigit() and int(params[2]) < len(stages):
            index = int(params[2])
            if stages[index]["kind"] == "admin_approval":
                await _alert(query, "Admin approval has SysAdmin scope")
                return
            state["trigger_stage_target_index"] = index
            await _selector(query, context, db, state, "stage_country")
            return
        elif params[1] in {"up", "down"} and params[2].isdigit():
            index = int(params[2])
            other = index - 1 if params[1] == "up" else index + 1
            if 0 <= index < len(stages) and 0 <= other < len(stages):
                stages[index], stages[other] = stages[other], stages[index]
                if stages[-1]["options"][0]["result"] == "continue":
                    stages[-1]["options"][0]["result"] = "success"
        await _stages(query, context, state)
        return
    if action == "option_add" and len(params) > 1 and params[1].isdigit():
        stages = state["trigger_draft"]["action"]["stages"]
        index = int(params[1])
        if 0 <= index < len(stages) and stages[index]["kind"] == "choice" and len(stages[index]["options"]) < 8:
            stages[index]["options"].append({"id": uuid4().hex[:8], "label": {"en": "New option", "uk": "Новий варіант"},
                                               "result": "failure", "effects": []})
        await _stages(query, context, state)
        return
    if action == "option_remove" and len(params) > 2 and params[1].isdigit():
        stages = state["trigger_draft"]["action"]["stages"]
        index = int(params[1])
        if 0 <= index < len(stages) and stages[index]["kind"] == "choice" and len(stages[index]["options"]) > 2:
            stages[index]["options"] = [o for o in stages[index]["options"] if o["id"] != params[2]]
        await _stages(query, context, state)
        return
    if action == "option" and len(params) > 2 and params[1].isdigit():
        await _option(query, context, state, int(params[1]), params[2])
        return
    if action == "result" and len(params) > 1:
        index, option_id = state.get("trigger_option", (-1, ""))
        stages = state["trigger_draft"]["action"]["stages"]
        if 0 <= index < len(stages):
            option = next((o for o in stages[index]["options"] if o["id"] == option_id), None)
            if option is not None and params[1] in {"success", "failure", "continue"}:
                if params[1] == "continue" and index == len(stages) - 1:
                    await _alert(query, "Final stage cannot continue")
                    return
                option["result"] = params[1]
                await _option(query, context, state, index, option_id)
                return
        await _alert(query, "Option unavailable")
        return
    if action == "help":
        await render_admin_help(query, state["translator"], "triggers",
                                back_callback=f"{ROOT}:{'editor' if len(params) > 1 and params[1] == 'editor' else 'home'}")
        return
    await _alert(query, "Trigger action unavailable")
