"""Admin authoring and persisted diagnostics for Control Decision triggers."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from copy import deepcopy
from html import escape
import json
import re
from typing import Any, Mapping
from uuid import uuid4

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..application.triggers import TriggerService
from ..domain.decision_branches import normalize_player_branch_effects
from ..domain.target_slots import normalize_target_slots, validate_slot_effects
from ..domain.triggers import (COUNTER_KINDS, TriggerError, normalize_definition,
                               normalize_occurrence, normalize_source)
from .admin_common import (_admin_state, _build_list_keyboard, _clear_awaiting_input,
                           _display_input_prompt, _resolve_keyboard_token, _store_message_context)
from .admin_help import render_admin_help, validation_text
from .admin_primitives import (parse_branch_effects, parse_conditions,
                               render_conditions_html, render_effects_html, spirit_names)
from .admin_decision_bound_effects import _resources as _bound_resources
from .admin_decision_slots import _next_names
from .common import _set_awaiting_input, edit_detail_page
from .auth import is_admin, is_sysadmin
from ..domain.resolutions import localized
from .target_selectors import keyboard as selector_keyboard, resolve as resolve_selector
from .spirit_authoring import begin as begin_spirit_authoring
from .target_presentation import binding_labels, guidance, role_title, bound_preview


ROOT = "admin:triggers"


def _tr(state, text_key, **kwargs):
    return state["translator"]("triggers", text_key, **kwargs)


def _button(label, route):
    return Button(label, callback_data=f"{ROOT}:{route}")


def _markup(*rows):
    return Markup([[_button(label, route) for label, route in row] for row in rows])


def _safe(value: Any) -> str:
    return escape(str(value))


async def _alert(query, message):
    await query.answer(message, show_alert=True)


def _status(state, value):
    labels = {"pending": _tr(state, "status_pending"),
              "applied": _tr(state, "status_applied"),
              "skipped": _tr(state, "status_skipped"),
              "failed": _tr(state, "status_failed"),
              "dispatched": _tr(state, "status_dispatched")}
    return labels.get(value, _safe(value))


def _action(state, value):
    labels = {"effects": _tr(state, "action_effects"),
              "resolution": _tr(state, "action_resolution")}
    return labels.get(value, _safe(value))


def _stage_kind(state, value):
    labels = {"choice": _tr(state, "stage_choice"),
              "country_approval": _tr(state, "stage_country_approval"),
              "admin_approval": _tr(state, "stage_admin_approval")}
    return labels.get(value, _safe(value))


def _result(state, value):
    labels = {"success": _tr(state, "result_success"),
              "failure": _tr(state, "result_failure"),
              "continue": _tr(state, "result_continue")}
    return labels.get(value, _safe(value))


def _reason(state, value):
    labels = {"conditions_false": _tr(state, "reason_conditions_false"),
              "invalid_conditions": _tr(state, "reason_invalid_conditions"),
              "invalid_effects": _tr(state, "reason_invalid_effects"),
              "invalid_resolution": _tr(state, "reason_invalid_resolution")}
    return labels.get(value, _safe(value))


def _problem(state, value):
    labels = {"malformed_collection": _tr(state, "malformed_collection"),
              "record_unavailable": _tr(state, "record_unavailable"),
              "key_mismatch": _tr(state, "key_mismatch")}
    return labels.get(value, _safe(value))


def _operation_status(state, value):
    labels = {"unauthorized": _tr(state, "unauthorized"),
              "stale_revision": _tr(state, "stale_revision"),
              "id_reserved": _tr(state, "id_reserved"),
              "not_found": _tr(state, "not_found"),
              "occurrences_unavailable": _tr(state, "occurrences_unavailable"),
              "referenced": _tr(state, "referenced")}
    return labels.get(value, _safe(value))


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


def _detail_evidence(db, collection, key):
    raw = db.snapshot().get(collection, {})
    return raw.get(key) if isinstance(raw, Mapping) else raw


async def _show(query, context, state, text, markup, *, evidence=None):
    _clear_awaiting_input(context)
    _store_message_context(state, query)
    token = uuid4().hex[:12]
    heading = _tr(state, "detail_heading")
    if evidence and isinstance(evidence[2], Mapping):
        record = evidence[2]
        name = record.get("name") or record.get("trigger", {}).get("name")
        if name:
            heading += ": " + campaign_text(name, state["translator"])
    state["trigger_detail_pages"] = {"token": token, "text": text, "markup": markup,
        "db": context.application.bot_data["db"], "evidence": deepcopy(evidence), "heading": heading}
    await edit_detail_page(query, text, translate=state["translator"],
        prefix=f"{ROOT}:read:{token}", reply_markup=markup,
        heading=heading)


def _action_details(action, state, db):
    if action["kind"] == "effects":
        return [render_effects_html(action["effects"], state["translator"],
                                   spirit_names(db.snapshot()))]
    language = db.get_player_language(state["detail_actor"])
    lines = [escape(localized(action["title"], language)),
             escape(localized(action["description"], language))]
    for stage in action["stages"]:
        lines.append(_stage_kind(state, stage["kind"]))
        if stage["scope"].get("country"):
            lines.append(_safe(campaign_text(stage["scope"]["country"], state["translator"])))
        for option in stage["options"]:
            lines.extend(["<b>" + escape(localized(option["label"], language)) + "</b>",
                          _result(state, option["result"]),
                          render_effects_html(option["effects"], state["translator"],
                                              spirit_names(db.snapshot()))])
            if option.get("conditions"):
                lines.append(render_conditions_html(option["conditions"], state["translator"],
                                                    spirit_names(db.snapshot())))
    if action.get("target_slots"):
        for slot in action["target_slots"]:
            lines.append(f"<b>{escape(role_title(action['target_slots'], slot, state['translator']))}</b>\n" +
                         escape(guidance(slot, state["translator"])))
    return lines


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
            if key == "collection" and not isinstance(collection, Mapping):
                return _tr(state, "malformed_collection_label"), key
            return f"⚠️ {key[:52]}", key
        if kind == "definitions":
            icon = "✅" if record["enabled"] else "⏸️"
            return f"{icon} {campaign_text(record['name'], state['translator'])[:50]}", key
        return _tr(state, "occurrence_list_label", status=_status(state, record["status"]),
                   name=campaign_text(record["trigger"]["name"], state["translator"])[:32],
                   source_move=record["source"].get("use_move", record["source"].get("move")),
                   due_move=record["due_move"]), key
    keyboard = _build_list_keyboard(context, items, page, prefix=namespace,
                                    back_callback=ROOT, label_builder=label,
                                    empty_label=_tr(state, "empty"),
                                    token_prefix="tr", translate=state["translator"])
    rows = list(keyboard.inline_keyboard[:-1])
    if kind == "definitions":
        rows.append([_button(_tr(state, "new"), "new")])
    rows.append(keyboard.inline_keyboard[-1])
    heading = _tr(state, "definitions") if kind == "definitions" else _tr(state, "occurrences")
    await _show(query, context, state, heading, Markup(rows))


def _lookup(db, kind, key):
    raw = db.snapshot().get("trigger_definitions" if kind == "definitions" else "trigger_occurrences", {})
    if not isinstance(raw, Mapping):
        return None, "malformed_collection"
    if key not in raw:
        return None, "record_unavailable"
    value, problem = _diagnostic(raw[key], normalize_definition if kind == "definitions" else normalize_occurrence)
    if value is not None and value["id"] != key:
        return None, "key_mismatch"
    return value, problem


def _source_name(db, definition, state):
    source = definition["source"]
    if source["kind"] != "decision_used":
        return _tr(state, "source_detail", source=_safe(json.dumps(source, ensure_ascii=False)))
    collection = db.snapshot().get("control_decisions", {})
    decisions = collection.get(source["country"], []) if isinstance(collection, Mapping) else []
    if not isinstance(decisions, list):
        decisions = []
    match = next((item for item in decisions if isinstance(item, Mapping) and item.get("id") == source["decision_id"]), None)
    if match:
        return _tr(state, "source_decision", country=_safe(campaign_text(source["country"], state["translator"])),
                   number=_safe(match.get("number", "?")), name=_safe(campaign_text(match.get("name", "?"), state["translator"])))
    return _tr(state, "source_missing", country=_safe(campaign_text(source["country"], state["translator"])),
               decision_id=_safe(source["decision_id"]))


def _counter_lines(db, state, source, definition_id=None):
    if source.get("kind") not in COUNTER_KINDS:
        return []
    kind = source["kind"]
    if kind == "resource_gain":
        requested = source["accumulation"] == "positive_requested_per_move"
        preview = _tr(state, "preview_resource_gain_requested" if requested else "preview_resource_gain",
                      country=_safe(campaign_text(source["country"], state["translator"])),
                      resource=_safe(source["resource"]), pool=_safe(source["pool"]),
                      sources=_safe(", ".join(source["source_kinds"])),
                      threshold=source["threshold"])
        excludes = _tr(state, "excludes_resource_gain_requested" if requested
                       else "excludes_resource_gain")
    elif kind == "construction_count":
        preview = _tr(state, "preview_construction_count", country=_safe(campaign_text(source["country"], state["translator"])),
                      types=_safe(", ".join(source["types"])), threshold=source["threshold"])
        excludes = _tr(state, "excludes_construction_count")
    else:
        preview = _tr(state, "preview_completed_trade_count", country=_safe(campaign_text(source["country"], state["translator"])),
                      types=_safe(", ".join(source["types"])),
                      counterparty=_safe(campaign_text(source.get("counterparty", _tr(state, "any_counterparty")), state["translator"])),
                      threshold=source["threshold"])
        excludes = _tr(state, "excludes_completed_trade_count")
    repeat = _tr(state, "repeat_once" if source["repeat"] == "once" else "repeat_each_threshold")
    lines = [_tr(state, "counter_preview_heading"), preview, excludes,
             _tr(state, "counter_repeat", repeat=repeat)]
    snapshot = db.snapshot()
    definitions = snapshot.get("trigger_definitions", {})
    progress_records = snapshot.get("trigger_counter_progress", {})
    definition = definitions.get(definition_id) if definition_id and isinstance(definitions, Mapping) else None
    progress = (progress_records.get(definition_id)
                if definition_id and isinstance(progress_records, Mapping) else None)
    if (isinstance(definition, Mapping) and definition.get("source") == source
            and isinstance(progress, Mapping)):
        lines.append(_tr(state, "counter_progress", total=progress["total"],
                         remainder=progress["remainder"], move=_safe(progress["move"] or "–")))
        lines.append(_tr(state, "counter_cutover",
                         event=progress["cutover_event_fact_id"],
                         trade=progress["cutover_trade_sequence"],
                         event_coverage=_safe(progress["event_coverage"]),
                         trade_coverage=_safe(progress["trade_coverage"])))
    else:
        lines.append(_tr(state, "counter_new_cutover"))
        lines.append(_tr(state, "counter_current_coverage",
                         event_coverage=_safe(snapshot["event_fact_coverage"]["status"]),
                         trade_coverage=_safe(snapshot["completed_trade_coverage"]["status"])))
    return lines


async def _definition(query, context, db, state, key):
    value, problem = _lookup(db, "definitions", key)
    state["selected_trigger"] = key
    if value is None:
        raw = db.snapshot().get("trigger_definitions", {})
        evidence = raw.get(key) if isinstance(raw, Mapping) else raw
        lines = [_tr(state, "malformed_definition"), _tr(state, "evidence_key", record_key=_safe(key)),
                 _tr(state, "evidence_issue", issue=_problem(state, problem)),
                 _tr(state, "evidence_value", evidence=_safe(repr(evidence)))]
        await _show(query, context, state, "\n".join(lines), _markup([(_tr(state, "back"), "definitions")]),
                    evidence=("trigger_definitions", key, evidence))
        return
    lines = [_tr(state, "definition_identity", name=_safe(campaign_text(value["name"], state["translator"])),
                 trigger_id=_safe(value["id"]), revision=value["revision"]),
             _source_name(db, value, state),
             _tr(state, "definition_status", status=_tr(state, "enabled" if value["enabled"] else "disabled")),
             _tr(state, "action_line", action=_action(state, value["action"]["kind"]))]
    lines.extend(_counter_lines(db, state, value["source"], value["id"]))
    if value["source"]["kind"] == "decision_used":
        lines.insert(2, _tr(state, "delay_moves", delay=value["delay_moves"]))
    else:
        lines.insert(2, _tr(state, "immediate_availability"))
    lines.append(_tr(state, "editor_conditions", count=len(value["conditions"])))
    if value["conditions"]:
        lines.append(render_conditions_html(value["conditions"], state["translator"],
                                            spirit_names(db.snapshot())))
    lines.extend(_action_details(value["action"], state, db))
    state["selected_trigger_revision"] = value["revision"]
    rows = [[(_tr(state, "edit"), "edit"), (_tr(state, "disable" if value["enabled"] else "enable"), "toggle")],
            [(_tr(state, "delete"), "delete")], [(_tr(state, "back"), "definitions")]]
    await _show(query, context, state, "\n".join(lines), _markup(*rows),
                evidence=("trigger_definitions", key, db.snapshot()["trigger_definitions"][key]))


async def _occurrence(query, context, db, state, key):
    value, problem = _lookup(db, "occurrences", key)
    if value is None:
        raw = db.snapshot().get("trigger_occurrences", {})
        evidence = raw.get(key) if isinstance(raw, Mapping) else raw
        lines = [_tr(state, "malformed_occurrence"), _tr(state, "evidence_key", record_key=_safe(key)),
                 _tr(state, "evidence_issue", issue=_problem(state, problem)),
                 _tr(state, "evidence_value", evidence=_safe(repr(evidence)))]
    else:
        trigger, source = value["trigger"], value["source"]
        lines = [_tr(state, "definition_identity", name=_safe(campaign_text(trigger["name"], state["translator"])),
                     trigger_id=_safe(trigger["id"]), revision=trigger["revision"]),
                 _tr(state, "occurrence_id", occurrence_id=_safe(value["id"]))]
        if source["kind"] == "decision_used":
            lines.extend([_tr(state, "occurrence_decision", country=_safe(campaign_text(source["country"], state["translator"])),
                              number=source["decision_number"], name=_safe(campaign_text(source["decision_name"], state["translator"]))),
                          _tr(state, "occurrence_decision_id", decision_id=_safe(source["decision_id"]),
                              revision=source["decision_revision"]),
                          _tr(state, "occurrence_use_id", use_id=_safe(source["use_id"]))])
        else:
            lines.append(_tr(state, "source_detail", source=_safe(json.dumps(source, ensure_ascii=False))))
        lines.extend([_tr(state, "occurrence_moves",
                          source_move=source.get("use_move", source.get("move")),
                          due_move=value["due_move"]),
                      _tr(state, "occurrence_status", status=_status(state, value["status"])),
                      _tr(state, "editor_conditions", count=len(value["conditions"])),
                      _tr(state, "action_line", action=_action(state, value["action"]["kind"]))])
        if value["conditions"]:
            lines.append(render_conditions_html(value["conditions"], state["translator"],
                                                spirit_names(db.snapshot())))
        lines.extend(_action_details(value["action"], state, db))
        result = value["result"] or {}
        if result:
            lines.append(_tr(state, "result_move", move=_safe(result.get("move", "?"))))
            if result.get("reason"):
                lines.append(_tr(state, "result_reason", reason=_reason(state, result["reason"])))
            if result.get("detail"):
                lines.append(_tr(state, "result_detail", detail=_safe(result["detail"])))
            if result.get("effects"):
                lines.append(_tr(state, "applied_effects_note"))
                for effect in result["effects"]:
                    if isinstance(effect, Mapping) and {"before", "after"} <= set(effect):
                        target = (f"{effect['country']}.{effect['resource']}" if "country" in effect
                                  else f"global.{effect.get('name', '?')}")
                        lines.append(f"• <code>{_safe(target)}: {_safe(effect['before'])} → {_safe(effect['after'])}</code>")
                    else:
                        lines.append(f"• <code>{_safe(effect)}</code>")
        if value["resolution_id"]:
            lines.append(_tr(state, "linked_resolution", resolution_id=_safe(value["resolution_id"])))
    await _show(query, context, state, "\n".join(lines), _markup([(_tr(state, "back"), "occurrences")]),
                evidence=("trigger_occurrences", key, _detail_evidence(db, "trigger_occurrences", key)))


async def _editor(query, context, db, state, *, message=None):
    draft = state.get("trigger_draft")
    if not isinstance(draft, dict):
        await _alert(query, _tr(state, "draft_expired"))
        return
    source = draft.get("source") or {}
    action = draft.get("action") or {}
    source_line = (_tr(state, "editor_source", country=_safe(campaign_text(source.get("country") or "—", state["translator"])),
                       decision_id=_safe(source.get("decision_id") or "—"))
                   if source.get("kind") == "decision_used" else
                   _tr(state, "source_detail", source=_safe(json.dumps(source, ensure_ascii=False))))
    lines = [_tr(state, "editor_heading"), _tr(state, "editor_name", name=_safe(campaign_text(draft.get("name") or "—", state["translator"]))),
             source_line,
             _tr(state, "editor_conditions", count=len(draft.get("conditions", []))),
             _tr(state, "action_line", action=_action(state, action.get("kind", "—")))]
    lines.extend(_counter_lines(db, state, source, draft.get("id")))
    lines.insert(3, _tr(state, "delay_moves", delay=draft.get("delay_moves", 1))
                 if source.get("kind") == "decision_used" else _tr(state, "immediate_availability"))
    if draft.get("conditions"):
        lines.append(render_conditions_html(draft["conditions"], state["translator"],
                                            spirit_names(db.snapshot())))
    if action.get("kind") == "effects":
        lines.append(render_effects_html(action.get("effects", []), state["translator"],
                                         spirit_names(db.snapshot())))
    elif action.get("kind") == "resolution":
        lines.append(_tr(state, "editor_stages", count=len(action.get("stages", []))))
        lines.append(_tr(state, "editor_slots", count=len(action.get("target_slots", []))))
    rows = [[(_tr(state, "edit_name"), "input:name"), (_tr(state, "select_source"), "source")],
            [(state["translator"]("trigger_source_editor", "open"), "guided_begin")],
            [(_tr(state, "source_json"), "input:source")],
            [(_tr(state, "edit_conditions"), "input:conditions")],
            [(state["translator"]("spirits", "require_active"), "sp:c:active"),
             (state["translator"]("spirits", "require_inactive"), "sp:c:inactive")],
            [(_tr(state, "effect_action"), "action:effects"), (_tr(state, "resolution_action"), "action:resolution")]]
    if source.get("kind") == "decision_used":
        rows.insert(2, [(_tr(state, "edit_delay"), "input:delay")])
    if action.get("kind") == "effects":
        rows.append([(_tr(state, "edit_effects"), "input:effects")])
        rows.append([(state["translator"]("spirits", "effect_activate"), "sp:e:activate"),
                     (state["translator"]("spirits", "effect_deactivate"), "sp:e:deactivate")])
    elif action.get("kind") == "resolution":
        rows.append([(_tr(state, "edit_title"), "input:title"), (_tr(state, "edit_description"), "input:description")])
        rows.append([(_tr(state, "edit_stages"), "stages"), (_tr(state, "edit_slots"), "slots")])
    rows.extend([[(_tr(state, "save"), "save")],
                 [(_tr(state, "help"), "help:editor"), (_tr(state, "back"), "definitions")]])
    text = "\n".join(lines)
    markup = _markup(*rows)
    if message is None:
        await _show(query, context, state, text, markup)
    else:
        _clear_awaiting_input(context)
        from .condition_editor import bounded_page
        text, markup = bounded_page(context, state, text, markup)
        dest = state.get("message_context")
        if dest:
            await context.bot.edit_message_text(chat_id=dest["chat_id"], message_id=dest["message_id"],
                                                text=text, parse_mode=ParseMode.HTML, reply_markup=markup)
        else:
            await message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


def _default_option_label(i18n, key):
    locales = i18n.available_translations()
    return {language: locales[language]["triggers"][key] for language in ("en", "uk")}


def _new_stage(kind, country, i18n):
    scope = {"kind": "sysadmin"} if kind == "admin_approval" else {"kind": "country", "country": country}
    if kind == "choice":
        keys = (("yes", "option_yes", "success"), ("no", "option_no", "failure"))
    else:
        keys = (("accept", "option_accept", "success"), ("decline", "option_decline", "failure"))
    options = [{"id": option_id,
                "label": _default_option_label(i18n, label_key),
                "result": result, "effects": []}
               for option_id, label_key, result in keys]
    return {"id": uuid4().hex[:8], "kind": kind, "scope": scope, "options": options}


def _finalize_last_stage(stages):
    if stages:
        for option in stages[-1]["options"]:
            if option["result"] == "continue":
                option["result"] = "success"


async def _stages(query, context, state):
    action = state["trigger_draft"].get("action", {})
    stages = action.get("stages", [])
    lines = [_tr(state, "stages_heading")]
    rows = []
    label_language = _tr(state, "option_label_language")
    for index, stage in enumerate(stages):
        lines.append(_tr(state, "stage_line", number=index + 1,
                         kind=_stage_kind(state, stage["kind"]),
                         scope=_safe(campaign_text(stage["scope"].get("country", _tr(state, "sysadmin_scope")), state["translator"]))))
        for option in stage["options"]:
            lines.append(_tr(state, "stage_option_line", option_id=_safe(option["id"]),
                             label=_safe(option["label"].get(label_language, option["label"]["en"])),
                             result=_result(state, option["result"])))
            rows.append([(f"✏️ {index + 1} / {option['id']}", f"option:{index}:{option['id']}")])
            if stage["kind"] == "choice" and len(stage["options"]) > 2:
                rows.append([(_tr(state, "remove_option", option_id=option["id"]), f"option_remove:{index}:{option['id']}")])
        if stage["kind"] == "choice" and len(stage["options"]) < 8:
            rows.append([(_tr(state, "add_choice_option"), f"option_add:{index}")])
        controls = [(_tr(state, "responding_country"), f"stage:target:{index}")] if stage["kind"] != "admin_approval" else []
        if index:
            controls.append(("⬆️", f"stage:up:{index}"))
        if index + 1 < len(stages):
            controls.append(("⬇️", f"stage:down:{index}"))
        if controls:
            rows.append(controls)
        rows.append([(_tr(state, "remove_stage", number=index + 1), f"stage:remove:{index}")])
    if len(stages) < 8:
        rows.extend([[(_tr(state, "add_player_choice"), "stage:add:choice"),
                      (_tr(state, "add_country_approval"), "stage:add:country_approval")],
                     [(_tr(state, "add_admin_approval"), "stage:add:admin_approval")]])
    rows.append([(_tr(state, "back"), "editor")])
    await _show(query, context, state, "\n".join(lines), _markup(*rows))


async def _option(query, context, db, state, index, option_id):
    stages = state["trigger_draft"]["action"]["stages"]
    if index < 0 or index >= len(stages):
        await _alert(query, _tr(state, "stage_unavailable"))
        return
    option = next((o for o in stages[index]["options"] if o["id"] == option_id), None)
    if option is None:
        await _alert(query, _tr(state, "option_unavailable"))
        return
    state["trigger_option"] = (index, option_id)
    lines = [_tr(state, "option_heading", en=_safe(option["label"]["en"]),
                 uk=_safe(option["label"]["uk"])),
             _tr(state, "option_result", result=_result(state, option["result"])),
             render_effects_html(option["effects"], state["translator"],
                                 spirit_names(db.snapshot()))]
    rows = [[(_tr(state, "edit_option_label"), "input:option_label"),
             (_tr(state, "edit_effects"), "input:option_effects")]]
    if option.get("conditions"):
        lines.append(render_conditions_html(option["conditions"], state["translator"],
                                            spirit_names(db.snapshot())))
    rows.append([(_tr(state, "edit_conditions"), "input:option_conditions")])
    rows.append([(state["translator"]("spirits", "effect_activate"), "sp:o:activate"),
                 (state["translator"]("spirits", "effect_deactivate"), "sp:o:deactivate")])
    if state["trigger_draft"]["action"].get("target_slots"):
        try:
            lines.append(bound_preview(option["effects"], state["trigger_draft"]["action"]["target_slots"],
                                       state["translator"]))
        except (TypeError, ValueError):
            lines.append(state["translator"]("target_roles", "invalid_preview"))
        rows.append([(_tr(state, "add_bound_effect"), "bound:start")])
    rows.extend([[(_tr(state, "success"), "result:success"),
                  (_tr(state, "continue"), "result:continue"),
                  (_tr(state, "failure"), "result:failure")],
                 [(_tr(state, "back"), "stages")]])
    from .option_editor import controls
    markup = _markup(*rows)
    extra = controls(context, db, state["trigger_draft"], stages[index]["options"], "trigger", index=index, option_id=option_id)
    from .condition_editor import bounded_page
    text, markup = bounded_page(context, state, "\n".join(lines), Markup([*markup.inline_keyboard, *extra]))
    await _show(query, context, state, text, markup)


async def _slots(query, context, state):
    action = state["trigger_draft"]["action"]
    slots = action.get("target_slots", [])
    lines = [_tr(state, "slots_heading"), _tr(state, "slots_description")]
    rows = []
    for index, slot in enumerate(slots):
        lines.append(f"<b>{escape(role_title(slots, slot, state['translator']))}</b>\n" +
                     escape(guidance(slot, state["translator"])))
        lines.append(_tr(state, "slot_line", number=index + 1, bindings=_safe(', '.join(slot['bindings'])),
                         minimum=slot['min'], maximum=slot['max'],
                         self_status=_tr(state, "self_allowed" if slot['allow_self'] else "self_excluded")))
        if slot["kind"] == "countries":
            rows.append([(_tr(state, "slot_min", number=number), f"slots:min:{index}:{number}") for number in range(1, slot["max"] + 1)])
        rows.append([(_tr(state, "self_target"), f"slots:self:{index}"), (_tr(state, "remove"), f"slots:remove:{index}")])
    if len(slots) < 8:
        for first in range(1, 9, 2):
            rows.append([(_tr(state, "slot_count", count=count), f"slots:add:{count}") for count in (first, first + 1)])
    rows.append([(_tr(state, "clear_slots"), "slots:clear"), (_tr(state, "back"), "editor")])
    from .target_role_editor import controls
    markup = _markup(*rows)
    extra = controls(context, context.application.bot_data["db"], state["trigger_draft"], "trigger")
    await _show(query, context, state, "\n".join(lines), Markup([*extra, *markup.inline_keyboard]))


async def _bound_selector(query, context, db, state, kind, page=0):
    action = state["trigger_draft"]["action"]
    values = ([name for slot in action.get("target_slots", []) for name in slot["bindings"]]
              if kind == "binding" else _bound_resources(db))
    markup = selector_keyboard(values, page=page, prefix=f"{ROOT}:bound:{kind}",
                               labels={name: f"{label} [{name}]" for name, label in binding_labels(
                                   action.get("target_slots", []), state["translator"]).items()} if kind == "binding" else None,
                               back=f"{ROOT}:stages", back_label=_tr(state, "back"))
    title = _tr(state, "choose_binding" if kind == "binding" else "choose_resource")
    await _show(query, context, state, title, markup)


async def _selector(query, context, db, state, kind, page=0):
    snapshot = db.snapshot()
    if kind in {"source_country", "stage_country"}:
        values = sorted(snapshot.get("countries", {}))
        labels = {country: campaign_text(country, state["translator"]) for country in values}
        back = "editor" if kind == "source_country" else "stages"
    else:
        country = state["trigger_draft"].get("source", {}).get("country")
        collection = snapshot.get("control_decisions", {})
        decisions = collection.get(country, []) if isinstance(collection, Mapping) else []
        if not isinstance(decisions, list):
            decisions = []
        values = [item["id"] for item in decisions if isinstance(item, Mapping) and isinstance(item.get("id"), str)]
        labels = {item["id"]: f"#{item.get('number', '?')} {campaign_text(item.get('name', '?'), state['translator'])}" for item in decisions if isinstance(item, Mapping) and item.get("id") in values}
        back = "editor"
    namespace = f"{ROOT}:select:{kind}"
    items = [(labels[value][:52], value) for value in values]
    keyboard = _build_list_keyboard(context, items, page, prefix=namespace, back_callback=f"{ROOT}:{back}",
                                    label_builder=lambda item: item, empty_label=_tr(state, "no_records"),
                                    token_prefix="s", translate=state["translator"])
    title = {"source_country": "select_source_country", "source_decision": "select_source_decision",
             "stage_country": "select_stage_country"}[kind]
    await _show(query, context, state, _tr(state, title), keyboard)


async def _prompt(query, context, state, field):
    labels = {field: _tr(state, key) for field, key in {
        "name": "prompt_name", "delay": "prompt_delay", "source": "prompt_source",
        "conditions": "prompt_conditions",
        "effects": "prompt_effects", "title": "prompt_title", "description": "prompt_description",
        "option_label": "prompt_option_label", "option_effects": "prompt_option_effects",
        "option_conditions": "prompt_conditions",
        "bound_value": "prompt_bound_value"}.items()}
    if field not in labels:
        await _alert(query, _tr(state, "unknown_field"))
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
    if not isinstance(draft, dict) or field not in {"name", "delay", "source", "conditions", "effects", "title", "description", "option_label", "option_effects", "option_conditions", "bound_value"}:
        _clear_awaiting_input(context)
        error = _tr(state, "editor_expired")
        await message.reply_text(error)
        return
    try:
        if field == "name":
            if not value.strip():
                raise ValueError(_tr(state, "name_required"))
            draft["name"] = value.strip()
        elif field == "source":
            source = normalize_source(json.loads(value))
            draft["source"] = source
            if source["kind"] == "decision_used":
                draft.setdefault("delay_moves", 1)
            else:
                draft.pop("delay_moves", None)
        elif field == "delay":
            delay = int(value)
            if delay < 1:
                raise ValueError(_tr(state, "delay_positive"))
            draft["delay_moves"] = delay
        elif field == "conditions":
            draft["conditions"] = parse_conditions(value)
        elif field == "effects":
            draft["action"]["effects"] = parse_branch_effects(value)
        elif field in {"title", "description", "option_label"}:
            pieces = [piece.strip() for piece in value.split("|", 1)]
            if len(pieces) != 2 or not all(pieces):
                raise ValueError(_tr(state, "provide_bilingual"))
            localized = {"en": pieces[0], "uk": pieces[1]}
            if field == "option_label":
                index, option_id = state["trigger_option"]
                option = next(o for o in draft["action"]["stages"][index]["options"] if o["id"] == option_id)
                option["label"] = localized
            else:
                draft["action"][field] = localized
        elif field in {"option_effects", "option_conditions"}:
            index, option_id = state["trigger_option"]
            option = next(o for o in draft["action"]["stages"][index]["options"] if o["id"] == option_id)
            if field == "option_conditions":
                option["conditions"] = parse_conditions(value)
            else:
                option["effects"] = parse_branch_effects(value, allow_country_bindings=bool(draft["action"].get("target_slots")))
        else:
            bound = state["trigger_bound"]
            index, option_id = state["trigger_option"]
            option = next(o for o in draft["action"]["stages"][index]["options"] if o["id"] == option_id)
            slots = normalize_target_slots(draft["action"].get("target_slots"))
            if bound["binding"] not in {name for slot in slots for name in slot["bindings"]}:
                raise ValueError(_tr(state, "binding_changed"))
            if bound["resource"] not in _bound_resources(db):
                raise ValueError(_tr(state, "resource_changed"))
            effect = {"type": "add_resource" if bound["operation"] == "add" else "set_resource",
                      "target": {"binding": bound["binding"]}, "resource": bound["resource"], "value": int(value)}
            candidate = normalize_player_branch_effects(option["effects"] + [effect], allow_country_bindings=True)
            validate_slot_effects(slots, [candidate])
            option["effects"] = candidate
            state.pop("trigger_bound", None)
    except (ValueError, KeyError, IndexError, StopIteration):
        error = validation_text(state["translator"], field)
        await message.reply_text(error)
        return
    _clear_awaiting_input(context)
    await _editor(None, context, db, state, message=message)


async def handle_admin_triggers(query, params, context, config, db):
    state = _admin_state(context)
    if not (is_admin(query.from_user.id, config, db) or is_sysadmin(query.from_user.id, config, db)):
        await _alert(query, state["translator"]("admin_panel", "not_admin"))
        return
    state["detail_actor"] = query.from_user.id
    if params and params[0] in {"guided_begin", "guided"}:
        from .trigger_source_editor import begin, handle
        if params[0] == "guided_begin":
            await begin(query, context, db)
        else:
            await handle(query, params[1:], context, db)
        return
    service = TriggerService(db, config=config)
    action = params[0] if params else "home"
    if action == "home":
        state.pop("trigger_initialization_confirmation", None)
        await _show(query, context, state, _tr(state, "home_heading") + "\n\n" + _tr(state, "home_guidance"), Markup([
            [_button(_tr(state, "definitions_button"), "definitions")],
            [_button(_tr(state, "new"), "new")],
            [_button(_tr(state, "occurrences_button"), "occurrences")],
            [_button(_tr(state, "event_facts_button"), "facts")],
            [_button(_tr(state, "initialize_campaign"), "initialize")],
            [_button(_tr(state, "help"), "help:home"), Button(_tr(state, "back"), callback_data="admin:panel")]]))
        return
    if action == "read" and len(params) == 3 and params[2].isdigit():
        detail = state.get("trigger_detail_pages")
        if not detail or detail["token"] != params[1] or detail["db"] is not db:
            await _alert(query, _tr(state, "selection_expired"))
            return
        evidence = detail["evidence"]
        if evidence:
            collection, key, expected = evidence
            if _detail_evidence(db, collection, key) != expected:
                await _alert(query, _tr(state, "trigger_changed"))
                return
        await edit_detail_page(query, detail["text"], translate=state["translator"],
            prefix=f"{ROOT}:read:{detail['token']}", page=int(params[2]),
            heading=detail["heading"], reply_markup=detail["markup"])
        return
    if action == "initialize":
        token = uuid4().hex[:12]
        state["trigger_initialization_confirmation"] = {"token": token, "db": db}
        await _show(query, context, state, _tr(state, "initialize_confirmation"), Markup([
            [_button(_tr(state, "confirm_initialization"), f"initialize_confirm:{token}")],
            [_button(_tr(state, "back"), "home")]]))
        return
    if action == "initialize_confirm" and len(params) == 2:
        confirmation = state.pop("trigger_initialization_confirmation", None)
        if not confirmation or confirmation["token"] != params[1] or confirmation["db"] is not db:
            await _alert(query, _tr(state, "initialize_stale"))
            return
        result = service.initialize_campaign(actor_user_id=query.from_user.id)
        await _alert(query, _tr(state, f"initialize_{result}"))
        return
    if action == "facts":
        facts = service.recent_source_refs(actor_user_id=query.from_user.id)
        lines = [_tr(state, "event_facts")]
        if not facts:
            lines.append(_tr(state, "empty"))
        for fact in facts:
            source = fact["source"]
            lines.append(_tr(state, "event_fact_line", move=fact["move"],
                             kind=_safe(fact["kind"]), country=_safe(campaign_text(fact["country"] or "–", state["translator"])),
                             source=f"<code>{_safe(source['kind'] + ':' + source['id'])}</code>",
                             event_id=f"<code>{_safe(fact['id'])}</code>"))
            if fact["kind"] == "resource_changed":
                payload = fact["payload"]
                lines.append(_tr(state, "resource_fact_detail", resource=_safe(payload["resource"]),
                                 requested=payload["requested_delta"], applied=payload["applied_delta"]))
            elif fact["kind"] == "construction_completed":
                payload = fact["payload"]
                lines.append(_tr(state, "construction_fact_detail", resource=_safe(payload["resource"]),
                                 quantity=payload["quantity"]))
            elif fact["kind"] == "trade_completed":
                lines.append(_tr(state, "trade_fact_detail", sequence=_safe(fact.get("trade_sequence")),
                                 trade_type=_safe(fact.get("trade_type")),
                                 counterparty=_safe(campaign_text(fact.get("related_id"), state["translator"]))))
        await _show(query, context, state, "\n".join(lines),
                    _markup([(_tr(state, "back"), "home")]))
        return
    if action in {"definitions", "occurrences"}:
        page = int(params[2]) if len(params) > 2 and params[1] == "page" and params[2].isdigit() else 0
        if len(params) > 2 and params[1] == "select":
            key = _resolve_keyboard_token(context, f"{ROOT}:{action}", params[2])
            if key is None:
                await _alert(query, _tr(state, "selection_expired"))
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
            await _alert(query, _tr(state, "definition_unavailable", issue=_problem(state, issue)))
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
            await _alert(query, _tr(state, "trigger_changed"))
            return
        try:
            result = service.delete(actor_user_id=query.from_user.id, trigger_id=key,
                                    expected_revision=definition["revision"]) if action == "delete" else service.save(
                actor_user_id=query.from_user.id, candidate={**definition, "enabled": not definition["enabled"]},
                expected_revision=definition["revision"])
        except TriggerError as exc:
            await _alert(query, validation_text(state["translator"], error=exc))
            return
        if result.status == "deleted":
            await _list(query, context, db, state, "definitions")
        elif result.status in {"updated", "created"}:
            await _definition(query, context, db, state, key)
        else:
            await _alert(query, _operation_status(state, result.status))
        return
    if action == "editor":
        await _editor(query, context, db, state)
        return
    if action == "sp" and len(params) == 3:
        draft = state.get("trigger_draft")
        kind, operation = params[1:]
        if not isinstance(draft, dict):
            await _alert(query, _tr(state, "draft_expired"))
            return
        if kind == "c" and operation in {"active", "inactive"}:
            target, back = ("trigger_condition",), f"{ROOT}:editor"
        elif kind == "e" and operation in {"activate", "deactivate"} and draft["action"]["kind"] == "effects":
            target, back = ("trigger_effect",), f"{ROOT}:editor"
        elif kind == "o" and operation in {"activate", "deactivate"} and draft["action"]["kind"] == "resolution" and "trigger_option" in state:
            target = ("trigger_option", *state["trigger_option"])
            back = f"{ROOT}:option:{target[1]}:{target[2]}"
        else:
            await _alert(query, _tr(state, "selection_expired"))
            return
        await begin_spirit_authoring(query, context, db, target=target,
                                     operation=operation, back=back)
        return
    if action in {"stages", "stage", "option", "option_add", "option_remove", "result", "slots", "bound"}:
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict) or draft.get("action", {}).get("kind") != "resolution":
            await _alert(query, _tr(state, "resolution_draft_expired"))
            return
    if action == "save":
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict):
            await _alert(query, _tr(state, "draft_expired"))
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
            await _alert(query, validation_text(state["translator"], error=exc))
            return
        if result.status not in {"created", "updated"}:
            await _alert(query, _operation_status(state, result.status))
            return
        state.pop("trigger_draft", None)
        await _definition(query, context, db, state, result.definition["id"])
        return
    if action == "source":
        if not isinstance(state.get("trigger_draft"), dict):
            await _alert(query, _tr(state, "draft_expired"))
            return
        await _selector(query, context, db, state, "source_country")
        return
    if action == "select" and len(params) > 2:
        kind, sub = params[1], params[2]
        if kind not in {"source_country", "source_decision", "stage_country"}:
            await _alert(query, _tr(state, "invalid_selector"))
            return
        if sub == "page" and len(params) > 3 and params[3].isdigit():
            await _selector(query, context, db, state, kind, int(params[3]))
            return
        if sub != "select" or len(params) < 4:
            await _alert(query, _tr(state, "selection_expired"))
            return
        value = _resolve_keyboard_token(context, f"{ROOT}:select:{kind}", params[3])
        if value is None:
            await _alert(query, _tr(state, "selection_expired"))
            return
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict):
            await _alert(query, _tr(state, "draft_expired"))
            return
        if kind == "source_country":
            if value not in db.snapshot().get("countries", {}):
                await _alert(query, _tr(state, "country_unavailable"))
                return
            draft["source"] = {"kind": "decision_used", "country": value, "decision_id": ""}
            draft.setdefault("delay_moves", 1)
            await _selector(query, context, db, state, "source_decision")
        elif kind == "source_decision":
            country = draft["source"]["country"]
            collection = db.snapshot().get("control_decisions", {})
            decisions = collection.get(country, []) if isinstance(collection, Mapping) else []
            if not isinstance(decisions, list):
                decisions = []
            if not any(isinstance(item, Mapping) and item.get("id") == value for item in decisions):
                await _alert(query, _tr(state, "decision_unavailable"))
                return
            draft["source"]["decision_id"] = value
            await _editor(query, context, db, state)
        else:
            if value not in db.snapshot().get("countries", {}):
                await _alert(query, _tr(state, "country_unavailable"))
                return
            stages = draft["action"]["stages"]
            index = state.pop("trigger_stage_target_index", None)
            if type(index) is int and 0 <= index < len(stages):
                stages[index]["scope"]["country"] = value
            else:
                if stages:
                    stages[-1]["options"][0]["result"] = "continue"
                stages.append(_new_stage("country_approval", value, context.application.bot_data["i18n"]))
            await _stages(query, context, state)
        return
    if action == "input" and len(params) > 1:
        await _prompt(query, context, state, params[1])
        return
    if action == "action" and len(params) > 1:
        draft = state.get("trigger_draft")
        if not isinstance(draft, dict):
            await _alert(query, _tr(state, "draft_expired"))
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
                await _alert(query, _tr(state, "slot_limit"))
                return
            slots.append({"kind": "country" if count == 1 else "countries",
                          "bindings": _next_names(slots, count), "min": count, "max": count,
                          "allow_self": True})
            draft["target_slots"] = slots
        elif command in {"min", "self", "remove"} and len(params) > 2 and params[2].isdigit():
            index = int(params[2])
            if index >= len(slots):
                await _alert(query, _tr(state, "slot_changed"))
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
                await _alert(query, _tr(state, "invalid_cardinality"))
                return
        await _slots(query, context, state)
        return
    if action == "bound":
        bound = state.get("trigger_bound")
        if len(params) > 1 and params[1] == "start":
            if not state["trigger_draft"]["action"].get("target_slots") or "trigger_option" not in state:
                await _alert(query, _tr(state, "select_option_slot"))
                return
            state["trigger_bound"] = {}
            await _bound_selector(query, context, db, state, "binding")
            return
        if not isinstance(bound, dict) or len(params) < 3 or params[1] not in {"binding", "resource", "op"}:
            await _alert(query, _tr(state, "bound_editor_expired"))
            return
        kind = params[1]
        if kind == "op" and params[2] in {"add", "set"}:
            if not {"binding", "resource"} <= set(bound):
                await _alert(query, _tr(state, "bound_selection_expired"))
                return
            bound["operation"] = params[2]
            await _prompt(query, context, state, "bound_value")
            return
        if len(params) < 4:
            await _alert(query, _tr(state, "bound_selection_expired"))
            return
        if params[2] == "p" and params[3].isdigit():
            await _bound_selector(query, context, db, state, kind, int(params[3]))
            return
        if params[2] != "s":
            await _alert(query, _tr(state, "bound_selection_expired"))
            return
        values = ([name for slot in state["trigger_draft"]["action"].get("target_slots", [])
                   for name in slot["bindings"]] if kind == "binding" else _bound_resources(db))
        value = resolve_selector(values, params[3])
        if value is None:
            await _alert(query, _tr(state, "bound_selection_changed"))
            return
        if kind == "binding":
            bound["binding"] = value
            await _bound_selector(query, context, db, state, "resource")
        else:
            bound["resource"] = value
            await _show(query, context, state, _tr(state, "choose_operation"), _markup(
                [(_tr(state, "add"), "bound:op:add"), (_tr(state, "set"), "bound:op:set")],
                [(_tr(state, "back"), "stages")]))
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
                await _alert(query, _tr(state, "invalid_stage"))
                return
            if stages:
                stages[-1]["options"][0]["result"] = "continue"
            stages.append(_new_stage(kind, draft["source"].get("country", ""), context.application.bot_data["i18n"]))
        elif params[1] == "remove" and params[2].isdigit() and int(params[2]) < len(stages):
            stages.pop(int(params[2]))
            _finalize_last_stage(stages)
        elif params[1] == "target" and params[2].isdigit() and int(params[2]) < len(stages):
            index = int(params[2])
            if stages[index]["kind"] == "admin_approval":
                await _alert(query, _tr(state, "admin_scope_fixed"))
                return
            state["trigger_stage_target_index"] = index
            await _selector(query, context, db, state, "stage_country")
            return
        elif params[1] in {"up", "down"} and params[2].isdigit():
            index = int(params[2])
            other = index - 1 if params[1] == "up" else index + 1
            if 0 <= index < len(stages) and 0 <= other < len(stages):
                stages[index], stages[other] = stages[other], stages[index]
                _finalize_last_stage(stages)
        await _stages(query, context, state)
        return
    if action == "option_add" and len(params) > 1 and params[1].isdigit():
        stages = state["trigger_draft"]["action"]["stages"]
        index = int(params[1])
        if 0 <= index < len(stages) and stages[index]["kind"] == "choice" and len(stages[index]["options"]) < 8:
            stages[index]["options"].append({"id": uuid4().hex[:8],
                                               "label": _default_option_label(context.application.bot_data["i18n"], "new_option"),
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
        await _option(query, context, db, state, int(params[1]), params[2])
        return
    if action == "result" and len(params) > 1:
        index, option_id = state.get("trigger_option", (-1, ""))
        stages = state["trigger_draft"]["action"]["stages"]
        if 0 <= index < len(stages):
            option = next((o for o in stages[index]["options"] if o["id"] == option_id), None)
            if option is not None and params[1] in {"success", "failure", "continue"}:
                if params[1] == "continue" and index == len(stages) - 1:
                    await _alert(query, _tr(state, "final_cannot_continue"))
                    return
                option["result"] = params[1]
                await _option(query, context, db, state, index, option_id)
                return
        await _alert(query, _tr(state, "option_unavailable"))
        return
    if action == "help":
        editor = len(params) > 1 and params[1] == "editor"
        draft = state.get("trigger_draft")
        if editor and not isinstance(draft, dict):
            await _alert(query, _tr(state, "draft_expired"))
            return
        source_kind = draft.get("source", {}).get("kind") if editor else None
        field = {"resource_gain": "source_gain", "spirit_tick": "source_tick",
                 "construction_count": "source_counters", "completed_trade_count": "source_counters",
                 "world_war_changed": "source_war", "world_war_war_active": "source_war"}.get(source_kind, "")
        await render_admin_help(query, state["translator"], "triggers", field=field,
                                back_callback=f"{ROOT}:{'editor' if editor else 'home'}", context=context)
        return
    await _alert(query, _tr(state, "action_unavailable"))
