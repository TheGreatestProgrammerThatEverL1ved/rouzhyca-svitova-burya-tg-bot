"""Admin runtime settings for globals and tradable resources."""
from __future__ import annotations

from html import escape
from typing import Any, Dict, Iterable, List, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..domain.wt_rules import global_values
from ..i18n import Translator
from ..models import DEFAULT_TRADABLE_RESOURCES
from ..utils import format_resource_label
from ..player_presentation import global_label
from .admin_common import (
    _admin_state,
    _admin_translator,
    _clear_admin_state,
    _clear_awaiting_input,
    _display_input_prompt,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_keyboard_token,
    _store_message_context,
)
from .admin_entities import _resource_emojis
from .admin_economy import _format_global_variable_value
from .common import _set_awaiting_input


def _build_global_variable_keyboard(
    context, values: Dict[str, Any], translate: Optional[Translator] = None
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    if translate is None:
        translate = state.get("translator")
        if translate is None:
            translate = _admin_translator(context)
            state["translator"] = translate
    namespace = "admin:globals:select"
    _reset_keyboard_tokens(state, namespace)
    if values:
        for name in sorted(values.keys()):
            if name == "move_number":
                continue
            value = values[name]
            display = _format_global_variable_value(value, translate)
            token = _register_keyboard_token(state, namespace, name, prefix="g")
            button_label = (
                translate(
                    "admin_globals",
                    "variable_button",
                    default=f"{name} ({display})",
                    name=global_label(name, translate),
                    value=display,
                )
                if translate
                else f"{name} ({display})"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=button_label,
                        callback_data=f"admin:globals:select:{token}",
                    )
                ]
            )
    else:
        empty_label = (
            translate(
                "admin_globals",
                "empty_keyboard",
                default="No variables yet",
            )
            if translate
            else "No variables yet"
        )
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])
    add_label = (
        translate("admin_globals", "add_button", default="➕ Add variable")
        if translate
        else "➕ Add variable"
    )
    rows.append([InlineKeyboardButton(text=add_label, callback_data="admin:globals:add")])
    back_label = (
        translate("admin_globals", "back_button", default="⬅️ Back")
        if translate
        else "⬅️ Back"
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


def _global_variable_overview(
    values: Dict[str, Any],
    translate: Optional[Translator] = None,
    *,
    highlight: Optional[Tuple[str, Any]] = None,
) -> str:
    title = (
        translate("admin_globals", "overview_title", default="<b>Global variables</b>")
        if translate
        else "<b>Global variables</b>"
    )
    lines = [title]
    if highlight is not None:
        name, value = highlight
        display_value = _format_global_variable_value(value, translate)
        value_html = f"<code>{escape(display_value)}</code>"
        highlight_line = (
            translate(
                "admin_globals",
                "highlight",
                default=f"<i>{escape(global_label(name, translate) if translate else name)}</i> set to {value_html}.",
                name=escape(global_label(name, translate) if translate else name),
                value=value_html,
            )
            if translate
            else f"<i>{escape(global_label(name, translate) if translate else name)}</i> set to {value_html}."
        )
        lines.append(highlight_line)
        lines.append("")
    if values:
        for name in sorted(values.keys()):
            value = values[name]
            display_value = _format_global_variable_value(value, translate)
            value_html = f"<code>{escape(display_value)}</code>"
            entry = (
                translate(
                    "admin_globals",
                    "variable_entry",
                    default=f"• <code>{escape(global_label(name, translate) if translate else name)}</code>: {value_html}",
                    name=escape(global_label(name, translate) if translate else name),
                    value=value_html,
                )
                if translate
                else f"• <code>{escape(global_label(name, translate) if translate else name)}</code>: {value_html}"
            )
            lines.append(entry)
    else:
        empty = (
            translate("admin_globals", "empty_state", default="No global variables defined.")
            if translate
            else "No global variables defined."
        )
        lines.append(empty)
    lines.append("")
    prompt = (
        translate(
            "admin_globals",
            "select_prompt",
            default="Select a variable to update or add a new entry.",
        )
        if translate
        else "Select a variable to update or add a new entry."
    )
    lines.append(prompt)
    return "\n".join(lines)


def _collect_tradable_resource_candidates(
    config: BotConfig, snapshot: Dict[str, Any]
) -> List[str]:
    candidates: List[str] = []

    def add_items(items: Iterable[str]) -> None:
        for item in items:
            if not item:
                continue
            if item not in candidates:
                candidates.append(item)

    add_items(DEFAULT_TRADABLE_RESOURCES)
    add_items(config.tradable_resources)
    add_items(config.default_country.keys())
    add_items(config.resource_emojis.keys())
    for template in config.countries:
        add_items(template.resources.keys())
        add_items(template.extra_resources.keys())

    current = snapshot.get("tradable_resources", [])
    if isinstance(current, list):
        add_items(current)

    for country in snapshot.get("countries", {}).values():
        add_items(country.get("resources", {}).keys())
        add_items(country.get("extra_resources", {}).keys())

    return candidates


def _tradable_resources_overview(
    enabled: List[str],
    *,
    highlight: Optional[Tuple[str, bool]] = None,
    resource_emojis: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    heading = (
        translate("admin_tradable_resources", "heading", default="<b>Tradable resources</b>")
        if translate
        else "<b>Tradable resources</b>"
    )
    lines = [heading]
    if highlight is not None:
        name, enabled_state = highlight
        label = format_resource_label(
            name,
            resource_emojis,
            translator=translate,
        )
        key = "highlight_enabled" if enabled_state else "highlight_disabled"
        lines.append(
            translate(
                "admin_tradable_resources",
                key,
                default=(
                    f"<i>{escape(label)}</i> {'enabled' if enabled_state else 'disabled'} for trading."
                ),
                label=escape(label),
            )
            if translate
            else f"<i>{escape(label)}</i> {'enabled' if enabled_state else 'disabled'} for trading."
        )
        lines.append("")

    if enabled:
        lines.append(
            translate(
                "admin_tradable_resources",
                "currently_enabled",
                default="Currently enabled:",
            )
            if translate
            else "Currently enabled:"
        )
        for resource in enabled:
            lines.append(
                f"• {escape(format_resource_label(resource, resource_emojis, translator=translate))}"
            )
    else:
        lines.append(
            translate(
                "admin_tradable_resources",
                "empty_state",
                default="No tradable resources are currently enabled.",
            )
            if translate
            else "No tradable resources are currently enabled."
        )

    lines.append("")
    lines.append(
        translate(
            "admin_tradable_resources",
            "instruction",
            default="Select a resource below to toggle its tradable status.",
        )
        if translate
        else "Select a resource below to toggle its tradable status."
    )
    return "\n".join(lines)


def _build_tradable_resource_keyboard(
    context,
    resources: Iterable[str],
    enabled: Iterable[str],
    *,
    resource_emojis: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    enabled_set = set(enabled)
    state = _admin_state(context)
    namespace = "admin:tradable_resources"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = resource_emojis or _resource_emojis(context)

    has_resources = False
    for resource in resources:
        has_resources = True
        label = format_resource_label(resource, emoji_map, translator=translate)
        prefix = "✅" if resource in enabled_set else "❌"
        token = _register_keyboard_token(state, namespace, resource, prefix="r")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {label}",
                    callback_data=f"admin:tradable_resources:toggle:{token}",
                )
            ]
        )

    if not has_resources:
        empty_label = (
            translate(
                "admin_tradable_resources",
                "no_resources",
                default="No resources available",
            )
            if translate
            else "No resources available"
        )
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])

    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


