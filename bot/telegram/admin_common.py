"""Shared state, token, pagination, and input helpers for privileged workflows."""
from __future__ import annotations

from itertools import count
from typing import Any, Dict, Iterable, List, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Message
from telegram.constants import ParseMode

from ..i18n import Translator
from .common import _paginate, get_translator


# Issuance IDs outlive namespace replacement, panel clearing and DB switches.
# Only current mappings are retained; pre-startup messages are rejected by the
# runtime database manager, so no token history or persisted counter is needed.
_KEYBOARD_TOKEN_IDS = count(1)


def _message_text_with_entities(message: Optional[Message]) -> str:
    if message is None or message.text is None:
        return ""
    if message.entities or message.caption_entities:
        return message.text_html or message.text_markdown_v2 or message.text or ""
    return message.text or ""


def _keyboard_token_store(state: Dict) -> Dict[str, Dict[str, Any]]:
    return state.setdefault("keyboard_tokens", {})


def _reset_keyboard_tokens(state: Dict, namespace: str) -> None:
    _keyboard_token_store(state).pop(namespace, None)


def _register_keyboard_token(
    state: Dict, namespace: str, value: Any, *, prefix: str = "t"
) -> str:
    store = _keyboard_token_store(state)
    entry = store.setdefault(namespace, {"values": {}})
    token = f"{prefix}_{next(_KEYBOARD_TOKEN_IDS):x}"
    entry["values"][token] = value
    return token


def _resolve_keyboard_token(context, namespace: str, token: str) -> Any | None:
    if not isinstance(token, str):
        return None
    state = context.user_data.get("admin_state", {}) if context else {}
    store = state.get("keyboard_tokens", {})
    entry = store.get(namespace)
    if not entry:
        return None
    return entry["values"].get(token)


def _build_pagination_row(
    prefix: str,
    current_page: int,
    total_pages: int,
    *,
    translate: Optional[Translator] = None,
) -> List[InlineKeyboardButton]:
    row: List[InlineKeyboardButton] = []
    prev_text = (
        translate(
            "admin_list_navigation",
            "prev",
            default="⬅️ Prev",
        )
        if translate
        else "⬅️ Prev"
    )
    next_text = (
        translate(
            "admin_list_navigation",
            "next",
            default="Next ➡️",
        )
        if translate
        else "Next ➡️"
    )
    indicator_text = (
        translate(
            "admin_list_navigation",
            "page_indicator",
            default="{current}/{total}",
            current=current_page + 1,
            total=total_pages,
        )
        if translate
        else f"{current_page + 1}/{total_pages}"
    )
    if current_page > 0:
        row.append(
            InlineKeyboardButton(
                text=prev_text, callback_data=f"{prefix}:page:{current_page - 1}"
            )
        )
    row.append(InlineKeyboardButton(text=indicator_text, callback_data="admin:noop"))
    if current_page < total_pages - 1:
        row.append(
            InlineKeyboardButton(
                text=next_text, callback_data=f"{prefix}:page:{current_page + 1}"
            )
        )
    return row


def _resolve_admin_translator(
    context, translate: Optional[Translator] = None
) -> Optional[Translator]:
    if translate is not None:
        return translate
    if context is None:
        return None
    state = context.user_data.get("admin_state")
    if isinstance(state, dict):
        candidate = state.get("translator")
        if callable(candidate):
            return candidate
    return None


