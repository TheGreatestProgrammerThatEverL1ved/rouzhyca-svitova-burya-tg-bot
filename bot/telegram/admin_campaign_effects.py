"""Admin lifecycle for persisted Scheduled Campaign Effects."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..domain.campaign_effects import ScheduledCampaignEffect
from ..i18n import Translator
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_pagination_row,
    _clear_awaiting_input,
    _display_input_prompt,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_keyboard_token,
    _store_message_context,
)
from .admin_entities import _sorted_countries
from .admin_help import render_admin_help
from .admin_primitives import (
    parse_assignments,
    parse_conditions,
    render_conditions_html,
    render_effects_html,
    spirit_names,
)
from .common import _paginate, _set_awaiting_input
from .campaign_preview import assessment_text, preview_page


_LIST_NAMESPACE = "admin:campaign_effects:list"
_TARGET_NAMESPACE = "admin:campaign_effects:targets"


def _tr(translate: Translator, key: str, default: str, **kwargs: Any) -> str:
    return translate("campaign_effects", key, default=default, **kwargs)


def _parse_changes(value: str) -> Optional[dict[str, int]]:
    entries = [entry.strip() for entry in re.split(r"[,\n]+", value) if entry.strip()]
    if not entries:
        return {}
    changes: dict[str, int] = {}
    for entry in entries:
        if ":" not in entry:
            return None
        raw_name, raw_delta = entry.split(":", 1)
        name = raw_name.strip()
        if not name:
            return None
        try:
            delta = int(raw_delta.strip())
        except ValueError:
            return None
        if delta:
            changes[name] = delta
        else:
            changes.pop(name, None)
    return changes


def _effect_text(
    effect: Mapping[str, Any], translate: Translator,
    names: Mapping[str, str] | None = None,
) -> str:
    enabled = bool(effect.get("enabled", True))
    status = _tr(
        translate,
        "status_enabled" if enabled else "status_disabled",
        "Enabled" if enabled else "Disabled",
    )
    scope = str(effect.get("scope", ""))
    if scope == "global":
        scope_text = _tr(translate, "scope_global", "Global")
        targets_text = _tr(translate, "not_applicable", "Not applicable")
        changes = effect.get("global_changes", {})
    else:
        scope_text = _tr(translate, "scope_country", "Country resources")
        target_mode = str(effect.get("target_mode", ""))
        if target_mode == "all":
            targets_text = _tr(translate, "targets_all", "All countries")
        else:
            country_names = ", ".join(
                escape(campaign_text(str(name), translate)) for name in effect.get("target_countries", [])
            )
            targets_text = country_names or _tr(translate, "none", "None")
        changes = effect.get("resource_changes", {})
    end_move = effect.get("end_move")
    end_text = (
        _tr(translate, "no_end", "no end")
        if end_move is None
        else str(end_move)
    )
    conditions = effect.get("conditions", [])
    conditions_text = (
        render_conditions_html(conditions, translate, names)
        if conditions
        else _tr(translate, "none", "None")
    )
    changes_text = (
        "\n".join(
            f"• <code>{escape(str(name))}</code>: {int(delta):+d}"
            for name, delta in changes.items()
        )
        if changes
        else _tr(translate, "none", "None")
    )
    typed_text = render_effects_html(effect.get("effects", []), translate, names)
    if typed_text:
        changes_text = ("" if not changes else changes_text + "\n") + typed_text
    schedule = _tr(
        translate,
        "schedule_value",
        "start {start}, end {end}, every {every} move(s)",
        start=effect.get("start_move"),
        end=end_text,
        every=effect.get("every_moves"),
    )
    return _tr(
        translate,
        "detail",
        (
            "<b>{name}</b>\n"
            "ID: <code>{id}</code>\n"
            "Status: {status}\n"
            "Scope: {scope}\n"
            "Targets: {targets}\n"
            "Schedule: {schedule}\n\n"
            "<b>Conditions</b>\n{conditions}\n\n"
            "<b>Changes</b>\n{changes}"
        ),
        name=escape(campaign_text(str(effect.get("name", "")), translate)),
        id=escape(str(effect.get("id", ""))),
        status=escape(status),
        scope=escape(scope_text),
        targets=targets_text,
        schedule=escape(schedule),
        conditions=conditions_text,
        changes=changes_text,
    )


async def _edit_state_message(
    context,
    state: Dict[str, Any],
    text: str,
    markup: InlineKeyboardMarkup,
    *,
    query=None,
) -> None:
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=markup
        )
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


def _list_keyboard(
    context,
    effects: Iterable[Mapping[str, Any]],
    page: int,
    translate: Translator,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(list(effects), page)
    state = _admin_state(context)
    _reset_keyboard_tokens(state, _LIST_NAMESPACE)
    for effect in visible:
        effect_id = str(effect.get("id", ""))
        token = _register_keyboard_token(
            state, _LIST_NAMESPACE, effect_id, prefix="e"
        )
        marker = "✅" if effect.get("enabled", True) else "🚫"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{marker} {campaign_text(effect.get('name') or effect_id, translate)}",
                    callback_data=f"{_LIST_NAMESPACE}:select:{token}",
                )
            ]
        )
    if not visible:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_tr(translate, "list_empty", "No scheduled effects"),
                    callback_data="admin:noop",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                _LIST_NAMESPACE, current_page, total_pages, translate=translate
            )
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=_tr(translate, "create_button", "➕ Create effect"),
                callback_data="admin:campaign_effects:new",
            ),
            InlineKeyboardButton(
                text=translate("admin_help", "button", default="❓ Help"),
                callback_data="admin:campaign_effects:help:list",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:panel:back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


async def _render_list(
    query,
    context,
    db: Database,
    state: Dict[str, Any],
    *,
    page: int = 0,
    highlight: Optional[str] = None,
) -> None:
    translate = state["translator"]
    effects = db.list_scheduled_effects()
    text = _tr(
        translate,
        "list_header",
        "<b>Scheduled Campaign Effects</b>\nSelect an effect to view or manage it.",
    )
    if highlight:
        text = f"{text}\n\n{highlight}"
    state["list_page"] = page
    await _edit_state_message(
        context,
        state,
        text,
        _list_keyboard(context, effects, page, translate),
        query=query,
    )


def _detail_keyboard(effect: Mapping[str, Any], translate: Translator) -> InlineKeyboardMarkup:
    toggle = _tr(
        translate,
        "disable_button" if effect.get("enabled", True) else "enable_button",
        "🚫 Disable" if effect.get("enabled", True) else "✅ Enable",
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=toggle,
                    callback_data="admin:campaign_effects:detail:toggle",
                ),
                InlineKeyboardButton(
                    text=_tr(translate, "edit_button", "✏️ Edit"),
                    callback_data="admin:campaign_effects:detail:edit",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_tr(translate, "delete_button", "🗑️ Delete"),
                    callback_data="admin:campaign_effects:detail:delete",
                ),
                InlineKeyboardButton(
                    text=translate("admin_help", "button", default="❓ Help"),
                    callback_data="admin:campaign_effects:help:detail",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_effects:list",
                )
            ],
        ]
    )


async def _render_detail(query, context, state: Dict[str, Any], effect: Mapping[str, Any]) -> None:
    await _edit_state_message(
        context,
        state,
        _effect_text(effect, state["translator"],
                     spirit_names(context.application.bot_data["db"].snapshot())),
        _detail_keyboard(effect, state["translator"]),
        query=query,
    )


async def _expired(query, context, db: Database, state: Dict[str, Any]) -> None:
    translate = state["translator"]
    await query.answer(
        _tr(translate, "expired", "This selection expired. Please start again."),
        show_alert=True,
    )
    state.pop("selected_effect_id", None)
    await _render_list(query, context, db, state, page=0)


async def _prompt_name(context, state: Dict[str, Any], *, query=None) -> None:
    draft = state.get("draft", {})
    current = escape(campaign_text(str(draft.get("name") or _tr(state["translator"], "none", "None")), state["translator"]))
    header = _tr(
        state["translator"],
        "prompt_name",
        "Enter the effect name (current: {current}).",
        current=current,
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_effects:help:name",
            "input_header": header,
            "input_back_callback": (
                "admin:campaign_effects:detail"
                if state.get("editing")
                else "admin:campaign_effects:list"
            ),
            "input_cancel_callback": "admin:campaign_effects:list",
        }
    )
    _set_awaiting_input(
        context,
        {"flow": "admin", "handler": "campaign_effect_name", "input_type": "string"},
    )
    await _display_input_prompt(context, state, header, query=query)


async def _render_scope(context, state: Dict[str, Any], *, query=None) -> None:
    translate = state["translator"]
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_tr(translate, "scope_country_button", "🏳️ Country resources"),
                    callback_data="admin:campaign_effects:scope:country",
                ),
                InlineKeyboardButton(
                    text=_tr(translate, "scope_global_button", "🌐 Global variables"),
                    callback_data="admin:campaign_effects:scope:global",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=translate("admin_help", "button", default="❓ Help"),
                    callback_data="admin:campaign_effects:help:scope",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_effects:name",
                )
            ],
        ]
    )
    await _edit_state_message(
        context,
        state,
        _tr(
            translate,
            "prompt_scope",
            "Choose whether this effect changes country resources or global variables.",
        ),
        markup,
        query=query,
    )


async def _render_target_mode(context, state: Dict[str, Any], *, query=None) -> None:
    translate = state["translator"]
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_tr(translate, "target_one_button", "1️⃣ One country"),
                    callback_data="admin:campaign_effects:target_mode:one",
                ),
                InlineKeyboardButton(
                    text=_tr(translate, "target_selected_button", "☑️ Selected countries"),
                    callback_data="admin:campaign_effects:target_mode:selected",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_tr(translate, "target_all_button", "🌍 All countries"),
                    callback_data="admin:campaign_effects:target_mode:all",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_effects:scope",
                )
            ],
        ]
    )
    markup = InlineKeyboardMarkup([*markup.inline_keyboard, [InlineKeyboardButton(
        translate("admin_help", "button"), callback_data="admin:campaign_effects:help:target_mode")]])
    await _edit_state_message(
        context,
        state,
        _tr(translate, "prompt_target_mode", "Choose the country target mode."),
        markup,
        query=query,
    )


def _target_keyboard(
    context,
    state: Dict[str, Any],
    countries: List[Dict[str, Any]],
    page: int,
) -> InlineKeyboardMarkup:
    translate = state["translator"]
    visible, total_pages, current_page = _paginate(countries, page)
    selected = {
        str(name).casefold()
        for name in state.get("draft", {}).get("target_countries", [])
    }
    rows: list[list[InlineKeyboardButton]] = []
    _reset_keyboard_tokens(state, _TARGET_NAMESPACE)
    action = "select" if state["draft"].get("target_mode") == "one" else "toggle"
    for info in visible:
        name = str(info.get("name", ""))
        flag = info.get("flag", "🏳️")
        marker = "✅ " if name.casefold() in selected else ""
        token = _register_keyboard_token(
            state, _TARGET_NAMESPACE, name, prefix="c"
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{marker}{flag} {campaign_text(name, translate)}",
                    callback_data=f"{_TARGET_NAMESPACE}:{action}:{token}",
                )
            ]
        )
    if not visible:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_tr(translate, "no_countries", "No countries available"),
                    callback_data="admin:noop",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                _TARGET_NAMESPACE, current_page, total_pages, translate=translate
            )
        )
    if action == "toggle":
        rows.append(
            [
                InlineKeyboardButton(
                    text=_tr(translate, "targets_done_button", "✅ Done"),
                    callback_data="admin:campaign_effects:targets:done",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:campaign_effects:target_mode",
            )
        ]
    )
    rows.append([InlineKeyboardButton(
        translate("admin_help", "button"), callback_data="admin:campaign_effects:help:targets")])
    return InlineKeyboardMarkup(rows)


async def _render_targets(
    query,
    context,
    db: Database,
    state: Dict[str, Any],
    *,
    page: int = 0,
) -> None:
    countries = _sorted_countries(db.snapshot())
    state["target_page"] = page
    mode = state["draft"].get("target_mode")
    prompt = _tr(
        state["translator"],
        "prompt_target_one" if mode == "one" else "prompt_targets_selected",
        "Choose one country." if mode == "one" else "Choose countries, then press Done.",
    )
    await _edit_state_message(
        context,
        state,
        prompt,
        _target_keyboard(context, state, countries, page),
        query=query,
    )


async def _prompt_start(context, state: Dict[str, Any], *, query=None) -> None:
    draft = state["draft"]
    header = _tr(
        state["translator"],
        "prompt_start",
        "Enter the first move when this effect should run (current: {current}).",
        current=draft.get("start_move", 1),
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_effects:help:schedule_start",
            "input_header": header,
            "input_back_callback": (
                "admin:campaign_effects:target_mode"
                if draft.get("scope") == "country"
                else "admin:campaign_effects:scope"
            ),
            "input_cancel_callback": "admin:campaign_effects:list",
        }
    )
    _set_awaiting_input(
        context,
        {"flow": "admin", "handler": "campaign_effect_start", "input_type": "int"},
    )
    await _display_input_prompt(context, state, header, query=query)


async def _prompt_end(context, state: Dict[str, Any], *, query=None) -> None:
    current = state["draft"].get("end_move")
    current_text = current if current is not None else _tr(state["translator"], "no_end", "no end")
    header = _tr(
        state["translator"],
        "prompt_end",
        "Enter the last move, or none for no end (current: {current}).",
        current=current_text,
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_effects:help:schedule_end",
            "input_header": header,
            "input_back_callback": "admin:campaign_effects:schedule_start",
            "input_cancel_callback": "admin:campaign_effects:list",
        }
    )
    _set_awaiting_input(
        context,
        {"flow": "admin", "handler": "campaign_effect_end", "input_type": "string"},
    )
    await _display_input_prompt(context, state, header, query=query)


async def _prompt_every(context, state: Dict[str, Any], *, query=None) -> None:
    header = _tr(
        state["translator"],
        "prompt_every",
        "Run every how many moves from the start move? (current: {current}).",
        current=state["draft"].get("every_moves", 1),
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_effects:help:schedule_every",
            "input_header": header,
            "input_back_callback": "admin:campaign_effects:schedule_end",
            "input_cancel_callback": "admin:campaign_effects:list",
        }
    )
    _set_awaiting_input(
        context,
        {"flow": "admin", "handler": "campaign_effect_every", "input_type": "int"},
    )
    await _display_input_prompt(context, state, header, query=query)


async def _prompt_conditions(context, state: Dict[str, Any], *, query=None) -> None:
    translate = state["translator"]
    if state["draft"].get("scope") == "global":
        header = _tr(
            translate,
            "prompt_global_conditions",
            (
                "Enter global-variable comparisons, one per line; every line must pass, "
                "for example <code>global.tension &gt;= 3</code>. Country resources and "
                "war conditions are not valid here. Send <code>none</code> for no conditions."
            ),
        )
    else:
        header = _tr(
            translate,
            "prompt_conditions",
            (
                "Enter one condition per line; every line must pass. Local, global, "
                "other-country resource, and <code>at war</code> conditions are supported. "
                "Send <code>none</code> for no conditions."
            ),
        )
    current = state["draft"].get("conditions", [])
    header += "\n\n" + _tr(translate, "tree_example_global" if state["draft"].get("scope") == "global"
                           else "tree_example_country", "")
    current_text = (
        render_conditions_html(current, translate,
                               spirit_names(context.application.bot_data["db"].snapshot()))
        if current
        else _tr(translate, "none", "None")
    )
    header += "\n\n" + _tr(
        translate,
        "current_conditions",
        "Current conditions:\n{current}",
        current=current_text,
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_effects:help:conditions",
            "input_header": header,
            "input_back_callback": "admin:campaign_effects:schedule_every",
            "input_cancel_callback": "admin:campaign_effects:list",
        }
    )
    _set_awaiting_input(
        context,
        {"flow": "admin", "handler": "campaign_effect_conditions", "input_type": "string"},
    )
    await _display_input_prompt(context, state, header, query=query)


async def _prompt_changes(context, state: Dict[str, Any], *, query=None) -> None:
    scope = state["draft"].get("scope")
    translate = state["translator"]
    header = _tr(
        translate,
        "prompt_global_changes" if scope == "global" else "prompt_resource_changes",
        (
            "Enter global changes as name:delta, one per line or comma."
            if scope == "global"
            else "Enter resource changes as resource:delta, one per line or comma."
        ),
    )
    header += "\n\n" + _tr(translate, "typed_example_global" if scope == "global"
                           else "typed_example_country", "")
    current = state["draft"].get(
        "global_changes" if scope == "global" else "resource_changes", {}
    )
    current_text = (
        "\n".join(
            f"<code>{escape(str(name))}</code>: {int(delta):+d}"
            for name, delta in current.items()
        )
        if current
        else _tr(translate, "none", "None")
    )
    typed_text = render_effects_html(state["draft"].get("effects", []), translate,
                                     spirit_names(context.application.bot_data["db"].snapshot()))
    if typed_text:
        current_text += "\n" + typed_text
    header += "\n\n" + _tr(
        translate,
        "current_changes",
        "Current changes:\n{current}",
        current=current_text,
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_effects:help:changes",
            "input_header": header,
            "input_back_callback": "admin:campaign_effects:conditions",
            "input_cancel_callback": "admin:campaign_effects:list",
        }
    )
    _set_awaiting_input(
        context,
        {"flow": "admin", "handler": "campaign_effect_changes", "input_type": "string"},
    )
    await _display_input_prompt(context, state, header, query=query)


async def _render_preview(context, state: Dict[str, Any], *, query=None, page=0) -> None:
    translate = state["translator"]
    preview = dict(state["draft"])
    preview.setdefault("id", "preview")
    normalized = ScheduledCampaignEffect.from_mapping(preview).to_dict()
    text = _tr(translate, "preview_header", "<b>Preview before save</b>")
    snapshot = context.application.bot_data["db"].snapshot()
    text += "\n\n" + translate("campaign_preview", "configured")
    text += "\n\n" + _effect_text(normalized, translate, spirit_names(snapshot))
    text += "\n\n" + assessment_text(snapshot, normalized, translate, scheduled=True)
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_tr(translate, "save_button", "💾 Save"),
                    callback_data="admin:campaign_effects:preview:save",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_effects:changes",
                ),
                InlineKeyboardButton(
                    text=translate("general", "cancel", default="🚫 Cancel"),
                    callback_data="admin:campaign_effects:list",
                ),
            ],
        ]
    )
    text, markup, page = preview_page(text, markup, translate, "admin:campaign_effects", page)
    state["preview_page"] = page
    await _edit_state_message(context, state, text, markup, query=query)


async def _reply_and_repeat(user_message, context, state, message: str) -> None:
    if user_message is not None:
        await user_message.reply_text(message, parse_mode=ParseMode.HTML)
    await _display_input_prompt(context, state, state.get("input_header", ""))


def _active_draft(state: Dict[str, Any]) -> Optional[dict[str, Any]]:
    if state.get("flow") != "campaign_effects":
        return None
    draft = state.get("draft")
    return draft if isinstance(draft, dict) else None


async def _apply_campaign_effect_name(context, db: Database, value: str, user_message=None) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    draft["name"] = value.strip()
    _clear_awaiting_input(context)
    await _render_scope(context, state)


async def _apply_campaign_effect_start(context, db: Database, value: int, user_message=None) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    if value < 1:
        await _reply_and_repeat(
            user_message,
            context,
            state,
            _tr(state["translator"], "invalid_positive", "Enter an integer of at least 1."),
        )
        return
    draft["start_move"] = int(value)
    if draft.get("end_move") is not None and draft["end_move"] < value:
        draft["end_move"] = None
    _clear_awaiting_input(context)
    await _prompt_end(context, state)


async def _apply_campaign_effect_end(context, db: Database, value: str, user_message=None) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    raw = value.strip().casefold()
    if raw in {"none", "no", "clear", "-"}:
        end_move = None
    else:
        try:
            end_move = int(value.strip())
        except ValueError:
            end_move = 0
        if end_move < int(draft.get("start_move", 1)):
            await _reply_and_repeat(
                user_message,
                context,
                state,
                _tr(
                    state["translator"],
                    "invalid_end",
                    "The end move must be at least the start move.",
                ),
            )
            return
    draft["end_move"] = end_move
    _clear_awaiting_input(context)
    await _prompt_every(context, state)


async def _apply_campaign_effect_every(context, db: Database, value: int, user_message=None) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    if value < 1:
        await _reply_and_repeat(
            user_message,
            context,
            state,
            _tr(state["translator"], "invalid_positive", "Enter an integer of at least 1."),
        )
        return
    draft["every_moves"] = int(value)
    _clear_awaiting_input(context)
    await _prompt_conditions(context, state)


async def _apply_campaign_effect_conditions(context, db: Database, value: str, user_message=None) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    global_only = draft.get("scope") == "global"
    try:
        entries = parse_conditions(value, global_only=global_only)
    except ValueError as exc:
        await _reply_and_repeat(
            user_message,
            context,
            state,
            _tr(
                state["translator"],
                "invalid_condition",
                "Unsupported condition: {condition}",
                condition=escape(str(exc)),
            ),
        )
        return
    draft["conditions"] = entries
    _clear_awaiting_input(context)
    await _prompt_changes(context, state)


async def _apply_campaign_effect_changes(context, db: Database, value: str, user_message=None) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    if value.strip().lower().startswith("effects:"):
        try:
            typed = parse_assignments(value)
            preview = dict(draft, effects=typed, id=draft.get("id", "preview"))
            ScheduledCampaignEffect.from_mapping(preview)
        except ValueError as exc:
            await _reply_and_repeat(user_message, context, state, escape(str(exc)))
            return
        draft["effects"] = typed
        _clear_awaiting_input(context)
        await _render_preview(context, state)
        return
    exact_lines = [
        line for line in value.splitlines() if line.strip().lower().startswith("set ")
    ]
    delta_lines = [
        line for line in value.splitlines() if not line.strip().lower().startswith("set ")
    ]
    try:
        exact = parse_assignments("\n".join(exact_lines)) if exact_lines else None
    except ValueError as exc:
        await _reply_and_repeat(user_message, context, state, escape(str(exc)))
        return
    changes = _parse_changes("\n".join(delta_lines))
    invalid = (
        changes is None
        or (not changes and not exact and not draft.get("effects"))
        or (draft.get("scope") == "global" and (exact or "move_number" in changes))
    )
    if invalid:
        await _reply_and_repeat(
            user_message,
            context,
            state,
            _tr(
                state["translator"],
                "invalid_changes",
                "Provide at least one non-zero name:delta entry. move_number cannot be changed.",
            ),
        )
        return
    candidate = dict(draft)
    if draft.get("scope") == "global":
        candidate["global_changes"] = changes
        candidate["resource_changes"] = {}
    else:
        candidate["resource_changes"] = changes
        candidate["global_changes"] = {}
        if exact is not None:
            candidate["effects"] = exact
    try:
        preview = dict(candidate)
        preview.setdefault("id", "preview")
        ScheduledCampaignEffect.from_mapping(preview)
    except ValueError as exc:
        await _reply_and_repeat(
            user_message,
            context,
            state,
            _tr(
                state["translator"],
                "invalid_definition",
                "The effect is invalid: {error}",
                error=escape(str(exc)),
            ),
        )
        return
    draft.update(candidate)
    _clear_awaiting_input(context)
    await _render_preview(context, state)


async def _admin_campaign_effects(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    _clear_awaiting_input(context)
    state.pop("input_help_callback", None)

    if not params:
        state.clear()
        state.update({"translator": translate, "flow": "campaign_effects"})
        await _render_list(query, context, db, state)
        return

    action = params[0]
    if action == "help":
        destination = params[1] if len(params) > 1 else "list"
        draft_fields = {
            "changes", "conditions", "name", "preview", "schedule_end", "schedule_every",
            "schedule_start", "scope", "target_mode", "targets",
        }
        if destination in draft_fields and _active_draft(state) is None:
            await _expired(query, context, db, state)
            return
        if destination == "detail":
            effect = db.get_scheduled_effect(state.get("selected_effect_id") or "")
            if effect is None:
                await _expired(query, context, db, state)
                return
        back_callbacks = {field: f"admin:campaign_effects:{field}" for field in draft_fields}
        back_callbacks["preview"] = f"admin:campaign_effects:preview:page:{int(state.get('preview_page', 0))}"
        back_callbacks["detail"] = "admin:campaign_effects:detail"
        await render_admin_help(
            query,
            translate,
            "campaign_effects",
            back_callback=back_callbacks.get(
                destination, "admin:campaign_effects:list"
            ),
            cancel_callback=back_callbacks.get(destination) if destination in draft_fields - {"scope", "target_mode"} else None,
        )
        return
    if action == "list":
        if len(params) > 2 and params[1] == "page":
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            await _render_list(query, context, db, state, page=page)
            return
        if len(params) > 2 and params[1] == "select":
            effect_id = _resolve_keyboard_token(context, _LIST_NAMESPACE, params[2])
            effect = db.get_scheduled_effect(effect_id or "")
            if effect is None:
                await _expired(query, context, db, state)
                return
            state["selected_effect_id"] = effect["id"]
            await _render_detail(query, context, state, effect)
            return
        state.pop("draft", None)
        state.pop("editing", None)
        await _render_list(
            query, context, db, state, page=int(state.get("list_page", 0))
        )
        return

    if action == "new":
        state.update(
            {
                "flow": "campaign_effects",
                "editing": False,
                "draft": {
                    "enabled": True,
                    "start_move": 1,
                    "end_move": None,
                    "every_moves": 1,
                    "conditions": [],
                    "resource_changes": {},
                    "global_changes": {},
                    "target_countries": [],
                },
            }
        )
        await _prompt_name(context, state, query=query)
        return

    if action == "detail":
        effect_id = state.get("selected_effect_id")
        effect = db.get_scheduled_effect(effect_id or "")
        if effect is None:
            await _expired(query, context, db, state)
            return
        detail_action = params[1] if len(params) > 1 else "view"
        if detail_action == "toggle":
            try:
                effect = db.set_scheduled_effect_enabled(
                    effect["id"], not bool(effect.get("enabled", True))
                )
            except ValueError as exc:
                await query.answer(str(exc), show_alert=True)
                return
            assert effect is not None
            await _render_detail(query, context, state, effect)
            return
        if detail_action == "edit":
            state.update(
                {"flow": "campaign_effects", "editing": True, "draft": dict(effect)}
            )
            await _prompt_name(context, state, query=query)
            return
        if detail_action == "delete":
            markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=_tr(translate, "confirm_delete_button", "🗑️ Confirm delete"),
                            callback_data="admin:campaign_effects:detail:delete_confirm",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=translate("general", "back", default="⬅️ Back"),
                            callback_data="admin:campaign_effects:detail",
                        )
                    ],
                ]
            )
            await _edit_state_message(
                context,
                state,
                _tr(
                    translate,
                    "confirm_delete",
                    "Delete <b>{name}</b>? This cannot be undone.",
                    name=escape(campaign_text(str(effect.get("name", "")), translate)),
                ),
                markup,
                query=query,
            )
            return
        if detail_action == "delete_confirm":
            db.delete_scheduled_effect(effect["id"])
            state.pop("selected_effect_id", None)
            await _render_list(
                query,
                context,
                db,
                state,
                highlight=_tr(translate, "deleted", "<i>Effect deleted.</i>"),
            )
            return
        await _render_detail(query, context, state, effect)
        return

    draft = _active_draft(state)
    if draft is None:
        await _expired(query, context, db, state)
        return

    if action == "name":
        await _prompt_name(context, state, query=query)
        return
    if action == "scope":
        if len(params) > 1 and params[1] in {"country", "global"}:
            draft["scope"] = params[1]
            if params[1] == "global":
                draft.update(
                    {
                        "target_mode": None,
                        "target_countries": [],
                        "resource_changes": {},
                        "effects": [],
                    }
                )
                await _prompt_start(context, state, query=query)
                return
            draft["global_changes"] = {}
            await _render_target_mode(context, state, query=query)
            return
        await _render_scope(context, state, query=query)
        return
    if action == "target_mode":
        if len(params) > 1 and params[1] in {"one", "selected", "all"}:
            mode = params[1]
            draft["target_mode"] = mode
            if mode == "all":
                draft["target_countries"] = []
                await _prompt_start(context, state, query=query)
                return
            if mode == "one" and len(draft.get("target_countries", [])) != 1:
                draft["target_countries"] = []
            await _render_targets(query, context, db, state)
            return
        await _render_target_mode(context, state, query=query)
        return
    if action == "targets":
        target_action = params[1] if len(params) > 1 else "view"
        if target_action == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            await _render_targets(query, context, db, state, page=page)
            return
        if target_action in {"select", "toggle"} and len(params) > 2:
            country = _resolve_keyboard_token(context, _TARGET_NAMESPACE, params[2])
            if not country or country not in db.snapshot().get("countries", {}):
                await query.answer(
                    _tr(translate, "country_expired", "Country selection expired."),
                    show_alert=True,
                )
                return
            if target_action == "select":
                draft["target_countries"] = [country]
                await _prompt_start(context, state, query=query)
                return
            selected = list(draft.get("target_countries", []))
            if country in selected:
                selected.remove(country)
            else:
                selected.append(country)
            draft["target_countries"] = selected
            await _render_targets(
                query,
                context,
                db,
                state,
                page=int(state.get("target_page", 0)),
            )
            return
        if target_action == "done":
            if not draft.get("target_countries"):
                await query.answer(
                    _tr(translate, "targets_required", "Select at least one country."),
                    show_alert=True,
                )
                return
            await _prompt_start(context, state, query=query)
            return
        await _render_targets(
            query, context, db, state, page=int(state.get("target_page", 0))
        )
        return
    if action == "schedule_start":
        await _prompt_start(context, state, query=query)
        return
    if action == "schedule_end":
        await _prompt_end(context, state, query=query)
        return
    if action == "schedule_every":
        await _prompt_every(context, state, query=query)
        return
    if action == "conditions":
        await _prompt_conditions(context, state, query=query)
        return
    if action == "changes":
        await _prompt_changes(context, state, query=query)
        return
    if action == "preview":
        if len(params) > 1 and params[1] == "save":
            try:
                saved = (
                    db.upsert_scheduled_effect(
                        draft, expected_revision=draft.get("revision", 1)
                    )
                    if state.get("editing")
                    else db.create_scheduled_effect(draft)
                )
            except ValueError as exc:
                await query.answer(
                    _tr(
                        translate,
                        "invalid_definition",
                        "The effect is invalid: {error}",
                        error=str(exc),
                    ),
                    show_alert=True,
                )
                return
            state["selected_effect_id"] = saved["id"]
            state.pop("draft", None)
            state.pop("editing", None)
            await _render_detail(query, context, state, saved)
            return
        try:
            page = int(params[2]) if len(params) > 2 and params[1] == "page" else 0
            await _render_preview(context, state, query=query, page=page)
        except ValueError as exc:
            await query.answer(
                _tr(
                    translate,
                    "invalid_definition",
                    "The effect is invalid: {error}",
                    error=str(exc),
                ),
                show_alert=True,
            )
        return
    await query.answer()
