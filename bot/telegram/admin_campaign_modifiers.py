"""Admin lifecycle for persisted conditional Campaign Modifiers."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
from typing import Any, Dict, Iterable, List, Mapping, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..domain.campaign_modifiers import (
    CampaignModifier,
    SUPPORTED_MODIFIER_KEYS,
)
from ..i18n import Translator
from ..presentation import modifier_label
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
from .admin_primitives import parse_conditions, render_conditions_html, spirit_names
from .common import _paginate, _set_awaiting_input
from .campaign_preview import assessment_text, preview_page


_LIST_NAMESPACE = "admin:campaign_modifiers:list"
_TARGET_NAMESPACE = "admin:campaign_modifiers:targets"
_KEY_NAMESPACE = "admin:campaign_modifiers:keys"


def _tr(translate: Translator, key: str, default: str, **kwargs: Any) -> str:
    return translate("campaign_modifiers", key, default=default, **kwargs)


def _modifier_text(modifier: Mapping[str, Any], translate: Translator, names=None) -> str:
    enabled = bool(modifier.get("enabled", True))
    status = _tr(
        translate,
        "status_enabled" if enabled else "status_disabled",
        "Enabled" if enabled else "Disabled",
    )
    if modifier.get("target_mode") == "all":
        targets = _tr(translate, "targets_all", "All countries")
    else:
        targets = ", ".join(
            escape(campaign_text(str(name), translate)) for name in modifier.get("target_countries", [])
        ) or _tr(translate, "none", "None")
    conditions = modifier.get("conditions", [])
    condition_text = (
        render_conditions_html(conditions, translate, names)
        if conditions
        else _tr(translate, "none", "None")
    )
    key = str(modifier.get("modifier_key", ""))
    return _tr(
        translate,
        "detail",
        (
            "<b>{name}</b>\n"
            "ID: <code>{id}</code>\n"
            "Status: {status}\n"
            "Targets: {targets}\n"
            "Modifier: {modifier}\n"
            "Multiplier: ×{multiplier}\n\n"
            "<b>Conditions</b>\n{conditions}"
        ),
        name=escape(campaign_text(str(modifier.get("name", "")), translate)),
        id=escape(str(modifier.get("id", ""))),
        status=escape(status),
        targets=targets,
        modifier=escape(modifier_label(key, translate)),
        multiplier=escape(str(modifier.get("multiplier", ""))),
        conditions=condition_text,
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
    modifiers: Iterable[Mapping[str, Any]],
    page: int,
    translate: Translator,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(list(modifiers), page)
    state = _admin_state(context)
    _reset_keyboard_tokens(state, _LIST_NAMESPACE)
    for modifier in visible:
        modifier_id = str(modifier.get("id", ""))
        token = _register_keyboard_token(
            state, _LIST_NAMESPACE, modifier_id, prefix="m"
        )
        marker = "✅" if modifier.get("enabled", True) else "🚫"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{marker} {campaign_text(modifier.get('name') or modifier_id, translate)}",
                    callback_data=f"{_LIST_NAMESPACE}:select:{token}",
                )
            ]
        )
    if not visible:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_tr(translate, "list_empty", "No campaign modifiers"),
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
                text=_tr(translate, "create_button", "➕ Create modifier"),
                callback_data="admin:campaign_modifiers:new",
            ),
            InlineKeyboardButton(
                text=translate("admin_help", "button", default="❓ Help"),
                callback_data="admin:campaign_modifiers:help:list",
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
    text = _tr(
        translate,
        "list_header",
        "<b>Campaign Modifiers</b>\nSelect a modifier to view or manage it.",
    )
    if highlight:
        text = f"{text}\n\n{highlight}"
    state["list_page"] = page
    await _edit_state_message(
        context,
        state,
        text,
        _list_keyboard(context, db.list_campaign_modifiers(), page, translate),
        query=query,
    )


def _detail_keyboard(
    modifier: Mapping[str, Any], translate: Translator
) -> InlineKeyboardMarkup:
    toggle = _tr(
        translate,
        "disable_button" if modifier.get("enabled", True) else "enable_button",
        "🚫 Disable" if modifier.get("enabled", True) else "✅ Enable",
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=toggle,
                    callback_data="admin:campaign_modifiers:detail:toggle",
                ),
                InlineKeyboardButton(
                    text=_tr(translate, "edit_button", "✏️ Edit"),
                    callback_data="admin:campaign_modifiers:detail:edit",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_tr(translate, "delete_button", "🗑️ Delete"),
                    callback_data="admin:campaign_modifiers:detail:delete",
                ),
                InlineKeyboardButton(
                    text=translate("admin_help", "button", default="❓ Help"),
                    callback_data="admin:campaign_modifiers:help:detail",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_modifiers:list",
                )
            ],
        ]
    )


async def _render_detail(
    query, context, state: Dict[str, Any], modifier: Mapping[str, Any]
) -> None:
    await _edit_state_message(
        context,
        state,
        _modifier_text(modifier, state["translator"],
                       spirit_names(context.application.bot_data["db"].snapshot())),
        _detail_keyboard(modifier, state["translator"]),
        query=query,
    )


async def _expired(query, context, db: Database, state: Dict[str, Any]) -> None:
    await query.answer(
        _tr(
            state["translator"],
            "expired",
            "This selection expired. Please start again.",
        ),
        show_alert=True,
    )
    state.pop("selected_modifier_id", None)
    await _render_list(query, context, db, state)


def _active_draft(state: Dict[str, Any]) -> Optional[dict[str, Any]]:
    draft = state.get("draft")
    if state.get("flow") != "campaign_modifiers" or not isinstance(draft, dict):
        return None
    return draft


async def _prompt_name(context, state: Dict[str, Any], *, query=None) -> None:
    current = escape(
        campaign_text(str(state.get("draft", {}).get("name") or _tr(state["translator"], "none", "None")), state["translator"])
    )
    header = _tr(
        state["translator"],
        "prompt_name",
        "Enter the modifier name (current: {current}).",
        current=current,
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_modifiers:help:name",
            "input_header": header,
            "input_back_callback": (
                "admin:campaign_modifiers:detail"
                if state.get("editing")
                else "admin:campaign_modifiers:list"
            ),
            "input_cancel_callback": "admin:campaign_modifiers:list",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "campaign_modifier_name",
            "input_type": "string",
        },
    )
    await _display_input_prompt(context, state, header, query=query)


async def _render_target_mode(context, state: Dict[str, Any], *, query=None) -> None:
    translate = state["translator"]
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_tr(translate, "target_one_button", "1️⃣ One country"),
                    callback_data="admin:campaign_modifiers:target_mode:one",
                ),
                InlineKeyboardButton(
                    text=_tr(
                        translate, "target_selected_button", "☑️ Selected countries"
                    ),
                    callback_data="admin:campaign_modifiers:target_mode:selected",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_tr(translate, "target_all_button", "🌍 All countries"),
                    callback_data="admin:campaign_modifiers:target_mode:all",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("admin_help", "button", default="❓ Help"),
                    callback_data="admin:campaign_modifiers:help:target_mode",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_modifiers:name",
                )
            ],
        ]
    )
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
        marker = "✅ " if name.casefold() in selected else ""
        token = _register_keyboard_token(
            state, _TARGET_NAMESPACE, name, prefix="c"
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{marker}{info.get('flag', '🏳️')} {campaign_text(name, translate)}",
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
                    callback_data="admin:campaign_modifiers:targets:done",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:campaign_modifiers:target_mode",
            )
        ]
    )
    rows.append([InlineKeyboardButton(
        translate("admin_help", "button"), callback_data="admin:campaign_modifiers:help:targets")])
    return InlineKeyboardMarkup(rows)


async def _render_targets(
    query,
    context,
    db: Database,
    state: Dict[str, Any],
    *,
    page: int = 0,
) -> None:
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
        _target_keyboard(context, state, _sorted_countries(db.snapshot()), page),
        query=query,
    )


def _modifier_key_keyboard(context, state: Dict[str, Any]) -> InlineKeyboardMarkup:
    translate = state["translator"]
    rows: list[list[InlineKeyboardButton]] = []
    _reset_keyboard_tokens(state, _KEY_NAMESPACE)
    selected = state["draft"].get("modifier_key")
    for modifier_key in SUPPORTED_MODIFIER_KEYS:
        token = _register_keyboard_token(
            state, _KEY_NAMESPACE, modifier_key, prefix="k"
        )
        marker = "✅ " if modifier_key == selected else ""
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{marker}{modifier_label(modifier_key, translate)}",
                    callback_data=f"{_KEY_NAMESPACE}:select:{token}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:campaign_modifiers:target_mode",
            )
        ]
    )
    rows.append([InlineKeyboardButton(
        translate("admin_help", "button"), callback_data="admin:campaign_modifiers:help:modifier")])
    return InlineKeyboardMarkup(rows)


async def _render_modifier_keys(context, state: Dict[str, Any], *, query=None) -> None:
    await _edit_state_message(
        context,
        state,
        _tr(
            state["translator"],
            "prompt_modifier",
            "Choose the supported modifier capability.",
        ),
        _modifier_key_keyboard(context, state),
        query=query,
    )


async def _prompt_multiplier(context, state: Dict[str, Any], *, query=None) -> None:
    header = _tr(
        state["translator"],
        "prompt_multiplier",
        "Enter a finite multiplier: 2 doubles, 0.5 halves, 1 is unchanged. Construction costs also allow 0 (free). Current: {current}.",
        current=state["draft"].get("multiplier", 1.0),
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_modifiers:help:multiplier",
            "input_header": header,
            "input_back_callback": "admin:campaign_modifiers:modifier",
            "input_cancel_callback": "admin:campaign_modifiers:list",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "campaign_modifier_multiplier",
            "input_type": "float",
        },
    )
    await _display_input_prompt(context, state, header, query=query)


async def _prompt_conditions(context, state: Dict[str, Any], *, query=None) -> None:
    translate = state["translator"]
    current = state["draft"].get("conditions", [])
    current_text = (
        render_conditions_html(current, translate,
                               spirit_names(context.application.bot_data["db"].snapshot()))
        if current
        else _tr(translate, "none", "None")
    )
    header = _tr(
        translate,
        "prompt_conditions",
        (
            "Enter one condition per line; every line must pass. Local, global, "
            "other-country resource, and <code>at war</code> conditions are supported. "
            "Send <code>none</code> for no conditions."
        ),
    )
    header += "\n" + translate(
        "admin_help", "tree_prompt",
        default="For AND/OR/NOT and typed predicates, send tree: followed by one JSON tree. See Help.",
    )
    header += "\n\n" + _tr(
        translate,
        "current_conditions",
        "Current conditions:\n{current}",
        current=current_text,
    )
    state.update(
        {
            "input_help_callback": "admin:campaign_modifiers:help:conditions",
            "input_header": header,
            "input_back_callback": "admin:campaign_modifiers:multiplier",
            "input_cancel_callback": "admin:campaign_modifiers:list",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "campaign_modifier_conditions",
            "input_type": "string",
        },
    )
    await _display_input_prompt(context, state, header, query=query)


def _preview_definition(state: Dict[str, Any]) -> dict[str, Any]:
    draft = dict(state["draft"])
    draft.setdefault("id", "preview")
    return CampaignModifier.from_mapping(draft).to_dict()


async def _render_preview(context, state: Dict[str, Any], *, query=None, page=0) -> None:
    preview = _preview_definition(state)
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_tr(state["translator"], "save_button", "💾 Save"),
                    callback_data="admin:campaign_modifiers:preview:save",
                )
            ],
            [
                InlineKeyboardButton(
                    text=state["translator"]("general", "back", default="⬅️ Back"),
                    callback_data="admin:campaign_modifiers:conditions",
                ),
                InlineKeyboardButton(
                    text=state["translator"]("general", "cancel", default="Cancel"),
                    callback_data="admin:campaign_modifiers:list",
                ),
            ],
        ]
    )
    translate = state["translator"]
    snapshot = context.application.bot_data["db"].snapshot()
    text = (_tr(translate, "preview_header", "<b>Preview before save</b>") + "\n\n"
            + translate("campaign_preview", "configured") + "\n\n"
            + _modifier_text(preview, translate, spirit_names(snapshot)) + "\n\n"
            + assessment_text(snapshot, preview, translate, scheduled=False))
    text, markup, page = preview_page(text, markup, translate, "admin:campaign_modifiers", page)
    state["preview_page"] = page
    await _edit_state_message(context, state, text, markup, query=query)


async def _invalid_input(
    context, state: Dict[str, Any], text: str, user_message=None
) -> None:
    if user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML)
    await _display_input_prompt(context, state, state.get("input_header", text))


async def _apply_campaign_modifier_name(
    context, db: Database, value: str, user_message=None
) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    name = value.strip()
    if draft is None:
        _clear_awaiting_input(context)
        return
    if not name or len(name) > 200:
        await _invalid_input(
            context,
            state,
            _tr(state["translator"], "invalid_name", "Enter a name up to 200 characters."),
            user_message,
        )
        return
    draft["name"] = name
    _clear_awaiting_input(context)
    await _render_target_mode(context, state)


async def _apply_campaign_modifier_multiplier(
    context, db: Database, value: float | str, user_message=None
) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    candidate = dict(draft)
    candidate.setdefault("id", "preview")
    candidate["multiplier"] = value
    try:
        value = CampaignModifier.from_mapping(candidate).multiplier
    except ValueError:
        await _invalid_input(
            context,
            state,
            _tr(
                state["translator"],
                "invalid_multiplier",
                "Enter a finite multiplier: nonnegative for construction costs, positive for other modifiers.",
            ),
            user_message,
        )
        return
    draft["multiplier"] = value
    _clear_awaiting_input(context)
    await _prompt_conditions(context, state)


async def _apply_campaign_modifier_conditions(
    context, db: Database, value: str, user_message=None
) -> None:
    state = _admin_state(context)
    draft = _active_draft(state)
    if draft is None:
        _clear_awaiting_input(context)
        return
    try:
        entries = parse_conditions(value)
    except ValueError as exc:
        await _invalid_input(
            context,
            state,
            _tr(
                state["translator"],
                "invalid_condition",
                "Unsupported condition: <code>{condition}</code>",
                condition=escape(str(exc)),
            ),
            user_message,
        )
        return
    try:
        CampaignModifier.from_mapping(
            dict(draft, conditions=entries, id=draft.get("id", "preview"))
        )
    except ValueError as exc:
        await _invalid_input(
            context,
            state,
            _tr(
                state["translator"],
                "invalid_definition",
                "The modifier is invalid: {error}",
                error=escape(str(exc)),
            ),
            user_message,
        )
        return
    draft["conditions"] = entries
    _clear_awaiting_input(context)
    await _render_preview(context, state)


async def _admin_campaign_modifiers(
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
        state.update({"translator": translate, "flow": "campaign_modifiers"})
        await _render_list(query, context, db, state)
        return

    action = params[0]
    if action == "help":
        destination = params[1] if len(params) > 1 else "list"
        draft_fields = {
            "conditions", "modifier", "multiplier", "name", "preview", "target_mode", "targets"
        }
        if destination in draft_fields and _active_draft(state) is None:
            await _expired(query, context, db, state)
            return
        if destination == "detail":
            modifier = db.get_campaign_modifier(
                state.get("selected_modifier_id") or ""
            )
            if modifier is None:
                await _expired(query, context, db, state)
                return
        back_callbacks = {field: f"admin:campaign_modifiers:{field}" for field in draft_fields}
        back_callbacks["preview"] = f"admin:campaign_modifiers:preview:page:{int(state.get('preview_page', 0))}"
        back_callbacks["detail"] = "admin:campaign_modifiers:detail"
        await render_admin_help(
            query,
            translate,
            "campaign_modifiers",
            back_callback=back_callbacks.get(
                destination, "admin:campaign_modifiers:list"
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
            modifier_id = _resolve_keyboard_token(
                context, _LIST_NAMESPACE, params[2]
            )
            modifier = db.get_campaign_modifier(modifier_id or "")
            if modifier is None:
                await _expired(query, context, db, state)
                return
            state["selected_modifier_id"] = modifier["id"]
            await _render_detail(query, context, state, modifier)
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
                "flow": "campaign_modifiers",
                "editing": False,
                "draft": {
                    "enabled": True,
                    "target_countries": [],
                    "multiplier": 1.0,
                    "conditions": [],
                },
            }
        )
        await _prompt_name(context, state, query=query)
        return

    if action == "detail":
        modifier = db.get_campaign_modifier(state.get("selected_modifier_id") or "")
        if modifier is None:
            await _expired(query, context, db, state)
            return
        detail_action = params[1] if len(params) > 1 else "view"
        if detail_action == "toggle":
            try:
                updated = db.set_campaign_modifier_enabled(
                    modifier["id"], not bool(modifier.get("enabled", True))
                )
            except ValueError as exc:
                await query.answer(str(exc), show_alert=True)
                return
            assert updated is not None
            await _render_detail(query, context, state, updated)
            return
        if detail_action == "edit":
            state.update(
                {
                    "flow": "campaign_modifiers",
                    "editing": True,
                    "draft": dict(modifier),
                }
            )
            await _prompt_name(context, state, query=query)
            return
        if detail_action == "delete":
            markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=_tr(
                                translate,
                                "confirm_delete_button",
                                "🗑️ Confirm delete",
                            ),
                            callback_data=(
                                "admin:campaign_modifiers:detail:delete_confirm"
                            ),
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=translate("general", "back", default="⬅️ Back"),
                            callback_data="admin:campaign_modifiers:detail",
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
                    name=escape(campaign_text(str(modifier.get("name", "")), translate)),
                ),
                markup,
                query=query,
            )
            return
        if detail_action == "delete_confirm":
            db.delete_campaign_modifier(modifier["id"])
            state.pop("selected_modifier_id", None)
            await _render_list(
                query,
                context,
                db,
                state,
                highlight=_tr(
                    translate, "deleted", "<i>Campaign modifier deleted.</i>"
                ),
            )
            return
        await _render_detail(query, context, state, modifier)
        return

    draft = _active_draft(state)
    if draft is None:
        await _expired(query, context, db, state)
        return

    if action == "name":
        await _prompt_name(context, state, query=query)
        return
    if action == "target_mode":
        if len(params) > 1 and params[1] in {"one", "selected", "all"}:
            mode = params[1]
            draft["target_mode"] = mode
            if mode == "all":
                draft["target_countries"] = []
                await _render_modifier_keys(context, state, query=query)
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
            country = _resolve_keyboard_token(
                context, _TARGET_NAMESPACE, params[2]
            )
            if not country or country not in db.snapshot().get("countries", {}):
                await query.answer(
                    _tr(translate, "country_expired", "Country selection expired."),
                    show_alert=True,
                )
                return
            if target_action == "select":
                draft["target_countries"] = [country]
                await _render_modifier_keys(context, state, query=query)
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
                    _tr(
                        translate,
                        "targets_required",
                        "Select at least one country.",
                    ),
                    show_alert=True,
                )
                return
            await _render_modifier_keys(context, state, query=query)
            return
        await _render_targets(
            query,
            context,
            db,
            state,
            page=int(state.get("target_page", 0)),
        )
        return
    if action in {"modifier", "keys"}:
        if len(params) > 2 and params[1] == "select":
            modifier_key = _resolve_keyboard_token(
                context, _KEY_NAMESPACE, params[2]
            )
            if modifier_key not in SUPPORTED_MODIFIER_KEYS:
                await query.answer(
                    _tr(
                        translate,
                        "modifier_expired",
                        "Modifier selection expired.",
                    ),
                    show_alert=True,
                )
                await _render_modifier_keys(context, state, query=query)
                return
            draft["modifier_key"] = modifier_key
            await _prompt_multiplier(context, state, query=query)
            return
        await _render_modifier_keys(context, state, query=query)
        return
    if action == "multiplier":
        await _prompt_multiplier(context, state, query=query)
        return
    if action == "conditions":
        await _prompt_conditions(context, state, query=query)
        return
    if action == "preview":
        if len(params) > 1 and params[1] == "save":
            try:
                saved = (
                    db.upsert_campaign_modifier(
                        draft, expected_revision=draft.get("revision", 1)
                    )
                    if state.get("editing")
                    else db.create_campaign_modifier(draft)
                )
            except ValueError as exc:
                await query.answer(
                    _tr(
                        translate,
                        "invalid_definition",
                        "The modifier is invalid: {error}",
                        error=str(exc),
                    ),
                    show_alert=True,
                )
                return
            state["selected_modifier_id"] = saved["id"]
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
                    "The modifier is invalid: {error}",
                    error=str(exc),
                ),
                show_alert=True,
            )
        return
    await query.answer()