def _build_list_keyboard(
    context,
    items: Iterable,
    page: int,
    prefix: str,
    back_callback: str,
    label_builder,
    empty_label: str,
    *,
    token_prefix: str = "t",
    namespace: Optional[str] = None,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(list(items), page)
    state = _admin_state(context)
    token_namespace = namespace or prefix
    _reset_keyboard_tokens(state, token_namespace)
    translator = _resolve_admin_translator(context, translate)
    if visible:
        for item in visible:
            text, value = label_builder(item)
            token = _register_keyboard_token(
                state, token_namespace, value, prefix=token_prefix
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=text, callback_data=f"{prefix}:select:{token}"
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix, current_page, total_pages, translate=translator
                )
            )
    else:
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])
    if back_label is None:
        back_label = (
            translator("general", "back", default="⬅️ Back")
            if translator
            else "⬅️ Back"
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=back_label or "⬅️ Back", callback_data=back_callback
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _panel_state(context, key: str) -> Dict:
    return context.user_data.setdefault(key, {})


def _admin_state(context) -> Dict:
    return _panel_state(context, "admin_state")


def _sysadmin_state(context) -> Dict:
    return _panel_state(context, "sysadmin_state")


def _admin_translator(context, user_id: Optional[int] = None) -> Translator:
    state = context.user_data.get("admin_state")
    if not isinstance(state, dict):
        state = _admin_state(context)
    translator = state.get("translator")
    if translator is not None:
        return translator
    translator = get_translator(context, user_id)
    state["translator"] = translator
    return translator


def _sysadmin_translator(context, user_id: Optional[int] = None) -> Translator:
    state = context.user_data.get("sysadmin_state")
    if not isinstance(state, dict):
        state = _sysadmin_state(context)
    translator = state.get("translator")
    if translator is not None:
        return translator
    translator = get_translator(context, user_id)
    state["translator"] = translator
    return translator


def _clear_admin_state(context) -> None:
    context.user_data.pop("admin_state", None)
    _clear_awaiting_input(context)


def _clear_sysadmin_state(context) -> None:
    context.user_data.pop("sysadmin_state", None)
    _clear_awaiting_input(context)


def _announcement_state(context, state_key: str) -> Dict:
    if state_key == "admin_state":
        return _admin_state(context)
    return _sysadmin_state(context)


def _clear_announcement_state(context, state_key: str) -> None:
    if state_key == "admin_state":
        _clear_admin_state(context)
    else:
        _clear_sysadmin_state(context)


def _clear_awaiting_input(context) -> None:
    context.user_data.pop("awaiting_input", None)


def _store_message_context(state: Dict, query) -> None:
    message = getattr(query, "message", None)
    if message:
        state["message_context"] = {"chat_id": message.chat_id, "message_id": message.message_id}


def _build_text_input_markup(
    back_callback: Optional[str],
    cancel_callback: Optional[str],
    translate: Optional[Translator] = None,
) -> Optional[InlineKeyboardMarkup]:
    rows: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []
    if back_callback:
        back_label = (
            translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
        )
        row.append(InlineKeyboardButton(text=back_label, callback_data=back_callback))
    if cancel_callback and cancel_callback != back_callback:
        cancel_label = (
            translate("general", "cancel", default="🚫 Cancel")
            if translate
            else "🚫 Cancel"
        )
        row.append(InlineKeyboardButton(text=cancel_label, callback_data=cancel_callback))
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows) if rows else None


async def _display_input_prompt(
    context,
    state: Dict,
    header: str,
    *,
    query=None,
) -> None:
    back_callback = state.get("input_back_callback")
    cancel_callback = state.get("input_cancel_callback", "admin:panel:back")
    translate: Optional[Translator] = state.get("translator")
    if translate is None:
        user_id = None
        if query is not None and getattr(query, "from_user", None):
            user_id = query.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    instructions = translate(
        "admin_flow",
        "input_instructions",
        default=f"{header}\n\nSend the value as a message.",
        header=header,
    )
    markup = _build_text_input_markup(back_callback, cancel_callback, translate)
    from .condition_editor import attach
    from .effect_editor import attach as attach_effects
    guided_button = attach(context, state) or attach_effects(context, state)
    if guided_button:
        rows = list(markup.inline_keyboard) if markup else []
        rows.insert(0, [guided_button])
        markup = InlineKeyboardMarkup(rows)
    from .admin_help import attach_input_help
    help_button = attach_input_help(context, state)
    if help_button is None and state.get("input_help_callback"):
        help_button = InlineKeyboardButton(translate("general", "help", default="Help"),
                                           callback_data=state["input_help_callback"])
    if help_button:
        rows = list(markup.inline_keyboard) if markup else []
        markup = InlineKeyboardMarkup([*rows, [help_button]])
    if guided_button:
        from .condition_editor import bounded_page
        instructions, markup = bounded_page(context, state, instructions, markup)
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            instructions,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=instructions,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