async def _render_global_variable_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[Tuple[str, Any]] = None,
) -> None:
    snapshot = db.snapshot()
    values = global_values(snapshot)
    translate = state.get("translator")
    if translate is None:
        user_id = state.get("user_id")
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
        if user_id is None and query is not None and getattr(query, "from_user", None):
            state["user_id"] = query.from_user.id
    text = _global_variable_overview(values, translate, highlight=highlight)
    keyboard = _build_global_variable_keyboard(context, values, translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


def _parse_global_value(text: str) -> Any:
    normalized = text.strip()
    lowered = normalized.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in {"none", "null"}:
        return None
    try:
        return int(normalized)
    except ValueError:
        pass
    try:
        return float(normalized.replace(",", "."))
    except ValueError:
        return normalized


async def _admin_tradable_resources(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    state = _admin_state(context)
    _store_message_context(state, query)
    state.update({"flow": "tradable_resources"})
    translate = _admin_translator(context, query.from_user.id if query and query.from_user else None)

    snapshot = db.snapshot()
    available = _collect_tradable_resource_candidates(config, snapshot)
    current = db.list_tradable_resources()
    highlight: Optional[Tuple[str, bool]] = None

    if params and params[0] == "toggle" and len(params) > 1:
        token = params[1]
        resource = _resolve_keyboard_token(context, "admin:tradable_resources", token)
        if not resource:
            await query.answer(
                translate(
                    "admin_tradable_resources",
                    "resource_not_available",
                    default="Resource not available",
                ),
                show_alert=True,
            )
            return
        enabled_set = set(current)
        toggled_on = resource not in enabled_set
        if toggled_on:
            enabled_set.add(resource)
        else:
            enabled_set.discard(resource)
        ordered = [res for res in available if res in enabled_set]
        for res in enabled_set:
            if res not in ordered:
                ordered.append(res)
        current = db.set_tradable_resources(ordered)
        if context.application and "runtime_config" not in context.application.bot_data:
            context.application.bot_data["tradable_resources"] = list(current)
        highlight = (resource, toggled_on)
        snapshot = db.snapshot()
        available = _collect_tradable_resource_candidates(config, snapshot)

    resource_emojis = _resource_emojis(context)
    overview = _tradable_resources_overview(
        list(current),
        highlight=highlight,
        resource_emojis=resource_emojis,
        translate=translate,
    )
    keyboard = _build_tradable_resource_keyboard(
        context,
        available,
        current,
        resource_emojis=resource_emojis,
        translate=translate,
    )
    await query.edit_message_text(
        overview,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _admin_global_variables(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    user_id = query.from_user.id if query else state.get("user_id")
    translate = _admin_translator(context, user_id)
    state["translator"] = translate
    if user_id is not None:
        state["user_id"] = user_id
    if not params or not params[0]:
        state.clear()
        state.update(
            {
                "translator": translate,
                "user_id": user_id,
                "flow": "global_variables",
                "stage": "list",
            }
        )
        await _render_global_variable_menu(context, state, db, query=query)
        return

    if params[0] == "back":
        state.update({"flow": "global_variables", "stage": "list"})
        state.pop("variable", None)
        state.pop("input_header", None)
        state.pop("input_back_callback", None)
        state.pop("input_cancel_callback", None)
        _clear_awaiting_input(context)
        await _render_global_variable_menu(context, state, db, query=query)
        return

    stage = state.get("stage", "list")

    if params[0] == "select" and len(params) > 1:
        token = params[1]
        variable = _resolve_keyboard_token(context, "admin:globals:select", token)
        if variable == "move_number":
            await query.answer(translate("admin_globals", "protected_move_number",
                                         default="Use Admin Next Move to advance the move number."),
                               show_alert=True)
            return
        if not variable:
            await query.answer(
                translate(
                    "admin_globals",
                    "variable_unavailable",
                    default="Variable not available",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        values = global_values(snapshot)
        current_value = values.get(variable)
        if current_value is not None:
            display_value = _format_global_variable_value(current_value, translate)
            value_html = f"<code>{escape(display_value)}</code>"
            header = translate(
                "admin_globals",
                "set_value_existing",
                default=(
                    f"Set the value for <b>{escape(global_label(variable, translate))}</b> "
                    f"(current: {value_html})."
                ),
                name=escape(global_label(variable, translate)),
                value=value_html,
            )
        else:
            header = translate(
                "admin_globals",
                "set_value_new",
                default=f"Set the value for new variable <b>{escape(global_label(variable, translate))}</b>.",
                name=escape(global_label(variable, translate)),
            )
        state.update(
            {
                "flow": "global_variables",
                "stage": "value",
                "variable": variable,
                "input_header": header,
                "input_back_callback": "admin:globals:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        state["localize_back_callback"] = "admin:globals:back"
        _reset_keyboard_tokens(state, "admin:globals:localize")
        localize_token = _register_keyboard_token(
            state, "admin:globals:localize", variable, prefix="l"
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "global_variable_value",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                ),
            },
        )
        action_keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "set_value_button",
                            default="✏️ Set value",
                        ),
                        callback_data="admin:globals:value",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "set_localized_button",
                            default="🌐 Set localized name",
                        ),
                        callback_data=f"admin:extra_resources:localize:global:select:{localize_token}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals", "delete_button", default="🗑️ Delete"
                        ),
                        callback_data="admin:globals:delete",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate("general", "back", default="⬅️ Back"),
                        callback_data="admin:globals:back",
                    )
                ],
            ]
        )
        await query.edit_message_text(
            header, parse_mode=ParseMode.HTML, reply_markup=action_keyboard
        )
        return

    if params[0] == "add":
        header = translate(
            "admin_globals",
            "enter_name",
            default="Enter the name for the global variable.",
        )
        state.update(
            {
                "flow": "global_variables",
                "stage": "name",
                "variable": None,
                "input_header": header,
                "input_back_callback": "admin:globals:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "global_variable_name",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "variable_name_required",
                    default="Please provide a variable name.",
                ),
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if params[0] == "value":
        variable = state.get("variable")
        if variable == "move_number":
            await query.answer(translate("admin_globals", "protected_move_number",
                                         default="Use Admin Next Move to advance the move number."),
                               show_alert=True)
            return
        if not variable:
            await query.answer(
                translate(
                    "admin_globals",
                    "variable_unavailable",
                    default="Variable not available",
                ),
                show_alert=True,
            )
            return
        header = state.get(
            "input_header",
            translate(
                "admin_globals",
                "enter_value",
                default="Enter the value for the global variable.",
            ),
        )
        state.update({"stage": "value", "input_header": header})
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "global_variable_value",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                ),
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "name":
        header = state.get(
            "input_header",
            translate(
                "admin_globals",
                "enter_name",
                default="Enter the name for the global variable.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if params[0] == "delete":
        variable = state.get("variable")
        if variable:
            if variable == "move_number":
                await query.answer(translate("admin_globals", "protected_move_number",
                                             default="Use Admin Next Move to advance the move number."),
                                   show_alert=True)
                return
            try:
                db.delete_global(variable)
            except ValueError:
                await query.answer(translate("admin_globals",
                                             "protected_world_war" if variable == "world_war" else "protected_tension",
                                             default="This variable cannot be deleted."),
                                   show_alert=True)
                return
            highlight = (variable, translate("general", "none", default="None"))
            state.pop("variable", None)
            state.pop("input_header", None)
            state["stage"] = "list"
            await _render_global_variable_menu(
                context, state, db, query=query, highlight=highlight
            )
        else:
            await query.answer(
                translate(
                    "admin_globals",
                    "variable_unavailable",
                    default="Variable not available",
                ),
                show_alert=True,
            )
        return

    if stage == "value":
        header = state.get(
            "input_header",
            translate(
                "admin_globals",
                "enter_value",
                default="Enter the value for the global variable.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _handle_global_variable_name_input(
    context, db: Database, name_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    name = name_text.strip()
    if name == "move_number":
        if user_message is not None:
            await user_message.reply_text(translate("admin_globals", "protected_move_number",
                                                    default="Use Admin Next Move to advance the move number."))
        return
    if not name:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "variable_name_required",
                    default="Please provide a variable name.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "admin_globals",
                    "enter_name",
                    default="Enter the name for the global variable.",
                ),
            ),
        )
        return

    snapshot = db.snapshot()
    current_value = global_values(snapshot).get(name)
    if current_value is not None:
        display_value = _format_global_variable_value(current_value, translate)
        value_html = f"<code>{escape(display_value)}</code>"
        header = translate(
            "admin_globals",
            "set_value_existing",
            default=(
                f"Set the value for <b>{escape(global_label(name, translate) if translate else name)}</b> (current: {value_html})."
            ),
            name=escape(global_label(name, translate) if translate else name),
            value=value_html,
        )
    else:
        header = translate(
            "admin_globals",
            "set_value_new",
            default=f"Set the value for new variable <b>{escape(global_label(name, translate) if translate else name)}</b>.",
            name=escape(global_label(name, translate) if translate else name),
        )
    state.update(
        {
            "flow": "global_variables",
            "stage": "value",
            "variable": name,
            "input_header": header,
            "input_back_callback": "admin:globals:back",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "global_variable_value",
            "input_type": "string",
            "error_message": translate(
                "validation",
                "value_required",
                default="Value cannot be empty.",
            ),
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_global_variable_value(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    variable = state.get("variable")
    if variable == "move_number":
        if user_message is not None:
            await user_message.reply_text(translate("admin_globals", "protected_move_number",
                                                    default="Use Admin Next Move to advance the move number."))
        state.update({"flow": "global_variables", "stage": "list"})
        state.pop("variable", None)
        _clear_awaiting_input(context)
        await _render_global_variable_menu(context, state, db)
        return
    if not variable:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_globals",
                    "selection_expired",
                    default="Global variable selection expired. Please reopen the admin menu.",
                ),
                parse_mode=ParseMode.HTML,
        )
        _clear_admin_state(context)
        return

    snapshot = db.snapshot()
    was_existing = variable in global_values(snapshot)
    if not value_text.strip():
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "admin_globals",
                    "enter_value",
                    default="Enter the value for the global variable.",
                ),
            ),
        )
        return

    parsed_value = _parse_global_value(value_text)
    if variable == "tension" and type(parsed_value) is not int:
        if user_message is not None:
            await user_message.reply_text(translate("admin_globals", "integer_tension",
                                                    default="World Tension must be an integer."))
        return
    from ..application.admin_globals import AdminGlobalService
    if variable == "world_war" and (type(parsed_value) is not int or parsed_value not in (0, 1)):
        if user_message is not None:
            await user_message.reply_text(translate("admin_globals", "binary_world_war",
                                                    default="World War must be 0 or 1."))
        return
    try:
        AdminGlobalService(db, config=context.application.bot_data.get("config")).set_value(
            variable, parsed_value,
            actor_id=getattr(getattr(user_message, "from_user", None), "id", None))
    except (PermissionError, ValueError):
        if user_message is not None:
            await user_message.reply_text(translate("admin_globals", "selection_expired"))
        return
    highlight = (variable, parsed_value)
    display_value = _format_global_variable_value(parsed_value, translate)
    value_html = f"<code>{escape(display_value)}</code>"
    confirmation = translate(
        "admin_globals",
        "value_updated",
        default=(
            f"Global variable <b>{escape(global_label(variable, translate))}</b> set to {value_html}."
        ),
        name=escape(global_label(variable, translate)),
        value=value_html,
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)
    state.update({"flow": "global_variables", "stage": "list"})
    state.pop("input_header", None)
    state.pop("input_back_callback", None)
    state.pop("input_cancel_callback", None)
    state.pop("variable", None)
    _clear_awaiting_input(context)
    await _render_global_variable_menu(context, state, db, highlight=highlight)
    if not was_existing and user_message is not None:
        state["localize_back_callback"] = "admin:globals:back"
        _reset_keyboard_tokens(state, "admin:globals:localize")
        localize_token = _register_keyboard_token(
            state, "admin:globals:localize", variable, prefix="l"
        )
        localize_keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "set_localized_button",
                            default="🌐 Set localized name",
                        ),
                        callback_data=f"admin:extra_resources:localize:global:select:{localize_token}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "back_button",
                            default="⬅️ Back",
                        ),
                        callback_data="admin:globals:back",
                    )
                ],
            ]
        )
        await user_message.reply_text(
            translate(
                "admin_globals",
                "set_localized_prompt",
                default="Set a localized name for <b>{name}</b>?",
                name=escape(global_label(variable, translate)),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=localize_keyboard,
        )
