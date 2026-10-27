"""National Spirit Admin lifecycle and diagnostics."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
from secrets import token_urlsafe
from typing import Any, Mapping

from telegram import InlineKeyboardButton as Button, InlineKeyboardMarkup as Markup
from telegram.constants import ParseMode

from ..application.spirits import SpiritService
from ..domain.campaign_modifiers import PURCHASE_MODIFIER_KEYS, SUPPORTED_MODIFIER_KEYS
from ..domain.spirits import SpiritError, normalize_spirit
from ..presentation import modifier_label, paginate_markdown_html
from .admin_common import (_admin_state, _build_list_keyboard, _clear_awaiting_input,
                           _display_input_prompt, _resolve_keyboard_token)
from .admin_help import render_admin_help, validation_text
from .common import _set_awaiting_input


ROOT = "admin:spirits"


def _tr(state, key, **kwargs):
    return state["translator"]("spirits", key, **kwargs)


def _button(state, key, route):
    return Button(_tr(state, key), callback_data=f"{ROOT}:{route}")


def _edit_button(state, key, route):
    return _button(state, key, f"{route}:{state['spirit_editor_nonce']}")


def _back(state, route):
    return Button(state["translator"]("general", "back", default="⬅️ Back"),
                  callback_data=route)


async def _show(query, context, text, rows):
    _clear_awaiting_input(context)
    await query.edit_message_text(text, parse_mode=ParseMode.HTML,
                                  reply_markup=Markup(rows))


def _records(service, actor):
    raw = service.evidence(actor_user_id=actor)
    if not isinstance(raw, Mapping):
        return [("collection", None, "Spirit collection is malformed")]
    items = []
    for key, value in raw.items():
        try:
            record = normalize_spirit(value)
            if record["id"] != key:
                raise SpiritError("collection key differs from Spirit ID")
            items.append((str(key), record, ""))
        except (ValueError, TypeError) as exc:
            items.append((str(key), None, str(exc)))
    return items


def _reference_text(state, reference):
    if not reference:
        return _tr(state, "none")
    if reference.startswith("Control Decision in "):
        return _tr(state, "reference_decision", country=campaign_text(reference[len("Control Decision in "):], state["translator"]))
    collections = {
        "trigger_definitions": "reference_trigger_definition",
        "trigger_occurrences": "reference_trigger_occurrence",
        "resolutions": "reference_resolution",
        "scheduled_campaign_effects": "reference_scheduled_effect",
        "campaign_modifiers": "reference_campaign_modifier",
    }
    for prefix, key in collections.items():
        if reference.startswith(prefix + ":"):
            return _tr(state, key, record=reference[len(prefix) + 1:])
    return reference


async def _countries(query, context, db, state, page=0):
    items = sorted(db.snapshot().get("countries", {}))
    keyboard = _build_list_keyboard(
        context, items, page, f"{ROOT}:countries", "admin:panel",
        lambda item: (campaign_text(item, state["translator"]), item), _tr(state, "empty_countries"),
        token_prefix=token_urlsafe(5), translate=state["translator"])
    await _show(query, context, _tr(state, "choose_country"), keyboard.inline_keyboard)


async def _list(query, context, db, state, page=0):
    country = state.get("spirit_country")
    items = _records(SpiritService(db, config=context.application.bot_data["config"]),
                     query.from_user.id)
    if country:
        items = [item for item in items if item[1] is None or item[1]["country"] == country]
    keyboard = _build_list_keyboard(
        context, items, page, f"{ROOT}:list", ROOT,
        lambda item: (("⚠️ " + item[0][:48]) if item[1] is None else
                      ("✅ " if item[1]["active"] else "⏸️ ") + campaign_text(item[1]["name"], state["translator"])[:48], item[0]),
        _tr(state, "empty"), token_prefix=token_urlsafe(5),
        translate=state["translator"])
    rows = list(keyboard.inline_keyboard[:-1])
    rows.append([_button(state, "new", "new")])
    rows.append(keyboard.inline_keyboard[-1])
    title = escape(campaign_text(country, state["translator"])) if country else _tr(state, "all_countries")
    await _show(query, context, _tr(state, "list_heading", country=title), rows)


def _lookup(db, spirit_id):
    raw = db.snapshot().get("spirits", {})
    if not isinstance(raw, Mapping):
        return None, "Spirit collection is malformed"
    if spirit_id not in raw:
        return None, "Spirit record is unavailable"
    try:
        record = normalize_spirit(raw[spirit_id])
        if record["id"] != spirit_id:
            raise SpiritError("collection key differs from Spirit ID")
        return record, ""
    except (ValueError, TypeError) as exc:
        return None, str(exc)


async def _editor(query, context, db, state, message=""):
    draft = state.get("spirit_draft")
    if not isinstance(draft, dict):
        await query.answer(_tr(state, "draft_expired"), show_alert=True)
        return
    original = draft.get("id")
    revision = draft.get("revision", 0)
    saved, _ = _lookup(db, original) if original else (None, "")
    fields = ("name", "description", "modifiers", "manual_action")
    changed = {field for field in fields if saved is None or draft.get(field) != saved.get(field)}

    def field_label(key):
        return _tr(state, key) + (_tr(state, "unsaved_marker") if key in changed else "")

    description = campaign_text(draft["description"], state["translator"])
    preview = escape(description[:50]) + ("…" if len(description) > 50 else "")
    mods = "\n".join(f"{escape(modifier_label(key, state['translator']))}: ×{value}"
                     for key, value in draft["modifiers"].items())
    lines = [_tr(state, "editor_heading"),
             f"ID: <code>{escape(original or _tr(state, 'new_id'))}</code>",
             f"{_tr(state, 'revision')}: {revision}",
             f"{_tr(state, 'country')}: {escape(campaign_text(draft['country'], state['translator']))}"]
    if saved:
        active = _tr(state, "active") if saved["active"] else _tr(state, "inactive")
        lines.append(_tr(state, "saved_state", active=active, revision=saved["revision"]))
        if saved["revision"] != revision:
            lines.append(_tr(state, "stale_revision"))
    elif original:
        lines.append(_tr(state, "saved_unavailable"))
    else:
        active = _tr(state, "active") if draft["active"] else _tr(state, "inactive")
        lines.append(_tr(state, "new_state", active=active))
    lines.extend([_tr(state, "activation_hint") if original else _tr(state, "create_hint"),
                  _tr(state, "draft_heading"),
                  _tr(state, "draft_dirty") if changed else _tr(state, "draft_clean"),
                  f"{field_label('name')}: {escape(campaign_text(draft['name'], state['translator']))}",
                  f"{field_label('description')}: {preview}",
                  f"{field_label('modifiers')}:\n{mods or _tr(state, 'none')}",
                  f"{field_label('manual_action')}:" + ("" if draft.get("manual_action") else f" {_tr(state, 'none')}")])
    if draft.get("manual_action"):
        lines.extend(f"{lang.upper()}: {escape(draft['manual_action'][lang][:300])}" for lang in ("uk", "en"))
    lines.extend([_tr(state, "save_hint"), _tr(state, "back_hint")])
    if original:
        reference = SpiritService(db, config=context.application.bot_data["config"]).reference(
            actor_user_id=query.from_user.id, spirit_id=original)
        reference_text = _reference_text(state, reference)
        lines.append(f"{_tr(state, 'reference')}: "
                     f"{escape(reference_text[:100])}{'…' if len(reference_text) > 100 else ''}")
    if message:
        lines.insert(1, escape(message[:200]) + ("…" if len(message) > 200 else ""))
    rows = [[_edit_button(state, "edit_name", "input:name"),
             _edit_button(state, "edit_description", "input:description")],
            [_edit_button(state, "append_description", "input:append"),
             _edit_button(state, "view_description", "description:0")],
            [Button(state["translator"]("campaign_display", "edit_manual"),
                    callback_data=f"{ROOT}:input:manual_action:{state['spirit_editor_nonce']}")],
            [_edit_button(state, "edit_modifiers", "modifiers")],
            [_edit_button(state, "save", "save")]]
    if original:
        if saved:
            rows.append([_edit_button(state, "activate" if not saved["active"] else "deactivate",
                                 "state:1" if not saved["active"] else "state:0")])
        if reference:
            rows.append([_edit_button(state, "view_reference", "reference:0")])
        rows.append([_edit_button(state, "delete", "delete")])
    rows.append([_edit_button(state, "help", "help:editor"), _back(state, f"{ROOT}:list")])
    await _show(query, context, "\n".join(lines), rows)


async def _modifiers(query, context, state):
    draft = state.get("spirit_draft")
    if not isinstance(draft, dict):
        await query.answer(_tr(state, "draft_expired"), show_alert=True)
        return
    rows = []
    for index, key in enumerate(SUPPORTED_MODIFIER_KEYS):
        value = draft["modifiers"].get(key)
        label = f"{modifier_label(key, state['translator'])}: ×{value if value is not None else '—'}"
        rows.append([Button(label[:80], callback_data=f"{ROOT}:modifier:{index}:{state['spirit_editor_nonce']}")])
    rows.append([_back(state, f"{ROOT}:editor:{state['spirit_editor_nonce']}")])
    await _show(query, context, _tr(state, "modifier_heading"), rows)


async def _description(query, context, state, page):
    draft = state.get("spirit_draft")
    if not isinstance(draft, dict):
        await query.answer(_tr(state, "draft_expired"), show_alert=True)
        return
    pages = paginate_markdown_html(campaign_text(draft["description"], state["translator"]))
    page = max(0, min(page, len(pages) - 1))
    text = (f"<b>{escape(campaign_text(draft['name'], state['translator']) or _tr(state, 'new_id'))}</b> "
            f"({page + 1}/{len(pages)})\n\n{pages[page] or _tr(state, 'none')}")
    rows = []
    nav = []
    nonce = state["spirit_editor_nonce"]
    if page:
        nav.append(Button(state["translator"]("admin_list_navigation", "prev", default="⬅️ Prev"),
                          callback_data=f"{ROOT}:description:{page - 1}:{nonce}"))
    if page + 1 < len(pages):
        nav.append(Button(state["translator"]("admin_list_navigation", "next", default="Next ➡️"),
                          callback_data=f"{ROOT}:description:{page + 1}:{nonce}"))
    if nav:
        rows.append(nav)
    rows.append([_back(state, f"{ROOT}:editor:{nonce}")])
    await _show(query, context, text, rows)


async def _reference_view(query, context, db, state, page):
    draft = state.get("spirit_draft")
    if not isinstance(draft, dict) or not draft.get("id"):
        await query.answer(_tr(state, "draft_expired"), show_alert=True)
        return
    reference = SpiritService(db, config=context.application.bot_data["config"]).reference(
        actor_user_id=query.from_user.id, spirit_id=draft["id"])
    value = _reference_text(state, reference)
    pages = [value[index:index + 300] for index in range(0, len(value), 300)] or [""]
    page = max(0, min(page, len(pages) - 1))
    nonce = state["spirit_editor_nonce"]
    rows = []
    nav = []
    if page:
        nav.append(Button(state["translator"]("admin_list_navigation", "prev", default="⬅️ Prev"),
                          callback_data=f"{ROOT}:reference:{page - 1}:{nonce}"))
    if page + 1 < len(pages):
        nav.append(Button(state["translator"]("admin_list_navigation", "next", default="Next ➡️"),
                          callback_data=f"{ROOT}:reference:{page + 1}:{nonce}"))
    if nav:
        rows.append(nav)
    rows.append([_back(state, f"{ROOT}:editor:{nonce}")])
    await _show(query, context,
                f"<b>{_tr(state, 'reference')}</b> ({page + 1}/{len(pages)})\n\n"
                f"{escape(pages[page])}", rows)


async def _prompt(query, context, state, field):
    if field not in {"name", "description", "append", "modifier", "manual_action"} or "spirit_draft" not in state:
        await query.answer(_tr(state, "draft_expired"), show_alert=True)
        return
    state["spirit_input"] = field
    state["input_header"] = (state["translator"]("campaign_display", "prompt_manual") if field == "manual_action"
                             else _tr(state, "prompt_" + field))
    nonce = state["spirit_editor_nonce"]
    state["input_back_callback"] = f"{ROOT}:modifiers:{nonce}" if field == "modifier" else f"{ROOT}:editor:{nonce}"
    state["input_cancel_callback"] = f"{ROOT}:editor:{nonce}"
    _set_awaiting_input(context, {"flow": "admin", "handler": "spirit_input"})
    await _display_input_prompt(context, state, state["input_header"], query=query)


async def handle_admin_spirits(query, params, context, config, db):
    state = _admin_state(context)
    service = SpiritService(db, config=config)
    action = params[0] if params else "home"
    editor_action = action in {"editor", "description", "reference", "modifiers", "modifier", "input", "save",
                               "state", "delete", "delete_confirm"} or (
                                   action == "help" and len(params) > 1 and params[1] == "editor")
    if editor_action:
        if not params or params[-1] != state.get("spirit_editor_nonce"):
            await query.answer(_tr(state, "selection_expired"), show_alert=True)
            return
        params = params[:-1]
    if action == "home":
        state.pop("spirit_country", None)
        await _show(query, context, _tr(state, "heading"), [
            [_button(state, "choose_country_button", "countries")],
            [_button(state, "all_countries_button", "list")],
            [_button(state, "help", "help:home"), _back(state, "admin:panel")]])
        return
    if action == "help":
        back = f"{ROOT}:editor:{state['spirit_editor_nonce']}" if params[1:] == ["editor"] else ROOT
        await render_admin_help(query, state["translator"], "spirits", back_callback=back, context=context)
        return
    if action == "countries":
        if len(params) == 3 and params[1] == "page" and params[2].isdigit():
            await _countries(query, context, db, state, int(params[2]))
        elif len(params) == 3 and params[1] == "select":
            country = _resolve_keyboard_token(context, f"{ROOT}:countries", params[2])
            if country not in db.snapshot().get("countries", {}):
                await query.answer(_tr(state, "selection_expired"), show_alert=True)
                return
            state["spirit_country"] = country
            await _list(query, context, db, state)
        else:
            await _countries(query, context, db, state)
        return
    if action == "list":
        if len(params) == 3 and params[1] == "select":
            spirit_id = _resolve_keyboard_token(context, f"{ROOT}:list", params[2])
            if spirit_id is None:
                await query.answer(_tr(state, "selection_expired"), show_alert=True)
                return
            record, problem = _lookup(db, spirit_id)
            if record is None:
                await _show(query, context,
                            f"⚠️ <code>{escape(spirit_id)}</code>\n{escape(problem)}",
                            [[_back(state, f"{ROOT}:list")]])
                return
            state["spirit_draft"] = record
            state["spirit_editor_nonce"] = token_urlsafe(5)
            await _editor(query, context, db, state)
        else:
            page = int(params[2]) if len(params) == 3 and params[1] == "page" and params[2].isdigit() else 0
            await _list(query, context, db, state, page)
        return
    if action == "new":
        country = state.get("spirit_country")
        if country not in db.snapshot().get("countries", {}):
            await _countries(query, context, db, state)
            return
        state["spirit_draft"] = {"country": country, "name": "", "description": "",
                                 "active": True, "modifiers": {}}
        state["spirit_editor_nonce"] = token_urlsafe(5)
        await _editor(query, context, db, state)
        return
    if action == "editor":
        await _editor(query, context, db, state)
        return
    if action == "description" and len(params) == 2 and params[1].isdigit():
        await _description(query, context, state, int(params[1]))
        return
    if action == "reference" and len(params) == 2 and params[1].isdigit():
        await _reference_view(query, context, db, state, int(params[1]))
        return
    if action == "modifiers":
        await _modifiers(query, context, state)
        return
    if action == "modifier" and len(params) == 2 and params[1].isdigit():
        index = int(params[1])
        if index >= len(SUPPORTED_MODIFIER_KEYS):
            await query.answer(_tr(state, "selection_expired"), show_alert=True)
            return
        state["spirit_modifier"] = SUPPORTED_MODIFIER_KEYS[index]
        await _prompt(query, context, state, "modifier")
        return
    if action == "input" and len(params) == 2:
        await _prompt(query, context, state, params[1])
        return
    draft = state.get("spirit_draft")
    if not isinstance(draft, dict):
        await query.answer(_tr(state, "draft_expired"), show_alert=True)
        return
    if action == "save":
        if not draft["name"].strip():
            await _editor(query, context, db, state, _tr(state, "name_required"))
            return
        try:
            result = service.save(actor_user_id=query.from_user.id, candidate=draft,
                                  expected_revision=draft.get("revision", 0))
        except (ValueError, TypeError) as exc:
            await _editor(query, context, db, state, validation_text(state["translator"], error=exc))
            return
        if result.spirit and result.status in {"created", "updated"}:
            state["spirit_draft"] = result.spirit
            state["spirit_editor_nonce"] = token_urlsafe(5)
        await _editor(query, context, db, state, _tr(state, result.status))
        return
    if action == "state" and len(params) == 2 and params[1] in {"0", "1"}:
        if not draft.get("id"):
            await _editor(query, context, db, state, _tr(state, "save_first"))
            return
        try:
            result = service.set_active(actor_user_id=query.from_user.id,
                                        spirit_id=draft["id"], active=params[1] == "1",
                                        expected_revision=draft["revision"])
        except (ValueError, TypeError) as exc:
            await _editor(query, context, db, state, validation_text(state["translator"], error=exc))
            return
        if result.spirit and result.status in {"updated", "unchanged"}:
            state["spirit_draft"] = {
                **draft, "active": result.spirit["active"],
                "revision": result.spirit["revision"],
            }
            state["spirit_editor_nonce"] = token_urlsafe(5)
            message = _tr(state, "activation_applied") if result.status == "updated" else _tr(state, "activation_unchanged")
        else:
            message = _tr(state, result.status)
        await _editor(query, context, db, state, message)
        return
    if action == "delete":
        if not draft.get("id"):
            await _editor(query, context, db, state, _tr(state, "save_first"))
            return
        rows = [[_edit_button(state, "confirm_delete", "delete_confirm")],
                [_back(state, f"{ROOT}:editor:{state['spirit_editor_nonce']}")]]
        await _show(query, context, _tr(state, "delete_prompt", name=escape(campaign_text(draft["name"], state["translator"]))), rows)
        return
    if action == "delete_confirm":
        try:
            result = service.delete(actor_user_id=query.from_user.id,
                                    spirit_id=draft["id"], expected_revision=draft["revision"])
        except (ValueError, TypeError) as exc:
            await _editor(query, context, db, state, validation_text(state["translator"], error=exc))
            return
        if result.status == "deleted":
            state.pop("spirit_draft", None)
            await _list(query, context, db, state)
            return
        reason = (f"{_tr(state, result.status)}: {_reference_text(state, result.reference)}"
                  if result.reference else _tr(state, result.status))
        await _editor(query, context, db, state, reason)
        return
    await query.answer(_tr(state, "selection_expired"), show_alert=True)


async def apply_spirit_input(context, db, value, message):
    state = _admin_state(context)
    draft = state.get("spirit_draft")
    field = state.get("spirit_input")
    if not isinstance(draft, dict) or field not in {"name", "description", "append", "modifier", "manual_action"}:
        await message.reply_text(_tr(state, "draft_expired"))
        _clear_awaiting_input(context)
        return
    if field == "modifier":
        key = state.get("spirit_modifier")
        if key not in SUPPORTED_MODIFIER_KEYS:
            await message.reply_text(_tr(state, "selection_expired"))
            return
        if value.casefold() in {"remove", "clear"}:
            draft["modifiers"].pop(key, None)
        else:
            try:
                from ..domain.campaign_modifiers import _multiplier
                draft["modifiers"][key] = _multiplier(
                    value.replace(",", "."), allow_zero=key in PURCHASE_MODIFIER_KEYS)
            except (ValueError, TypeError, OverflowError):
                await message.reply_text(_tr(state, "invalid_multiplier"))
                return
    elif field == "manual_action":
        from ..domain.manual_actions import parse_manual_action
        try:
            manual = parse_manual_action(value)
        except ValueError:
            await message.reply_text(state["translator"]("campaign_display", "invalid_manual"))
            return
        if manual:
            draft["manual_action"] = manual
        else:
            draft.pop("manual_action", None)
    elif field == "append":
        draft["description"] += value
    else:
        draft[field] = "" if field == "description" and value.casefold() == "clear" else value
    _clear_awaiting_input(context)
    state["spirit_editor_nonce"] = token_urlsafe(5)
    await message.reply_text(_tr(state, "draft_updated"), reply_markup=Markup([
        [_edit_button(state, "back_to_editor", "editor")]]))
