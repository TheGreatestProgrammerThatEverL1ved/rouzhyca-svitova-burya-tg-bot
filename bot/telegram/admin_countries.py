"""Admin country, player, and country-resource management workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

import ast
from html import escape
import logging
import math
import operator
import re
import secrets
import time
from typing import Any, Dict, Iterable, List, Mapping, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest
from telegram.ext import ContextTypes

from ..application import OwnershipService
from ..application.admin_resources import (
    AdminResourceService, ResourceAdjustmentDetails, StaleResourcePreview,
)
from ..config import BotConfig, CountryConfig
from ..database import Database, country_record_from_template
from ..domain.wt_rules import global_values
from ..domain.expressions import (
    evaluate_condition as domain_evaluate_condition,
    evaluate_numeric as domain_evaluate_numeric,
    integer_result as domain_integer_result,
    tokenize_condition as domain_tokenize_condition,
)
from ..i18n import Translator
from ..keyboards import admin_panel_keyboard
from ..logging_utils import actor_from_user, get_game_logger, log_game_event
from ..models import BASE_RESOURCES
from ..domain.resources import (
    MILITARY_RESOURCES, INFRASTRUCTURE_RESOURCES, ResourceBalanceError, cap_exempt_balance,
    regular_balance, total_military_strength, is_reserved_pool_name,
)
from ..domain.wars import is_reserved_country_name
from ..presentation import describe_country, paginate_html
from ..runtime_database import database_manager
from ..resource_filters import (
    all_resource_names as _all_resource_names,
    resource_list_for_country,
    shared_base_resources as _shared_base_resources,
)
from ..utils import build_country, format_resource_label, trade_from_record
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_list_keyboard,
    _build_pagination_row,
    _clear_admin_state,
    _clear_awaiting_input,
    _display_input_prompt,
    _message_text_with_entities,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_keyboard_token,
    _store_message_context,
)
from .admin_entities import (
    _build_player_keyboard,
    _resource_emojis,
    _show_country_list,
    _show_resource_list,
    _sorted_countries,
    _sorted_players,
)
from .admin_localization import (
    _build_localize_global_keyboard,
    _build_localize_type_keyboard,
    _format_language_label,
    _render_localize_language_picker,
    _resolve_localize_global_token,
    _resolve_localize_resource_token,
)
from .auth import active_role_ids as _role_active_ids, is_admin, locked_role_ids as _role_locked_ids
from .common import (
    _collect_player_names,
    _paginate,
    _render_stored_text,
    _runtime_resource_caps,
    _set_awaiting_input,
    format_war_lines as _format_war_lines,
    get_translator as _get_translator,
)
from .sysadmin_roles import _sync_role_environment
from .trades import update_trade_notifications
from . import ownership_preview


logger = logging.getLogger(__name__)
game_logger = get_game_logger()


def _clear_custom_country_state(state: Dict) -> None:
    state.pop("custom_stage", None)
    state.pop("custom_data", None)
    state.pop("custom_message", None)


def _custom_country_creation_keyboard(translate: Translator) -> InlineKeyboardMarkup:
    back_to_templates = translate(
        "admin_create_country",
        "keyboard_back_to_templates",
        default="⬅️ Back to templates",
    )
    admin_button = translate(
        "admin_create_country",
        "keyboard_admin_panel",
        default="🏠 Admin",
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=back_to_templates, callback_data="admin:create_country:cancel"
                )
            ],
            [InlineKeyboardButton(text=admin_button, callback_data="admin:panel:back")],
        ]
    )


async def _update_custom_country_message(context, state: Dict, text: str, reply_markup=None) -> None:
    message_info = state.get("custom_message")
    if not message_info:
        return
    try:
        await context.bot.edit_message_text(
            chat_id=message_info["chat_id"],
            message_id=message_info["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup,
        )
    except Exception as exc:  # pragma: no cover - network errors shouldn't break flow
        logger.warning("Failed to update custom country prompt: %s", exc)


async def _handle_custom_country_input(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    state: Dict,
    translate: Translator,
    config: BotConfig,
    db: Database,
) -> None:
    message = update.message
    if not message:
        return
    if message.text is None:
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_non_text",
                default="Please send text input for this step.",
            )
        )
        return

    text = _message_text_with_entities(message).strip()
    if not text:
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_empty_input",
                default="Input cannot be empty. Please try again.",
            )
        )
        return

    stage = state.get("custom_stage")
    if stage == "name":
        if is_reserved_country_name(text):
            await message.reply_text(translate(
                "admin_create_country", "message_name_reserved",
                default="Non-player country is reserved for war participation. Choose another country name.",
            ))
            return
        snapshot = db.snapshot()
        if text in snapshot.get("countries", {}):
            await message.reply_text(
                translate(
                    "admin_create_country",
                    "message_name_exists",
                    default="A country with that name already exists. Please choose another name.",
                )
            )
            return

        state.setdefault("custom_data", {})["name"] = text
        state["custom_stage"] = "flag"
        prompt = translate(
            "admin_create_country",
            "prompt_flag",
            default=(
                "✏️ <b>Custom country creation</b>\n\n"
                "Name: <b>{name}</b>\n"
                "Send the flag emoji or text for this country."
            ),
            name=escape(text),
        )
        await _update_custom_country_message(
            context,
            state,
            prompt,
            reply_markup=_custom_country_creation_keyboard(translate),
        )
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_name_set",
                default=(
                    "Name set to <b>{name}</b>. Now send the flag emoji or text."
                ),
                name=escape(text),
            ),
            parse_mode=ParseMode.HTML,
        )
        return

    if stage == "flag":
        name = state.get("custom_data", {}).get("name")
        if not name:
            state["custom_stage"] = "name"
            state["custom_data"] = {}
            prompt = translate(
                "admin_create_country",
                "prompt_name",
                default=(
                    "✏️ <b>Custom country creation</b>\n\n"
                    "Send the name for the new country as a text message."
                ),
            )
            await _update_custom_country_message(
                context,
                state,
                prompt,
                reply_markup=_custom_country_creation_keyboard(translate),
            )
            await message.reply_text(
                translate(
                    "admin_create_country",
                    "message_name_missing",
                    default="Country name missing. Please provide the name first.",
                )
            )
            return

        if is_reserved_country_name(name):
            state["custom_stage"] = "name"
            state["custom_data"] = {}
            await _update_custom_country_message(
                context, state,
                translate("admin_create_country", "prompt_name", default=(
                    "✏️ <b>Custom country creation</b>\n\n"
                    "Send the name for the new country as a text message."
                )),
                reply_markup=_custom_country_creation_keyboard(translate),
            )
            await message.reply_text(translate(
                "admin_create_country", "message_name_reserved",
                default="Non-player country is reserved for war participation. Choose another country name.",
            ))
            return

        flag_value = text
        snapshot = db.snapshot()
        if name in snapshot.get("countries", {}):
            state["custom_stage"] = "name"
            state["custom_data"] = {}
            prompt = translate(
                "admin_create_country",
                "prompt_name_in_use",
                default=(
                    "✏️ <b>Custom country creation</b>\n\n"
                    "The chosen name is already in use. Send a new name for the country."
                ),
            )
            await _update_custom_country_message(
                context,
                state,
                prompt,
                reply_markup=_custom_country_creation_keyboard(translate),
            )
            await message.reply_text(
                translate(
                    "admin_create_country",
                    "message_name_in_use",
                    default=(
                        "A country with that name already exists. Please provide a different name."
                    ),
                )
            )
            return

        country_data = country_record_from_template(
            CountryConfig(name=name, flag=flag_value, resources=config.default_country),
            config.default_modifiers,
        )
        actor = actor_from_user(getattr(message, "from_user", None), role="admin")
        timestamp = time.time()
        db.create_country(name, country_data)
        log_game_event(
            "admin_country_create",
            actor=actor,
            target_country=name,
            resources_before={},
            resources_after=country_data.get("resources", {}),
            metadata={
                "mode": "custom",
                "flag": flag_value,
                "handler": "_admin_create_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        summary = translate(
            "admin_create_country",
            "summary_created",
            default=(
                "✅ <b>Country created</b>\n\n"
                "Name: <b>{name}</b>\n"
                "Flag: {flag}"
            ),
            name=escape(name),
            flag=escape(flag_value),
        )
        await _update_custom_country_message(
            context,
            state,
            summary,
            reply_markup=admin_panel_keyboard(
                _admin_translator(
                    context,
                    update.effective_user.id if update and update.effective_user else None,
                ),
                move_number=int(db.snapshot()["global_variables"]["move_number"]),
            ),
        )
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_country_created",
                default=(
                    "Country <b>{name}</b> ({flag}) created with default resources and modifiers."
                ),
                name=escape(name),
                flag=escape(flag_value),
            ),
            parse_mode=ParseMode.HTML,
        )
        _clear_admin_state(context)
        return

    await message.reply_text(
        translate(
            "admin_create_country",
            "message_unexpected_step",
            default="Unexpected step. Please use the admin menu to start again.",
        )
    )
    _clear_custom_country_state(state)


def _format_resource_names(
    names: Iterable[str],
    emoji_map: Optional[Dict[str, str]] = None,
    *,
    translate: Optional[Translator] = None,
) -> str:
    values = [
        f"{escape(format_resource_label(name, emoji_map, translator=translate))} (<code>{escape(name)}</code>)"
        for name in sorted(set(names))
    ]
    if values:
        return ", ".join(values)
    if translate is not None:
        fallback = translate("general", "none", default="None")
        if fallback:
            return escape(fallback)
    return "None"


def _format_extra_mapping(
    values: Dict[str, int],
    emoji_map: Optional[Dict[str, str]] = None,
    *,
    translate: Optional[Translator] = None,
) -> str:
    entries = [
        f"{escape(format_resource_label(name, emoji_map, translator=translate))}: {amount}"
        for name, amount in sorted(values.items())
    ]
    if entries:
        return ", ".join(entries)
    if translate is not None:
        fallback = translate("general", "none", default="None")
        if fallback:
            return escape(fallback)
    return "None"


def _extra_resource_prompt(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    info = snapshot.get("countries", {}).get(country, {})
    extras = info.get("extra_resources", {})
    disabled = info.get("disabled_resources", [])
    active = resource_list_for_country(snapshot, country)
    extras_text = _format_extra_mapping(extras, emoji_map, translate=translate)
    disabled_text = _format_resource_names(disabled, emoji_map, translate=translate)
    active_text = _format_resource_names(active, emoji_map, translate=translate)
    default_prompt = (
        "<b>{country}</b> – extra resources.\n"
        "Current extras: {extras}.\n"
        "Disabled resources: {disabled}.\n"
        "Active resources: {active}.\n\n"
        "Send updates as <code>resource amount</code> pairs separated by commas or new lines. "
        "You can also use <code>resource:amount</code>. Use zero or negative values to remove an entry."
    )
    if translate is not None:
        return translate(
            "admin_extra_resources",
            "input_header",
            default=default_prompt,
            country=escape(campaign_text(country, translate)),
            extras=extras_text,
            disabled=disabled_text,
            active=active_text,
        )
    return default_prompt.format(
        country=escape(campaign_text(country, translate)),
        extras=extras_text,
        disabled=disabled_text,
        active=active_text,
    )


def _extra_resources_menu_text(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    info = snapshot.get("countries", {}).get(country, {})
    extras_text = _format_extra_mapping(
        info.get("extra_resources", {}), emoji_map, translate=translate
    )
    default_prompt = (
        "<b>{country}</b> – extra resources.\n"
        "Current extras: {extras}.\n\n"
        "Choose an action:"
    )
    if translate is not None:
        return translate(
            "admin_extra_resources",
            "menu_header",
            default=default_prompt,
            country=escape(campaign_text(country, translate)),
            extras=extras_text,
        )
    return default_prompt.format(country=escape(campaign_text(country, translate)), extras=extras_text)


def _extra_resources_menu_keyboard(
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    edit_label = (
        translate(
            "admin_extra_resources",
            "menu_edit_button",
            default="✏️ Update extras",
        )
        if translate
        else "✏️ Update extras"
    )
    localize_label = (
        translate(
            "admin_extra_resources",
            "menu_localize_button",
            default="🌐 Set localized name",
        )
        if translate
        else "🌐 Set localized name"
    )
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=edit_label, callback_data="admin:extra_resources:edit")],
            [
                InlineKeyboardButton(
                    text=localize_label,
                    callback_data="admin:extra_resources:localize",
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label, callback_data="admin:extra_resources:country:back"
                )
            ],
        ]
    )


def _disabled_resource_prompt(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    info = snapshot.get("countries", {}).get(country, {})
    disabled = info.get("disabled_resources", [])
    active = resource_list_for_country(snapshot, country)
    disabled_text = _format_resource_names(disabled, emoji_map, translate=translate)
    active_text = _format_resource_names(active, emoji_map, translate=translate)
    default_prompt = (
        "<b>{country}</b> – disabled resources.\n"
        "Currently disabled: {disabled}.\n"
        "Active resources: {active}.\n\n"
        "Send resource names separated by commas or new lines to toggle their disabled state. "
        "Prefix with '-' to re-enable a resource or '+' to disable explicitly. Send 'clear' to remove all disabled entries."
    )
    if translate is not None:
        return translate(
            "admin_disabled_resources",
            "input_header",
            default=default_prompt,
            country=escape(campaign_text(country, translate)),
            disabled=disabled_text,
            active=active_text,
        )
    return default_prompt.format(
        country=escape(campaign_text(country, translate)),
        disabled=disabled_text,
        active=active_text,
    )


def _disabled_resource_candidates(snapshot: Dict[str, Dict], country: str) -> List[str]:
    info = snapshot.get("countries", {}).get(country, {})
    resources = set(info.get("resources", {}).keys())
    resources.update(info.get("extra_resources", {}).keys())
    resources.update(info.get("disabled_resources", []))
    return sorted(resources)


def _build_disabled_resource_keyboard(
    context,
    country: str,
    resources: List[str],
    disabled: set[str],
    *,
    translate: Optional[Translator] = None,
    page: int = 0,
    back_callback: str,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = f"admin:disabled_resources:{country}"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = _resource_emojis(context)
    visible, total_pages, current_page = _paginate(resources, page)
    for resource in visible:
        token = _register_keyboard_token(state, namespace, resource, prefix="d")
        label = format_resource_label(resource, emoji_map, translator=translate)
        prefix = "🚫" if resource in disabled else "✅"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {label}",
                    callback_data=f"admin:disabled_resources:resource:toggle:{token}",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                "admin:disabled_resources:resource:page", current_page, total_pages, translate=translate
            )
        )
    back_label = translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    rows.append(
        [InlineKeyboardButton(text=back_label, callback_data=back_callback)]
    )
    return InlineKeyboardMarkup(rows)


async def _render_disabled_resource_selector(
    context,
    config: BotConfig,
    translate: Translator,
    state: Dict[str, Any],
    db: Database,
    *,
    query=None,
    page: int = 0,
) -> None:
    country = state.get("country")
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        await _admin_disabled_resources(query, ["country"], context, config, db)
        return
    candidates = _disabled_resource_candidates(snapshot, country)
    before_disabled = list(info.get("disabled_resources", []))
    disabled_set = set(before_disabled)
    active = [r for r in candidates if r not in disabled_set]
    emoji_map = _resource_emojis(context)
    disabled_text = _format_resource_names(disabled_set, emoji_map, translate=translate)
    active_text = _format_resource_names(active, emoji_map, translate=translate)
    overview = translate(
        "admin_disabled_resources",
        "inline_overview",
        default=(
            "<b>{country}</b> – disabled resources.\n"
            "Currently disabled: {disabled}.\n"
            "Active resources: {active}.\n\n"
            "Tap a resource to toggle its disabled state."
        ),
        country=escape(campaign_text(str(country), translate)),
        disabled=disabled_text,
        active=active_text,
    )
    state.update({"stage": "resource", "page": page})
    keyboard = _build_disabled_resource_keyboard(
        context,
        country,
        candidates,
        disabled_set,
        translate=translate,
        page=page,
        back_callback="admin:disabled_resources:country:back",
    )
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            overview,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=overview,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _admin_create_country(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _get_translator(context, query.from_user.id)
    state["translator"] = translate

    if params and params[0] == "template" and len(params) > 1:
        token = params[1]
        country_name = _resolve_keyboard_token(
            context, "admin:create_country:template", token
        )
        if not country_name:
            await query.answer(
                translate("admin_panel", "template_not_found", default="Template not found"),
                show_alert=True,
            )
            return
        template = next((c for c in config.countries if c.name == country_name), None)
        if not template:
            await query.answer(
                translate("admin_panel", "template_not_found", default="Template not found"),
                show_alert=True,
            )
            return
        if is_reserved_country_name(template.name):
            await query.answer(translate(
                "admin_create_country", "message_name_reserved",
                default="Non-player country is reserved for war participation. Choose another country name.",
            ), show_alert=True)
            return
        snapshot = db.snapshot()
        if country_name in snapshot.get("countries", {}):
            await query.answer(
                translate("admin_panel", "country_exists", default="Country already exists"),
                show_alert=True,
            )
            return
        country_data = country_record_from_template(template, config.default_modifiers)
        actor = actor_from_user(query.from_user, role="admin")
        timestamp = time.time()
        db.create_country(template.name, country_data)
        log_game_event(
            "admin_country_create",
            actor=actor,
            target_country=template.name,
            resources_before={},
            resources_after=country_data.get("resources", {}),
            metadata={
                "mode": "template",
                "template": template.name,
                "handler": "_admin_create_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_panel",
                "country_created",
                default="Country <b>{country}</b> created.",
                country=escape(template.name),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        return

    if params and params[0] == "blank":
        snapshot = db.snapshot()
        base_name = "New Country"
        candidate = base_name
        counter = 1
        while candidate in snapshot.get("countries", {}):
            counter += 1
            candidate = f"{base_name} {counter}"
        country_data = country_record_from_template(
            CountryConfig(name=candidate, flag="🏳️", resources=config.default_country),
            config.default_modifiers,
        )
        actor = actor_from_user(query.from_user, role="admin")
        timestamp = time.time()
        db.create_country(candidate, country_data)
        log_game_event(
            "admin_country_create",
            actor=actor,
            target_country=candidate,
            resources_before={},
            resources_after=country_data.get("resources", {}),
            metadata={
                "mode": "blank",
                "handler": "_admin_create_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_panel",
                "country_created_default",
                default="Country <b>{country}</b> created with default configuration.",
                country=escape(candidate),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        return

    if params and params[0] == "custom":
        _clear_custom_country_state(state)
        state.update({"flow": "create_country", "custom_stage": "name", "custom_data": {}})
        message = query.message
        if message:
            state["custom_message"] = {"chat_id": message.chat_id, "message_id": message.message_id}
        prompt = translate(
            "admin_create_country",
            "prompt_name",
            default=(
                "✏️ <b>Custom country creation</b>\n\n"
                "Send the name for the new country as a text message."
            ),
        )
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=_custom_country_creation_keyboard(translate),
        )
        await query.answer(
            translate(
                "admin_create_country",
                "awaiting_name",
                default="Awaiting name input",
            )
        )
        return

    if params and params[0] == "cancel":
        _clear_custom_country_state(state)
        params = []

    page = 0
    if params and params[0] == "page" and len(params) > 1:
        try:
            page = int(params[1])
        except ValueError:
            page = 0
    _clear_custom_country_state(state)
    snapshot = db.snapshot()
    existing = set(snapshot.get("countries", {}).keys())
    templates = [c for c in config.countries if c.name not in existing]
    visible, total_pages, current_page = _paginate(templates, page)
    rows: List[List[InlineKeyboardButton]] = []
    namespace = "admin:create_country:template"
    _reset_keyboard_tokens(state, namespace)
    if visible:
        for template in visible:
            token = _register_keyboard_token(
                state, namespace, template.name, prefix="c"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{template.flag} {template.name}",
                        callback_data=f"admin:create_country:template:{token}",
                    )
                ]
            )
        if total_pages > 1:
            rows.append(_build_pagination_row("admin:create_country", current_page, total_pages))
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_create_country",
                        "template_list_empty",
                        default="All templates created",
                    ),
                    callback_data="admin:noop",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_create_country",
                    "default_country_button",
                    default="🆕 Default country",
                ),
                callback_data="admin:create_country:blank",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_create_country",
                    "custom_country_button",
                    default="✏️ Custom country",
                ),
                callback_data="admin:create_country:custom",
            )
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
    state.update({"flow": "create_country"})
    await query.edit_message_text(
        translate(
            "admin_create_country",
            "prompt_template_selection",
            default="Select a configured template to create a country or use the default setup:",
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _admin_remove_country(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    translate = _admin_translator(context, query.from_user.id)
    if params and params[0] == "select" and len(params) > 1:
        token = params[1]
        country_name = _resolve_keyboard_token(context, "admin:remove_country", token)
        if not country_name:
            await query.answer(
                translate("admin_panel", "country_unavailable", default="Country not available"),
                show_alert=True,
            )
            return
        actor = actor_from_user(query.from_user, role="admin")
        timestamp = time.time()
        snapshot = db.snapshot()
        country_info = snapshot.get("countries", {}).get(country_name, {})
        previous_ownership = {
            str(player_id): list(snapshot.get("players", {}).get(str(player_id), {}).get("countries", []))
            for player_id in country_info.get("players", [])
        } if isinstance(country_info, dict) else {}
        resources_before = (
            dict(country_info.get("resources", {}))
            if isinstance(country_info, dict)
            else {}
        )
        ownership = OwnershipService(
            db, can_manage=lambda actor_id: is_admin(actor_id, config, db)
        )
        result = ownership.delete_country(
            actor_id=query.from_user.id, country=country_name
        )
        if result.status != "deleted":
            await query.answer(
                translate(
                    "admin_panel",
                    "country_unavailable",
                    default="Country not available",
                ),
                show_alert=True,
            )
            return
        log_game_event(
            "admin_country_remove",
            actor=actor,
            target_country=country_name,
            resources_before=resources_before,
            resources_after={},
            metadata={
                "players_removed": country_info.get("players", []) if isinstance(country_info, dict) else [],
                "previous_countries_by_player": previous_ownership,
                "new_countries_by_player": {
                    player_id: [owned for owned in countries if owned != country_name]
                    for player_id, countries in previous_ownership.items()
                },
                "handler": "_admin_remove_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_remove_country",
                "confirmation",
                default="Country <b>{country}</b> removed.",
                country=escape(campaign_text(country_name, translate)),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        return

    page = 0
    if params and params[0] == "page" and len(params) > 1:
        try:
            page = int(params[1])
        except ValueError:
            page = 0
    snapshot = db.snapshot()
    countries = sorted(snapshot.get("countries", {}).values(), key=lambda item: item.get("name", ""))

    def label_builder(info: Dict) -> Tuple[str, str]:
        name = info.get("name") or next(iter(info.get("players", [])), "Unnamed")
        flag = info.get("flag", "🏳️")
        return f"{flag} {campaign_text(name, translate)}", name

    keyboard = _build_list_keyboard(
        context,
        countries,
        page,
        prefix="admin:remove_country",
        back_callback="admin:panel:back",
        label_builder=label_builder,
        empty_label=translate(
            "admin_remove_country",
            "empty_state",
            default="No countries available",
        ),
        token_prefix="c",
    )
    _admin_state(context).update({"flow": "remove_country"})
    await query.edit_message_text(
        translate(
            "admin_remove_country",
            "prompt",
            default=(
                "Select a country to remove (players and trades linked to it will also be removed):"
            ),
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _refresh_player_trade_notifications(context, db: Database, user_id: int) -> None:
    for record in db.snapshot().get("trades", {}).values():
        trade = trade_from_record(record)
        if any(user_id in side for side in trade.signatures.values()):
            await update_trade_notifications(context, trade)


class _AssignmentSaveFailed(OSError):
    """The local ownership commit failed before any assignment was saved."""


async def _perform_player_assignment(
    context, config, db, user_id, country, mode, actor_user, *, allow_unknown=False, expected=None, token=None
):
    snapshot = db.snapshot()
    player = snapshot.get("players", {}).get(str(user_id))
    if country not in snapshot.get("countries", {}):
        return None
    if not allow_unknown and (not player or player.get("registered") is not True):
        return None
    previous = db.get_player_countries(user_id)
    try:
        chat = await context.bot.get_chat(user_id)
        name = chat.full_name
    except Exception:
        name = (player or {}).get("name") or str(user_id)
    state = _admin_state(context)
    if expected is not None and (not ownership_preview.session_current(
            state.get("assignment_binding"), context, db, actor_user.id)
            or state.get("assignment_expected") is not expected
            or state.get("assignment_token") != token or state.get("stage") != "confirm"):
        return None
    if expected is not None:
        state["assignment_token"] = None
    if expected is not None and not ownership_preview.selection_current(state, db):
        return None
    service = OwnershipService(db, can_manage=lambda candidate: is_admin(candidate, config, db))
    try:
        if mode == "add":
            result = service.assign_one(actor_id=actor_user.id, user_id=user_id, country=country, name=name, expected=expected)
        else:
            result = service.replace_all(actor_id=actor_user.id, user_id=user_id, countries=[country], name=name, expected=expected)
    except OSError as exc:
        raise _AssignmentSaveFailed() from exc
    if result.status not in {"assigned", "replaced"}:
        return None
    if set(previous) != set(result.countries):
        await _refresh_player_trade_notifications(context, db, user_id)
    log_game_event(
        "admin_player_assignment", actor=actor_from_user(actor_user, role="admin"),
        target_country=country, resources_before={}, resources_after={},
        metadata={"player_id": user_id, "player_name": name, "mode": mode,
                  "previous_country": previous[0] if len(previous) == 1 else None,
                  "previous_countries": previous, "new_countries": list(result.countries),
                  "new_country": result.countries[0] if len(result.countries) == 1 else None,
                  "handler": "_perform_player_assignment"},
        timestamp=time.time(), logger=game_logger,
    )
    return name, result


async def _admin_add_player(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id)
    state["translator"] = translate
    back_label = translate(
        "admin_assign_player", "back_button", default="⬅️ Back"
    )
    country_prompt = translate(
        "admin_assign_player",
        "select_country_prompt",
        default="Select a country to assign a player to:",
    )

    if not params or not params[0]:
        state.clear()
        state.update({"flow": "add_player", "stage": "country", "country_page": 0,
                      "assignment_binding": ownership_preview.bind_session(context, db, query.from_user.id),
                      "assignment_countries": db.snapshot().get("countries", {})})
        state["translator"] = translate
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:add_player:country",
            back_callback="admin:panel:back",
            prompt=country_prompt,
            back_label=back_label,
            token_prefix=secrets.token_urlsafe(4),
        )
        return

    if not ownership_preview.session_current(state.get("assignment_binding"), context, db, query.from_user.id):
        await query.answer(translate("admin_assign_player", "selection_expired"), show_alert=True)
        return
    stage = params[0]
    if state.get("flow") != "add_player" and stage != "country":
        await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
        return
    if stage == "country":
        if state.get("flow") != "add_player" or (state.get("stage") != "country" and not (state.get("stage") == "player" and len(params) > 1 and params[1] == "back")):
            await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state.update({"flow": "add_player", "stage": "country", "country_page": page})
            state["translator"] = translate
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:add_player:country",
                back_callback="admin:panel:back",
                prompt=country_prompt,
                back_label=back_label,
                token_prefix=secrets.token_urlsafe(4),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:add_player:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_assign_player",
                        "country_unavailable_alert",
                        default="Country not available",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if snapshot.get("countries", {}) != state.get("assignment_countries"):
                await query.answer(translate("admin_assign_player", "selection_expired"), show_alert=True)
                return
            state["assignment_country_record"] = snapshot["countries"].get(country)
            state["assignment_players"] = snapshot.get("players", {})
            state.update(
                {
                    "flow": "add_player",
                    "stage": "player",
                    "country": country,
                    "player_page": 0,
                    "player_generation": secrets.token_urlsafe(5),
                }
            )
            state["translator"] = translate
            snapshot = db.snapshot()
            players = _sorted_players(snapshot)
            assign_prompt = translate(
                "admin_assign_player",
                "assign_player_prompt",
                default="Assign a player to <b>{country}</b>:",
                country=escape(campaign_text(country, translate)),
            )
            keyboard = _build_player_keyboard(
                players,
                page=0,
                prefix=f"admin:add_player:player:{state['player_generation']}",
                back_callback=f"admin:add_player:country:back:{state['player_generation']}",
                include_manual=True,
                manual_label=translate(
                    "admin_assign_player",
                    "manual_entry_button",
                    default="✍️ Enter ID",
                ),
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                assign_prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "back":
            if len(params) < 3 or params[2] != state.get("player_generation"):
                await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
                return
            state.pop("country", None)
            state.pop("player_page", None)
            state.pop("player_generation", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:add_player:country",
                back_callback="admin:panel:back",
                prompt=country_prompt,
                back_label=back_label,
                token_prefix=secrets.token_urlsafe(4),
            )
            return

        await query.answer()
        return

    if stage == "player":
        if len(params) < 2 or params[1] != state.get("player_generation"):
            await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
            return
        params = [stage, *params[2:]]
        if state.get("stage") != "player" and not (state.get("stage") == "manual" and len(params) > 1 and params[1] == "back"):
            await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
            return
        country = state.get("country")
        if db.snapshot().get("countries", {}).get(country) != state.get("assignment_country_record"):
            await query.answer(translate("admin_assign_player", "selection_expired"), show_alert=True)
            return
        if not country:
            await query.answer(
                translate(
                    "admin_assign_player",
                    "select_country_first_alert",
                    default="Select a country first",
                ),
                show_alert=True,
            )
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            snapshot = db.snapshot()
            players = _sorted_players(snapshot)
            state["player_page"] = page
            assign_prompt = translate(
                "admin_assign_player",
                "assign_player_prompt",
                default="Assign a player to <b>{country}</b>:",
                country=escape(campaign_text(country, translate)),
            )
            keyboard = _build_player_keyboard(
                players,
                page=page,
                prefix=f"admin:add_player:player:{state['player_generation']}",
                back_callback=f"admin:add_player:country:back:{state['player_generation']}",
                include_manual=True,
                manual_label=translate(
                    "admin_assign_player",
                    "manual_entry_button",
                    default="✍️ Enter ID",
                ),
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                assign_prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            try:
                user_id = int(params[2])
            except ValueError:
                await query.answer(
                    translate(
                        "admin_assign_player",
                        "invalid_player_alert",
                        default="Invalid player",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            player_info = snapshot.get("players", {}).get(str(user_id))
            if (not player_info or player_info.get("registered") is not True
                    or player_info != state.get("assignment_players", {}).get(str(user_id))):
                await query.answer(
                    translate(
                        "admin_assign_player",
                        "invalid_player_alert",
                        default="Invalid player",
                    ),
                    show_alert=True,
                )
                return
            ownership_preview.select_player(state, db, user_id, manual=False)
            await ownership_preview.render(context, db, query=query)
            return
        if len(params) > 1 and params[1] in {"add", "replace"}:
            await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
            return
        if len(params) > 1 and params[1] == "manual":
            header = translate(
                "admin_assign_player", "manual_entry_header",
                default="Enter the Telegram user ID to assign to <b>{country}</b>.",
                country=escape(campaign_text(country, translate)),
            )
            state.update({"stage": "manual", "selected_player": None,
                          "manual_entry": True,
                          "input_header": header,
                          "input_back_callback": f"admin:add_player:player:{state['player_generation']}:back",
                          "input_cancel_callback": "admin:panel:back"})
            _set_awaiting_input(context, {"flow": "admin", "handler": "add_player_manual", "input_type": "int"})
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            _clear_awaiting_input(context)
            state.pop("country", None)
            state.pop("player_page", None)
            state.pop("player_generation", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            await _show_country_list(
                query, context, db, page=page, prefix="admin:add_player:country",
                back_callback="admin:panel:back", prompt=country_prompt, back_label=back_label,
                token_prefix=secrets.token_urlsafe(4),
            )
            return

    if stage == "action":
        if state.get("stage") not in {"action", "confirm"} or not state.get("country") or not state.get("selected_player") or len(params) < 3 or params[2] != state.get("assignment_token"):
            await query.answer(translate("admin_assign_player", "selection_expired", default="Selection expired. Start again."), show_alert=True)
            return
        choice = params[1]
        if choice == "cancel":
            _clear_admin_state(context)
            await query.edit_message_text(translate("admin_assign_player", "cancelled"),
                reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])))
            return
        if not ownership_preview.selection_current(state, db):
            await query.answer(translate("admin_assign_player", "selection_expired"), show_alert=True)
            return
        if choice == "help" or choice.startswith("page_"):
            if choice == "help":
                state["assignment_help"] = not state.get("assignment_help", False)
            try:
                page = int(choice[5:]) if choice.startswith("page_") else 0
            except ValueError:
                page = 0
            await ownership_preview.render(context, db, query=query, page=page)
            return
        if choice in {"add", "replace"} and state["stage"] == "action":
            state.update(stage="confirm", assignment_mode=choice, assignment_token=secrets.token_urlsafe(6))
            await ownership_preview.render(context, db, query=query)
            return
        if choice == "confirm" and state["stage"] == "confirm":
            user_id = state["selected_player"]
            country = state["country"]
            expected = state["assignment_expected"]
            try:
                result = await _perform_player_assignment(
                    context, config, db, user_id, state["country"], state["assignment_mode"],
                    query.from_user, allow_unknown=state.get("manual_entry") is True,
                    expected=state["assignment_expected"], token=state["assignment_token"],
                )
            except _AssignmentSaveFailed:
                if _admin_state(context) is state and state.get("assignment_expected") is expected:
                    state["assignment_token"] = secrets.token_urlsafe(6)
                    await ownership_preview.render(context, db, query=query)
                await query.answer(translate("admin_assign_player", "save_failed"), show_alert=True)
                return
            if result is None:
                await query.answer(translate("admin_assign_player", "country_unavailable_alert", default="Country not available"), show_alert=True)
                return
            name, ownership_result = result
            if _admin_state(context) is not state or state.get("assignment_expected") is not expected:
                return
            _clear_admin_state(context)
            state = _admin_state(context)
            state["translator"] = translate
            confirmation = translate(
                    "admin_panel",
                    "player_assigned",
                    default="Player <b>{player}</b> assigned to <b>{country}</b>.",
                    player=escape(name),
                    country=escape(campaign_text(country, translate)),
                )
            confirmation += "\n" + translate(
                "admin_assign_player", "current_countries",
                default="Now controls: {countries}",
                countries=escape(", ".join(campaign_text(c, translate) for c in ownership_result.countries)),
            )
            from .condition_editor import bounded_page
            confirmation, markup = bounded_page(context, state, confirmation,
                admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])))
            await query.edit_message_text(confirmation, parse_mode=ParseMode.HTML, reply_markup=markup)
            return
        if choice == "back":
            state["assignment_token"] = secrets.token_urlsafe(6)
            if state["stage"] == "confirm":
                state["stage"] = "action"
                await ownership_preview.render(context, db, query=query)
                return
            state["stage"] = "player"
            await _admin_add_player(
                query,
                ["player", state["player_generation"], "page", str(state.get("player_page", 0))],
                context, config, db,
            )
            return

    if stage == "manual":
        header = state.get("input_header")
        if not header:
            country = state.get("country", "")
            header = translate(
                "admin_assign_player",
                "manual_entry_header",
                default="Enter the Telegram user ID to assign to <b>{country}</b>.",
                country=escape(campaign_text(str(country), translate)),
            )
            state["input_header"] = header
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _show_player_removal(
    context, db: Database, user_id: int, translate: Translator,
    *, query=None, user_message=None,
) -> None:
    state = _admin_state(context)
    player = db.snapshot().get("players", {}).get(str(user_id))
    owned = db.get_player_countries(user_id)
    error = None
    if user_id <= 0 or not player or player.get("registered") is not True:
        error = translate("admin_remove_player", "errors.invalid_player", default="Invalid player")
    elif not owned:
        error = translate("admin_remove_player", "no_countries", default="Player controls no countries.")
    if error:
        if query is not None:
            await query.answer(error, show_alert=True)
        else:
            await user_message.reply_text(error)
        return

    token = secrets.token_urlsafe(6)
    state.update({"stage": "action", "selected_player": user_id,
                  "remove_options": tuple(owned), "remove_token": token})
    _clear_awaiting_input(context)
    rows = [
        [InlineKeyboardButton(
            translate("admin_remove_player", "remove_one_button", default="Remove {country}", country=campaign_text(country, translate)),
            callback_data=f"admin:remove_player:one:{index}:{token}",
        )]
        for index, country in enumerate(owned)
    ]
    rows.append([InlineKeyboardButton(
        translate("admin_remove_player", "remove_all_button", default="Remove all countries"),
        callback_data=f"admin:remove_player:all:{token}",
    )])
    rows.append([InlineKeyboardButton(
        translate("admin_remove_player", "back_button", default="⬅️ Back"),
        callback_data=f"admin:remove_player:back:{token}",
    )])
    text = translate(
        "admin_remove_player", "action_prompt", default="Remove ownership for <b>{player}</b>:",
        player=escape(player.get("name") or str(user_id)),
    )
    text += "\n" + translate(
        "admin_remove_player", "player_details",
        default="Telegram ID: <code>{user_id}</code>\nCurrently controls: {countries}",
        user_id=user_id, countries=escape(", ".join(campaign_text(c, translate) for c in owned)),
    )
    markup = InlineKeyboardMarkup(rows)
    if query is not None:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    elif state.get("message_context"):
        message_context = state["message_context"]
        await context.bot.edit_message_text(
            text, chat_id=message_context["chat_id"], message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML, reply_markup=markup,
        )
    else:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def _apply_player_unassignment(
    context, config: BotConfig, db: Database, user_id: int, user_message,
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context)
    actor_id = getattr(getattr(user_message, "from_user", None), "id", None)
    if (state.get("flow") != "remove_player" or state.get("stage") != "manual"
            or actor_id is None or not is_admin(actor_id, config, db)):
        _clear_awaiting_input(context)
        await user_message.reply_text(translate(
            "admin_assign_player", "selection_expired", default="Selection expired. Start again.",
        ))
        return
    await _show_player_removal(context, db, user_id, translate, user_message=user_message)


async def _admin_remove_player(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    if not params:
        _clear_admin_state(context)
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id)
    state["translator"] = translate
    expired = translate("admin_assign_player", "selection_expired", default="Selection expired. Start again.")
    if not is_admin(query.from_user.id, config, db):
        _clear_admin_state(context)
        await query.answer(translate("errors", "not_admin", default="You are not an administrator."), show_alert=True)
        return
    back_label = translate("admin_remove_player", "back_button", default="⬅️ Back")
    page = state.get("player_page", 0)
    if params and params[0] == "player":
        if (state.get("flow") != "remove_player" or len(params) < 3
                or params[1] != state.get("player_generation")
                or not (state.get("stage") == "player"
                        or (state.get("stage") == "manual" and params[2] == "back"))):
            await query.answer(expired, show_alert=True)
            return
        action = params[2]
        if action == "manual" and len(params) == 3:
            header = translate(
                "admin_remove_player", "manual_entry_header",
                default="Enter the Telegram user ID of the player to unassign.",
            )
            state.update({"stage": "manual", "input_header": header,
                          "input_back_callback": f"admin:remove_player:player:{state['player_generation']}:back",
                          "input_cancel_callback": f"admin:remove_player:cancel:{state['player_generation']}"})
            _set_awaiting_input(context, {"flow": "admin", "handler": "remove_player_manual", "input_type": "int"})
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "select" and len(params) == 4:
            try:
                user_id = int(params[3])
            except ValueError:
                await query.answer(translate("admin_remove_player", "errors.invalid_player", default="Invalid player"), show_alert=True)
                return
            await _show_player_removal(context, db, user_id, translate, query=query)
            return
        if action == "page" and len(params) == 4:
            try:
                page = int(params[3])
            except ValueError:
                await query.answer(expired, show_alert=True)
                return
        elif action != "back" or len(params) != 3:
            await query.answer(expired, show_alert=True)
            return
    elif params and params[0] == "cancel":
        if (state.get("flow") != "remove_player" or state.get("stage") != "manual"
                or len(params) != 2 or params[1] != state.get("player_generation")):
            await query.answer(expired, show_alert=True)
            return
        _clear_admin_state(context)
        await query.edit_message_text(
            translate("admin_panel", "heading", default="Admin panel"),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        return
    elif params and params[0] == "back":
        if (state.get("flow") != "remove_player" or state.get("stage") != "action"
                or len(params) != 2 or params[1] != state.get("remove_token")):
            await query.answer(expired, show_alert=True)
            return
    elif params and params[0] not in {"one", "all"}:
        await query.answer(expired, show_alert=True)
        return

    if params and params[0] in {"one", "all"}:
        user_id = state.get("selected_player")
        token = params[2] if params[0] == "one" and len(params) > 2 else (params[1] if params[0] == "all" and len(params) > 1 else None)
        if (state.get("flow") != "remove_player" or state.get("stage") != "action"
                or user_id is None or token is None or token != state.get("remove_token")
                or len(params) != (3 if params[0] == "one" else 2)):
            await query.answer(expired, show_alert=True)
            return
        if state.get("remove_binding") and not ownership_preview.session_current(
                state["remove_binding"], context, db, query.from_user.id):
            await query.answer(expired, show_alert=True)
            return
        previous = db.get_player_countries(user_id)
        player = db.snapshot().get("players", {}).get(str(user_id))
        if not player or player.get("registered") is not True:
            await query.answer(translate("admin_remove_player", "errors.invalid_player", default="Invalid player"), show_alert=True)
            return
        if tuple(previous) != state.get("remove_options"):
            await query.answer(expired, show_alert=True)
            return
        if params[0] == "one":
            try:
                index = int(params[1])
                country = state.get("remove_options", ())[index] if index >= 0 else None
            except (IndexError, ValueError, TypeError):
                country = None
            if not country or country not in previous:
                await query.answer(expired, show_alert=True)
                return
        else:
            country = None
        ownership = OwnershipService(db, can_manage=lambda actor_id: is_admin(actor_id, config, db))
        try:
            result = (ownership.remove_one(actor_id=query.from_user.id, user_id=user_id, country=country,
                                           expected=state.get("remove_expected"))
                      if country else ownership.remove_all(actor_id=query.from_user.id, user_id=user_id,
                                                           expected=state.get("remove_expected")))
        except OSError:
            if not state.get("remove_binding"):
                raise
            await query.answer(translate("admin_assign_player", "save_failed"), show_alert=True)
            return
        if result.status != "removed":
            await query.answer(expired, show_alert=True)
            return
        state.pop("remove_token", None)
        if set(previous) != set(result.countries):
            await _refresh_player_trade_notifications(context, db, user_id)
        name = db.snapshot().get("players", {}).get(str(user_id), {}).get("name") or str(user_id)
        log_game_event("admin_player_unassignment", actor=actor_from_user(query.from_user, role="admin"),
                       target_country=country, resources_before={}, resources_after={},
                       metadata={"player_id": user_id, "mode": "one" if country else "all",
                                 "previous_countries": previous, "new_countries": list(result.countries),
                                 "handler": "_admin_remove_player"}, timestamp=time.time(), logger=game_logger)
        _clear_admin_state(context)
        confirmation = translate(
            "admin_panel", "player_unassigned",
            default="Player <b>{player}</b> unassigned from <b>{country}</b>.",
            player=escape(str(name)), country=escape(campaign_text(country, translate) if country else ", ".join(campaign_text(c, translate) for c in previous)),
        )
        confirmation += "\n" + translate(
            "admin_assign_player", "current_countries",
            default="Now controls: {countries}",
            countries=escape(", ".join(campaign_text(c, translate) for c in result.countries)) or translate("general", "none", default="None"),
        )
        await query.edit_message_text(
            confirmation,
            parse_mode=ParseMode.HTML, reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        return

    snapshot = db.snapshot()
    players = [player for player in _sorted_players(snapshot) if player.get("countries")]
    _clear_awaiting_input(context)
    for key in ("selected_player", "remove_token", "remove_options", "input_header",
                "input_back_callback", "input_cancel_callback"):
        state.pop(key, None)
    state.update({"flow": "remove_player", "stage": "player", "player_page": page,
                  "player_generation": secrets.token_urlsafe(6)})
    _store_message_context(state, query)
    keyboard = _build_player_keyboard(
        players,
        page=page,
        prefix=f"admin:remove_player:player:{state['player_generation']}",
        back_callback="admin:panel:back",
        include_manual=True,
        back_label=back_label,
        translate=translate,
    )
    await query.edit_message_text(
        translate("admin_remove_player", "prompt", default="Select a player to unassign from their country:"),
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _admin_resource_adjust(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
    mode: str,
    scope: str,
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    _store_message_context(state, query)
    verb_default = "give" if mode == "give" else "take"
    verb = translate(
        "admin_resource_adjust",
        f"verb_{mode}",
        default=verb_default,
    )

    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        _store_message_context(state, query)
        state.update({"flow": "resource_adjust", "mode": mode, "scope": scope})
        if scope == "single":
            state.update({"stage": "country", "country_page": 0})
            prompt = translate(
                "admin_resource_adjust",
                "prompt_country_single",
                default=(
                    "Select a country to {verb} resources (extras can only be adjusted per country):"
                ),
                verb=verb,
            )
            await _show_country_list(
                query,
                context,
                db,
                page=0,
                prefix="admin:resource_adjust:country",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
        else:
            snapshot = db.snapshot()
            resources = _shared_base_resources(snapshot)
            state.update(
                {
                    "stage": "resource",
                    "resource_page": 0,
                    "resources": resources,
                    "skip_disabled": True,
                }
            )
            prompt = translate(
                "admin_resource_adjust",
                "prompt_resource_global",
                default=(
                    "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
                ),
                verb=verb,
            )
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback="admin:panel:back",
                prompt=prompt,
                page=0,
                translate=translate,
                help_callback="admin:resource_adjust:help",
            )
        return

    stage = params[0]
    if stage in {"preview", "confirm", "cancel"}:
        await _handle_resource_preview(query, params, context, config, db)
        return
    state.pop("resource_preview", None)
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            prompt = translate(
                "admin_resource_adjust",
                "prompt_country",
                default="Select a country to {verb} resources:",
                verb=verb,
            )
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:resource_adjust:country",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:resource_adjust:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_resource_adjust",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            resources = resource_list_for_country(snapshot, country)
            state.update(
                {
                    "country": country,
                    "stage": "resource",
                    "resource_page": 0,
                    "resources": resources,
                }
            )
            prompt = translate(
                "admin_resource_adjust",
                "prompt_resource_single",
                default="Select a resource (base or extra) to {verb} for <b>{country}</b>:",
                verb=verb,
                country=escape(campaign_text(country, translate)),
            )
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback="admin:resource_adjust:country:back",
                prompt=prompt,
                page=0,
                translate=translate,
                exempt_resources=["divisions", "ships"],
                help_callback="admin:resource_adjust:help",
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("resources", None)
            state.pop("resource", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            prompt = translate(
                "admin_resource_adjust",
                "prompt_country",
                default="Select a country to {verb} resources:",
                verb=verb,
            )
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:resource_adjust:country",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        return

    if stage == "resource":
        resources = state.get("resources", [])
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["resource_page"] = page
            back_target = (
                "admin:resource_adjust:country:back"
                if scope == "single"
                else "admin:panel:back"
            )
            country_name = state.get("country")
            prompt = (
                translate(
                    "admin_resource_adjust",
                    "prompt_resource_single",
                    default=(
                        "Select a resource (base or extra) to {verb} for <b>{country}</b>:"
                    ),
                    verb=verb,
                    country=escape(campaign_text(country_name or "", translate)),
                )
                if scope == "single"
                else translate(
                    "admin_resource_adjust",
                    "prompt_resource_global",
                    default=(
                        "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
                    ),
                    verb=verb,
                )
            )
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback=back_target,
                prompt=prompt,
                page=page,
                translate=translate,
                exempt_resources=["divisions", "ships"] if scope == "single" else None,
                help_callback="admin:resource_adjust:help",
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            resource = _resolve_keyboard_token(
                context, "admin:resource_adjust:resource", token
            )
            if not resource:
                await query.answer(
                    translate(
                        "admin_resource_adjust",
                        "resource_unavailable",
                        default="Resource not available.",
                    ),
                    show_alert=True,
                )
                return
            pool = "cap_exempt" if isinstance(resource, dict) and resource.get("pool") == "cap_exempt" else "regular"
            resource = resource["resource"] if pool == "cap_exempt" else resource
            if pool == "cap_exempt" and (scope != "single" or resource not in MILITARY_RESOURCES):
                await query.answer(translate("admin_resource_adjust", "resource_unavailable",
                                             default="Resource not available."), show_alert=True)
                return
            state.update({"resource": resource, "pool": pool, "stage": "amount"})
            country_name = state.get("country")
            header = (
                translate(
                    "admin_resource_adjust",
                    "prompt_input_single",
                    default=(
                        "Enter the amount to {verb} for <b>{country}</b> (<code>{resource}</code>)."
                        " Extras are managed per country."
                    ),
                    verb=verb,
                    country=escape(campaign_text(country_name or "", translate)),
                    resource=escape(resource),
                )
                if scope == "single"
                else translate(
                    "admin_resource_adjust",
                    "prompt_input_global",
                    default=(
                        "Enter the amount to {verb} across eligible countries (<code>{resource}</code>)."
                        " Disabled countries will be skipped."
                    ),
                    verb=verb,
                    resource=escape(resource),
                )
            )
            if pool == "cap_exempt":
                current = db.snapshot().get("countries", {}).get(country_name, {})
                header = translate(
                    "admin_resource_adjust", "prompt_cap_exempt_input",
                    default=("Cap-exempt {resource} for <b>{country}</b>: {exempt} exempt, "
                             "{regular} regular, {total} total. Send an amount to {verb}, "
                             "or <code>=N</code> to set the exempt pool exactly."),
                    resource=escape(format_resource_label(resource, _resource_emojis(context),
                                                          translator=translate)),
                    country=escape(campaign_text(country_name or "", translate)),
                    exempt=cap_exempt_balance(current, resource),
                    regular=regular_balance(current, resource),
                    total=total_military_strength(current, resource), verb=verb,
                )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:resource_adjust:resource:back",
                    "input_help_callback": "admin:resource_adjust:help",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            input_type = "int" if scope == "single" and pool != "cap_exempt" else "string"
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "resource_adjust",
                    "input_type": input_type,
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            back_target = (
                "admin:resource_adjust:country:back"
                if scope == "single"
                else "admin:panel:back"
            )
            country_name = state.get("country")
            prompt = (
                translate(
                    "admin_resource_adjust",
                    "prompt_resource_single",
                    default=(
                        "Select a resource (base or extra) to {verb} for <b>{country}</b>:"
                    ),
                    verb=verb,
                    country=escape(campaign_text(country_name or "", translate)),
                )
                if scope == "single"
                else translate(
                    "admin_resource_adjust",
                    "prompt_resource_global",
                    default=(
                        "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
                    ),
                    verb=verb,
                )
            )
            page = state.get("resource_page", 0)
            state.pop("resource", None)
            state.pop("pool", None)
            state["stage"] = "resource"
            _clear_awaiting_input(context)
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback=back_target,
                prompt=prompt,
                page=page,
                translate=translate,
                exempt_resources=["divisions", "ships"] if scope == "single" else None,
                help_callback="admin:resource_adjust:help",
            )
            return
        return

    if stage == "amount":
        header = state.get(
            "input_header",
            translate(
                "admin_resource_adjust",
                "prompt_input_default",
                default="Enter the amount.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_extra_resources(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    state.setdefault("localize_back_callback", "admin:panel:back")
    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        state.update({"flow": "extra_resources", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:extra_resources:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_extra_resources",
                "prompt_country",
                default="Select a country to manage extra resources:",
            ),
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:extra_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_extra_resources",
                    "prompt_country",
                    default="Select a country to manage extra resources:",
                ),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:extra_resources:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_extra_resources",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if country not in snapshot.get("countries", {}):
                await query.answer(
                    translate(
                        "admin_extra_resources",
                        "country_missing",
                        default="Country not found.",
                    ),
                    show_alert=True,
                )
                return
            emoji_map = _resource_emojis(context)
            header = _extra_resources_menu_text(country, snapshot, emoji_map, translate)
            state.update(
                {
                    "country": country,
                    "stage": "menu",
                    "localize_back_callback": "admin:extra_resources:menu",
                }
            )
            await query.edit_message_text(
                header,
                parse_mode=ParseMode.HTML,
                reply_markup=_extra_resources_menu_keyboard(translate),
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:extra_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_extra_resources",
                    "prompt_country",
                    default="Select a country to manage extra resources:",
                ),
            )
            return
        return

    if stage == "menu":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_extra_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        emoji_map = _resource_emojis(context)
        header = _extra_resources_menu_text(country, snapshot, emoji_map, translate)
        await query.edit_message_text(
            header,
            parse_mode=ParseMode.HTML,
            reply_markup=_extra_resources_menu_keyboard(translate),
        )
        return

    if stage == "edit":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_extra_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        emoji_map = _resource_emojis(context)
        header = _extra_resource_prompt(country, snapshot, emoji_map, translate)
        state.update(
            {
                "stage": "input",
                "input_header": header,
                "input_back_callback": "admin:extra_resources:menu",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "extra_resources",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "resource_entry_format",
                    default="Provide entries like 'uranium 5' or 'aluminium:3'.",
                ),
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "localize":
        substage = params[1] if len(params) > 1 else "type"
        back_callback = state.get("localize_back_callback", "admin:panel:back")
        if substage in {"type", ""}:
            header = translate(
                "admin_extra_resources",
                "localize_header",
                default="Select what you want to localize:",
            )
            keyboard = _build_localize_type_keyboard(
                translate, back_callback=back_callback
            )
            await query.edit_message_text(
                header,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if substage == "resource":
            snapshot = db.snapshot()
            resources = sorted(
                set(_all_resource_names(snapshot))
                | set(db.get_resource_caps().keys())
                | set(BASE_RESOURCES)
            )
            if len(params) > 2 and params[2] == "page" and len(params) > 3:
                try:
                    page = int(params[3])
                except ValueError:
                    page = 0
                state["localize_resource_page"] = page
                await _show_resource_list(
                    query,
                    context,
                    resources,
                    prefix="admin:extra_resources:localize:resource",
                    back_callback="admin:extra_resources:localize:type",
                    prompt=translate(
                        "admin_extra_resources",
                        "localize_prompt_resource",
                        default="Select a resource to localize:",
                    ),
                    page=page,
                    translate=translate,
                )
                return
            if len(params) > 2 and params[2] == "select" and len(params) > 3:
                token = params[3]
                resource = _resolve_localize_resource_token(context, token)
                if not resource:
                    await query.answer(
                        translate(
                            "admin_extra_resources",
                            "resource_unavailable",
                            default="Resource not available.",
                        ),
                        show_alert=True,
                    )
                    return
                state["localize_context"] = "resources"
                state["localize_key"] = resource
                await _render_localize_language_picker(
                    query,
                    context,
                    config,
                    state,
                    translate,
                    back_callback="admin:extra_resources:localize:resource:back",
                )
                return
            if len(params) > 2 and params[2] == "back":
                await _show_resource_list(
                    query,
                    context,
                    resources,
                    prefix="admin:extra_resources:localize:resource",
                    back_callback="admin:extra_resources:localize:type",
                    prompt=translate(
                        "admin_extra_resources",
                        "localize_prompt_resource",
                        default="Select a resource to localize:",
                    ),
                    page=state.get("localize_resource_page", 0),
                    translate=translate,
                )
                return
            state["localize_resource_page"] = 0
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:extra_resources:localize:resource",
                back_callback="admin:extra_resources:localize:type",
                prompt=translate(
                    "admin_extra_resources",
                    "localize_prompt_resource",
                    default="Select a resource to localize:",
                ),
                page=0,
                translate=translate,
            )
            return
        if substage == "global":
            snapshot = db.snapshot()
            globals_list = sorted(global_values(snapshot).keys())
            if len(params) > 2 and params[2] == "page" and len(params) > 3:
                try:
                    page = int(params[3])
                except ValueError:
                    page = 0
                state["localize_global_page"] = page
                keyboard = _build_localize_global_keyboard(
                    context,
                    globals_list,
                    prefix="admin:extra_resources:localize:global",
                    back_callback="admin:extra_resources:localize:type",
                    page=page,
                    translate=translate,
                )
                prompt = translate(
                    "admin_extra_resources",
                    "localize_prompt_global",
                    default="Select a global variable to localize:",
                )
                await query.edit_message_text(
                    prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard
                )
                return
            if len(params) > 2 and params[2] == "select" and len(params) > 3:
                token = params[3]
                variable = _resolve_localize_global_token(context, token)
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
                state["localize_context"] = "global_variables"
                state["localize_key"] = variable
                await _render_localize_language_picker(
                    query,
                    context,
                    config,
                    state,
                    translate,
                    back_callback="admin:extra_resources:localize:global:back",
                )
                return
            if len(params) > 2 and params[2] == "back":
                keyboard = _build_localize_global_keyboard(
                    context,
                    globals_list,
                    prefix="admin:extra_resources:localize:global",
                    back_callback="admin:extra_resources:localize:type",
                    page=state.get("localize_global_page", 0),
                    translate=translate,
                )
                prompt = translate(
                    "admin_extra_resources",
                    "localize_prompt_global",
                    default="Select a global variable to localize:",
                )
                await query.edit_message_text(
                    prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard
                )
                return
            state["localize_global_page"] = 0
            keyboard = _build_localize_global_keyboard(
                context,
                globals_list,
                prefix="admin:extra_resources:localize:global",
                back_callback="admin:extra_resources:localize:type",
                page=0,
                translate=translate,
            )
            prompt = translate(
                "admin_extra_resources",
                "localize_prompt_global",
                default="Select a global variable to localize:",
            )
            await query.edit_message_text(
                prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard
            )
            return
        if substage == "language":
            if len(params) > 2 and params[2] == "set" and len(params) > 3:
                language = params[3]
                if language not in (config.languages or {}):
                    await query.answer(
                        translate(
                            "admin_extra_resources",
                            "localize_language_missing",
                            default="No languages are configured.",
                        ),
                        show_alert=True,
                    )
                    return
                state["localize_language"] = language
                key = state.get("localize_key")
                if not key:
                    await query.answer(
                        translate(
                            "admin_extra_resources",
                            "localize_missing_selection",
                            default="Selection expired. Please start again.",
                        ),
                        show_alert=True,
                    )
                    return
                header = translate(
                    "admin_extra_resources",
                    "localize_prompt_value",
                    default="Enter the localized name for <b>{resource_key}</b> in <b>{lang_label}</b>.",
                    resource_key=escape(key),
                    lang_label=escape(_format_language_label(language, config)),
                )
                state["input_header"] = header
                state["input_back_callback"] = "admin:extra_resources:localize:language:back"
                state["input_cancel_callback"] = "admin:panel:back"
                _set_awaiting_input(
                    context,
                    {
                        "flow": "admin",
                        "handler": "locale_override_name",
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
            if len(params) > 2 and params[2] == "back":
                context_key = state.get("localize_context")
                back_target = (
                    "admin:extra_resources:localize:resource:back"
                    if context_key == "resources"
                    else "admin:extra_resources:localize:global:back"
                )
                await _render_localize_language_picker(
                    query,
                    context,
                    config,
                    state,
                    translate,
                    back_callback=back_target,
                )
                return
        return

    if stage == "input":
        header = state.get(
            "input_header",
            translate(
                "admin_extra_resources",
                "input_header_default",
                default="Enter resource updates.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_disabled_resources(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        state.update({"flow": "disabled_resources", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:disabled_resources:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_disabled_resources",
                "prompt_country",
                default="Select a country to manage disabled resources:",
            ),
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:disabled_resources:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_disabled_resources",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if country not in snapshot.get("countries", {}):
                await query.answer(
                    translate(
                        "admin_disabled_resources",
                        "country_missing",
                        default="Country not found.",
                    ),
                    show_alert=True,
                )
                return
            state.update(
                {
                    "country": country,
                    "stage": "resource",
                    "page": 0,
                }
            )
            await _render_disabled_resource_selector(
                context, config, translate, state, db, query=query, page=0
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        if len(params) == 1:
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        return

    if stage == "resource":
        country = state.get("country")
        if not country:
            await _admin_disabled_resources(query, ["country"], context, config, db)
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _render_disabled_resource_selector(
                context, config, translate, state, db, query=query, page=page
            )
            return
        if len(params) > 1 and params[1] == "toggle" and len(params) > 2:
            token = params[2]
            resource = _resolve_keyboard_token(
                context, f"admin:disabled_resources:{country}", token
            )
            if not resource:
                await query.answer(
                    translate(
                        "admin_disabled_resources",
                        "resource_unavailable",
                        default="Resource not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            info = snapshot.get("countries", {}).get(country)
            if not info:
                await _admin_disabled_resources(query, ["country"], context, config, db)
                return
            before_disabled = list(info.get("disabled_resources", []))
            disabled_set = set(before_disabled)
            toggled_on = resource not in disabled_set
            if toggled_on:
                disabled_set.add(resource)
            else:
                disabled_set.discard(resource)

            def mutator(data: Dict[str, Dict]) -> None:
                country_data = data.get("countries", {}).get(country)
                if country_data is None:
                    return
                country_data["disabled_resources"] = sorted(disabled_set)

            db.update(mutator)
            snapshot_after = db.snapshot()
            updated_info = snapshot_after.get("countries", {}).get(country, {})
            disabled_after = set(updated_info.get("disabled_resources", []))
            emoji_map = _resource_emojis(context)
            disabled_text = _format_resource_names(
                disabled_after, emoji_map, translate=translate
            )
            await query.answer(
                translate(
                    "admin_disabled_resources",
                    "update_success",
                    default="Disabled resources for <b>{country}</b> updated: {disabled}.",
                    country=escape(campaign_text(country, translate)),
                    disabled=disabled_text,
                ),
                show_alert=True,
            )
            actor = actor_from_user(query.from_user, role="admin")
            timestamp = time.time()
            log_game_event(
                "admin_disabled_resources_update",
                actor=actor,
                target_country=country,
                resources_before={name: True for name in before_disabled},
                resources_after={name: True for name in disabled_after},
                metadata={
                    "resource": resource,
                    "disabled": toggled_on,
                    "handler": "_admin_disabled_resources",
                },
                timestamp=timestamp,
                logger=game_logger,
            )
            await _render_disabled_resource_selector(
                context,
                config,
                translate,
                state,
                db,
                query=query,
                page=state.get("page", 0),
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        await _render_disabled_resource_selector(
            context,
            config,
            translate,
            state,
            db,
            query=query,
            page=state.get("page", 0),
        )
        return

    await query.answer()


def _countries_table_pages(title: str, sections: List[str]) -> List[str]:
    """Keep country blocks together, splitting only blocks too large for a page."""
    limit = 3500
    heading = title + "\n"
    body_limit = limit - len(heading.encode("utf-16-le")) // 2
    if body_limit < 32:
        # An unusually long localized heading must itself be safely paginated.
        return paginate_html(heading + "".join(sections), limit=limit)

    pages: List[str] = []
    body = ""
    for section in sections:
        if len((body + section).encode("utf-16-le")) // 2 <= body_limit:
            body += section
            continue
        if body:
            pages.append(heading + body)
        chunks = paginate_html(section, limit=body_limit)
        pages.extend(heading + chunk for chunk in chunks[:-1])
        body = chunks[-1]
    if body:
        pages.append(heading + body)
    return pages


async def _admin_countries_table(
    query, config: BotConfig, db: Database, context=None, *, page: int = 0
) -> None:
    snapshot = db.snapshot()
    countries = _sorted_countries(snapshot)
    translator: Optional[Translator]
    if context is not None:
        user_id = getattr(getattr(query, "from_user", None), "id", None) if query else None
        translator = _admin_translator(context, user_id)
    else:
        translator = _get_translator(context)

    def _translate(context_key: str, key: str, default: str, **kwargs: Any) -> str:
        if translator is not None:
            text = translator(context_key, key, default=default, **kwargs)
        else:
            text = default
        if text:
            return text
        if kwargs:
            try:
                return default.format(**kwargs)
            except Exception:
                return default
        return default

    empty_state = _translate(
        "admin_countries_table",
        "empty",
        "No countries are currently registered.",
    )
    back_label = _translate("general", "back", "⬅️ Back")
    if context is not None:
        emoji_map = _resource_emojis(context)
    else:
        emoji_map = dict(config.resource_emojis)
    title = _translate(
        "admin_countries_table", "title", "<b>Countries overview</b>"
    )
    sections = []
    for info in countries:
        name = info.get(
            "name",
            _translate("admin_countries_table", "unknown_country", "Unknown"),
        )
        flag = info.get("flag", "🏳️")
        resources = info.get("resources", {})
        lines = [f"{escape(flag)} <b>{escape(campaign_text(name, translator))}</b>"]
        summary_parts = []
        for res in resources:
            amount = resources.get(res, 0)
            if res in MILITARY_RESOURCES:
                exempt = cap_exempt_balance(info, res)
                if exempt:
                    breakdown = translator(
                        "country", "military_pool_breakdown",
                        default="{regular} regular + {exempt} cap-exempt",
                        regular=amount, exempt=exempt,
                    )
                    amount = f"{amount + exempt} ({breakdown})"
            summary_parts.append(
                f"{escape(format_resource_label(res, emoji_map, translator=translator))}: {escape(str(amount))}"
            )
        lines.append(" • ".join(summary_parts))
        disabled = set(info.get("disabled_resources", []))
        extra = {
            key: value
            for key, value in info.get("extra_resources", {}).items()
            if key not in disabled
        }
        if extra:
            extras = _format_extra_mapping(extra, emoji_map, translate=translator)
            lines.append(
                _translate(
                    "admin_countries_table",
                    "extras_label",
                    "Extra: {extras}",
                    extras=extras,
                )
            )
        if disabled:
            disabled_text = _format_resource_names(
                disabled, emoji_map, translate=translator
            )
            lines.append(
                _translate(
                    "admin_countries_table",
                    "disabled_label",
                    "Disabled: {resources}",
                    resources=disabled_text,
                )
            )
        sections.append("\n".join(lines) + "\n")
    pages = (
        _countries_table_pages(title or "<b>Countries overview</b>", sections)
        if countries else paginate_html(escape(empty_state))
    )
    page = max(0, min(page, len(pages) - 1))
    try:
        await query.edit_message_text(
            pages[page],
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(
                [
                    _build_pagination_row(
                        "admin:countries_table", page, len(pages), translate=translator,
                    ),
                    [InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")],
                ]
            ),
        )
    except BadRequest as exc:
        # Repeated clicks or clamped stale indices may select the current page.
        if "message is not modified" not in str(exc).lower():
            raise


async def _admin_check_country(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    prompt = translate(
        "admin_check_country",
        "prompt_select",
        default="Choose a country to inspect:",
    )
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "check_country", "stage": "list", "page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:check_country:list",
            back_callback="admin:panel:back",
            prompt=prompt,
        )
        return

    stage = params[0]
    if stage == "list":
        if len(params) == 1:
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:check_country:list",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:check_country:list",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:check_country:list",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:check_country:list", token
            )
            if not country_name:
                await query.answer(
                    translate(
                        "admin_check_country",
                        "country_unavailable",
                        default="Country not available",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            record = snapshot.get("countries", {}).get(country_name)
            if not record:
                await query.answer(
                    translate(
                        "admin_check_country",
                        "country_missing",
                        default="Country not found",
                    ),
                    show_alert=True,
                )
                return
            country = build_country(record)
            admin_translate = _admin_translator(context, query.from_user.id)
            description = describe_country(
                country,
                global_values(snapshot),
                resource_emojis=_resource_emojis(context),
                translator=admin_translate,
            )
            war_lines = _format_war_lines(
                snapshot.get("wars", {}).values(),
                country_name,
                admin_translate,
                country_flags={
                    name: info.get("flag", "🏳️")
                    for name, info in snapshot.get("countries", {}).items()
                    if isinstance(info, dict)
                },
                current_move=int(snapshot["global_variables"]["move_number"]),
                include_timestamps=True,
                html_escape=True,
            )
            if war_lines:
                wars_heading = admin_translate(
                    "country_view", "wars_heading", default="⚔️ War status"
                )
                description = f"{description}\n\n{wars_heading}\n" + "\n".join(
                    war_lines
                )
            players_lookup = _collect_player_names(snapshot)
            roster_ids = record.get("players") or []
            players_heading = admin_translate(
                "admin_check_country",
                "players_heading",
                default="<b>Players</b>",
            )
            no_players_text = admin_translate(
                "admin_check_country",
                "no_players",
                default="No players assigned.",
            )
            roster_lines = []
            for raw_player_id in roster_ids:
                if isinstance(raw_player_id, int):
                    player_name = players_lookup.get(raw_player_id)
                elif isinstance(raw_player_id, str):
                    try:
                        player_name = players_lookup.get(int(raw_player_id))
                    except ValueError:
                        player_name = None
                else:
                    player_name = None

                if not player_name:
                    player_name = str(raw_player_id)

                roster_lines.append(
                    admin_translate(
                        "admin_check_country",
                        "player_entry",
                        name=escape(str(player_name)),
                        default="• {name}",
                    )
                )

            roster_text = "\n".join(roster_lines) if roster_lines else no_players_text
            if players_heading:
                description = f"{description}\n\n{players_heading}\n{roster_text}"
            else:
                description = f"{description}\n\n{roster_text}"
            state.update({"stage": "detail", "country": country_name})
            back_text = admin_translate(
                "country_view",
                "back_button",
                default="⬅️ Back",
            )
            admin_button_text = admin_translate(
                "country_view",
                "admin_button",
                default="🏠 Admin",
            )
            reply_markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=back_text,
                            callback_data="admin:check_country:list:back",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=admin_button_text,
                            callback_data="admin:panel:back",
                        )
                    ],
                ]
            )
            await query.edit_message_text(
                description,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup,
            )
            return
        return

    if stage == "detail":
        state.update({"stage": "list"})
        page = state.get("page", 0)
        await _show_country_list(
            query,
            context,
            db,
            page=page,
            prefix="admin:check_country:list",
            back_callback="admin:panel:back",
            prompt=prompt,
        )
        return

    await query.answer()


async def _render_national_goal_detail(
    context,
    translate: Translator,
    db: Database,
    country: str,
    *,
    query=None,
    message_context: Optional[Dict[str, int]] = None,
    user_message=None,
) -> None:
    snapshot = db.snapshot()
    record = snapshot.get("countries", {}).get(country)
    if not isinstance(record, dict):
        if query:
            await query.answer(
                translate(
                    "admin_national_goal",
                    "country_unavailable",
                    default="Country no longer available.",
                ),
                show_alert=True,
            )
        return

    flag = record.get("flag", "🏳️")
    goal_heading = translate(
        "country", "national_goal_heading", default="National Goal"
    )
    none_label = translate("general", "none", default="None")
    goal_value = campaign_text(record.get("national_goal") or "", translate)
    goal_text = _render_stored_text(goal_value) if goal_value else none_label
    detail_text = translate(
        "admin_national_goal",
        "detail_text",
        default=(
            "{flag} <b>{country}</b>\n\n<b>{goal_heading}</b>: {goal}"
        ),
        flag=escape(flag),
        country=escape(campaign_text(country, translate)),
        goal_heading=goal_heading,
        goal=goal_text,
    )
    edit_label = translate(
        "admin_national_goal", "edit_button", default="✏️ Edit goal"
    )
    back_label = translate("general", "back", default="⬅️ Back")
    admin_label = translate("country_view", "admin_button", default="🏠 Admin")
    markup = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=edit_label, callback_data="admin:national_goal:edit")],
            [
                InlineKeyboardButton(
                    text=back_label, callback_data="admin:national_goal:country:back"
                )
            ],
            [InlineKeyboardButton(text=admin_label, callback_data="admin:panel:back")],
        ]
    )

    if query is not None:
        await query.edit_message_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context.get("chat_id"),
            message_id=message_context.get("message_id"),
            text=detail_text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if user_message is not None:
        await user_message.reply_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )


async def _render_country_description_detail(
    context,
    translate: Translator,
    db: Database,
    country: str,
    *,
    query=None,
    message_context: Optional[Dict[str, int]] = None,
    user_message=None,
) -> None:
    snapshot = db.snapshot()
    record = snapshot.get("countries", {}).get(country)
    if not isinstance(record, dict):
        if query:
            await query.answer(
                translate(
                    "admin_country_description",
                    "country_unavailable",
                    default="Country no longer available.",
                ),
                show_alert=True,
            )
        return

    flag = record.get("flag", "🏳️")
    description_heading = translate(
        "country", "description_heading", default="Description"
    )
    none_label = translate("general", "none", default="None")
    description_value = campaign_text(record.get("description") or "", translate)
    description_text = (
        _render_stored_text(description_value, allow_markdown=True)
        if description_value
        else none_label
    )
    detail_text = translate(
        "admin_country_description",
        "detail_text",
        default=(
            "{flag} <b>{country}</b>\n\n<b>{description_heading}</b>:\n{description}"
        ),
        flag=escape(flag),
        country=escape(campaign_text(country, translate)),
        description_heading=description_heading,
        description=description_text,
    )
    edit_label = translate(
        "admin_country_description", "edit_button", default="✏️ Edit description"
    )
    back_label = translate("general", "back", default="⬅️ Back")
    admin_label = translate("country_view", "admin_button", default="🏠 Admin")
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=edit_label, callback_data="admin:country_description:edit"
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label,
                    callback_data="admin:country_description:country:back",
                )
            ],
            [InlineKeyboardButton(text=admin_label, callback_data="admin:panel:back")],
        ]
    )

    if query is not None:
        await query.edit_message_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context.get("chat_id"),
            message_id=message_context.get("message_id"),
            text=detail_text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if user_message is not None:
        await user_message.reply_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )


async def _admin_national_goal(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    prompt = translate(
        "admin_national_goal",
        "prompt_country",
        default="Select a country to view or edit its national goal:",
    )
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "national_goal", "stage": "country", "page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:national_goal:country",
            back_callback="admin:panel:back",
            prompt=prompt,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:national_goal:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:national_goal:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:national_goal:country", token
            )
            if not country_name:
                await query.answer(
                    translate(
                        "admin_national_goal",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            state.update({"stage": "detail", "country": country_name})
            _store_message_context(state, query)
            await _render_national_goal_detail(
                context, translate, db, country_name, query=query
            )
            return
        return

    if stage == "edit":
        country_name = state.get("country")
        if not country_name:
            await query.answer(
                translate(
                    "admin_national_goal",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        current_goal = (
            snapshot.get("countries", {})
            .get(country_name, {})
            .get("national_goal", "")
        )
        current_display = (
            escape(campaign_text(current_goal, translate))
            if current_goal
            else translate("general", "none", default="None")
        )
        header = translate(
            "admin_national_goal",
            "input_header",
            default=(
                "Enter a national goal for <b>{country}</b> (current: {current}).\n"
                "Send an empty message to clear the goal."
            ),
            country=escape(campaign_text(country_name, translate)),
            current=current_display,
        )
        state.update(
            {
                "stage": "detail",
                "input_header": header,
                "input_back_callback": "admin:national_goal:country:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "national_goal", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_country_description(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    prompt = translate(
        "admin_country_description",
        "prompt",
        default="Select a country to view or edit its description:",
    )
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "country_description", "stage": "country", "page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:country_description:country",
            back_callback="admin:panel:back",
            prompt=prompt,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:country_description:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:country_description:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:country_description:country", token
            )
            if not country_name:
                await query.answer(
                    translate(
                        "admin_country_description",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            state.update({"stage": "detail", "country": country_name})
            _store_message_context(state, query)
            await _render_country_description_detail(
                context, translate, db, country_name, query=query
            )
            return
        return

    if stage == "edit":
        country_name = state.get("country")
        if not country_name:
            await query.answer(
                translate(
                    "admin_country_description",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        current_description = (
            snapshot.get("countries", {})
            .get(country_name, {})
            .get("description", "")
        )
        current_display = (
            escape(campaign_text(current_description, translate))
            if current_description
            else translate("general", "none", default="None")
        )
        header = translate(
            "admin_country_description",
            "input_header",
            default=(
                "Enter a description for <b>{country}</b> (current: {current}).\n"
                "Send an empty message to clear the description."
            ),
            country=escape(campaign_text(country_name, translate)),
            current=current_display,
        )
        state.update(
            {
                "stage": "detail",
                "input_header": header,
                "input_back_callback": "admin:country_description:country:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "country_description", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_add_admin(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id)
    state["translator"] = translate
    existing_admins = _role_active_ids("admin", config, db)
    locked_admins = _role_locked_ids("admin", config, db)
    prompt = translate(
        "admin_add_admin",
        "prompt",
        default=(
            "Manage admin access (🛡️ = admin). Tap a player to add or remove admin rights."
        ),
    )
    manual_label = translate(
        "admin_add_admin", "manual_entry_button", default="✍️ Enter ID"
    )
    back_label = translate(
        "admin_add_admin", "back_button", default="⬅️ Back"
    )

    if not params or not params[0]:
        state.clear()
        state.update({"flow": "add_admin", "page": 0})
        state["translator"] = translate
        snapshot = db.snapshot()
        players = _sorted_players(snapshot)
        keyboard = _build_player_keyboard(
            players,
            page=0,
            prefix="admin:add_admin:list",
            back_callback="admin:panel:back",
            include_manual=True,
            highlight_ids=existing_admins,
            manual_label=manual_label,
            back_label=back_label,
            translate=translate,
        )
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return

    stage = params[0]
    if stage == "list":
        snapshot = db.snapshot()
        players = _sorted_players(snapshot)
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            keyboard = _build_player_keyboard(
                players,
                page=page,
                prefix="admin:add_admin:list",
                back_callback="admin:panel:back",
                include_manual=True,
                highlight_ids=existing_admins,
                manual_label=manual_label,
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            try:
                user_id = int(params[2])
            except ValueError:
                await query.answer(
                    translate(
                        "admin_add_admin",
                        "invalid_player_alert",
                        default="Invalid player",
                    ),
                    show_alert=True,
                )
                return
            if user_id in locked_admins:
                await query.answer(
                    translate(
                        "admin_add_admin",
                        "locked_admin_alert",
                        default="This admin entry cannot be removed.",
                    ),
                    show_alert=True,
                )
                return
            await _apply_admin_promotion(
                context, config, db, user_id, query=query, toggle=True
            )
            return
        if len(params) > 1 and params[1] == "manual":
            header = translate(
                "admin_add_admin",
                "manual_entry_header",
                default="Enter the Telegram user ID to toggle admin rights.",
            )
            state.update(
                {
                    "stage": "manual",
                    "input_header": header,
                    "input_back_callback": "admin:add_admin:list:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            state["translator"] = translate
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "add_admin_manual",
                    "input_type": "int",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            state["stage"] = "list"
            state["translator"] = translate
            _clear_awaiting_input(context)
            keyboard = _build_player_keyboard(
                players,
                page=state.get("page", 0),
                prefix="admin:add_admin:list",
                back_callback="admin:panel:back",
                include_manual=True,
                highlight_ids=existing_admins,
                manual_label=manual_label,
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        return

    if stage == "manual":
        header = state.get("input_header")
        if not header:
            header = translate(
                "admin_add_admin",
                "manual_entry_header",
                default="Enter the Telegram user ID to grant admin rights.",
            )
            state["input_header"] = header
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _apply_national_goal(context, db: Database, goal_text: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate

    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_national_goal",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    snapshot = db.snapshot()
    if country not in snapshot.get("countries", {}):
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_national_goal",
                    "country_unavailable",
                    default="Country not available.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    normalized = db.set_national_goal(country, goal_text)
    goal_display = (
        _render_stored_text(normalized)
        if normalized
        else translate("general", "none", default="None")
    )
    confirmation = translate(
        "admin_national_goal",
        "updated",
        default="National goal updated for <b>{country}</b>. Current goal: {goal}.",
        country=escape(campaign_text(country, translate)),
        goal=goal_display,
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)

    state.update({"stage": "detail", "country": country})
    _clear_awaiting_input(context)
    await _render_national_goal_detail(
        context,
        translate,
        db,
        country,
        message_context=state.get("message_context"),
    )


async def _apply_country_description(
    context, db: Database, description_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate

    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_country_description",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    snapshot = db.snapshot()
    if country not in snapshot.get("countries", {}):
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_country_description",
                    "country_unavailable",
                    default="Country not available.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    normalized = db.set_country_description(country, description_text)
    description_display = (
        _render_stored_text(normalized, allow_markdown=True)
        if normalized
        else translate("general", "none", default="None")
    )
    confirmation = translate(
        "admin_country_description",
        "updated",
        default=(
            "Description updated for <b>{country}</b>. Current description: {description}."
        ),
        country=escape(campaign_text(country, translate)),
        description=description_display,
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)

    state.update({"stage": "detail", "country": country})
    _clear_awaiting_input(context)
    await _render_country_description_detail(
        context,
        translate,
        db,
        country,
        message_context=state.get("message_context"),
    )


def _coerce_expression_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resource_expression_identifiers(
    snapshot: Dict[str, Dict],
) -> Tuple[set[str], Dict[str, float]]:
    resource_names = set(BASE_RESOURCES)
    resource_names.update(_all_resource_names(snapshot))
    numeric_globals: Dict[str, float] = {}
    for name, value in global_values(snapshot).items():
        if name in resource_names:
            continue
        numeric_value = _coerce_expression_number(value)
        if numeric_value is None:
            continue
        numeric_globals[name] = numeric_value
    allowed = set(resource_names)
    allowed.update(numeric_globals.keys())
    return allowed, numeric_globals


def _resource_expression_variables(
    country_data: Dict[str, Any],
    allowed_identifiers: Iterable[str],
    global_values: Mapping[str, float],
) -> Dict[str, float]:
    variables = {name: 0.0 for name in allowed_identifiers}
    resources = country_data.get("resources", {})
    extra_resources = country_data.get("extra_resources", {})
    resources_map = resources if isinstance(resources, dict) else {}
    extra_resources_map = extra_resources if isinstance(extra_resources, dict) else {}
    for name, value in resources_map.items():
        numeric_value = _coerce_expression_number(value)
        variables[name] = numeric_value if numeric_value is not None else 0.0
    for name, value in extra_resources_map.items():
        numeric_value = _coerce_expression_number(value)
        variables[name] = numeric_value if numeric_value is not None else 0.0
    for name, value in global_values.items():
        if name in resources_map or name in extra_resources_map:
            continue
        variables[name] = value
    for name in MILITARY_RESOURCES:
        variables[name] = float(total_military_strength(country_data, name))
    return variables


def _normalize_expression_result(value: float) -> int:
    return domain_integer_result(value)
    if not math.isfinite(value):
        raise ValueError("Expression result is not finite.")
    rounded = round(value)
    if not math.isclose(value, rounded, abs_tol=1e-9):
        raise ValueError("Expression must evaluate to an integer.")
    return int(rounded)


def _evaluate_resource_expression(
    expression: str,
    variables: Mapping[str, float],
    allowed_identifiers: set[str],
) -> float:
    return domain_evaluate_numeric(expression, variables, allowed_identifiers)
    try:
        parsed = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax.") from exc

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ValueError("Only numeric literals are allowed.")
        if isinstance(node, ast.Name):
            if node.id not in allowed_identifiers:
                raise ValueError(f"Unknown identifier: {node.id}")
            return float(variables.get(node.id, 0.0))
        if isinstance(node, ast.BinOp):
            left = _eval_node(node.left)
            right = _eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ValueError("Division by zero.")
                return left / right
            raise ValueError("Unsupported operator.")
        if isinstance(node, ast.UnaryOp):
            operand = _eval_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise ValueError("Unsupported unary operator.")
        raise ValueError("Unsupported expression element.")

    return _eval_node(parsed)


class _ConditionParseError(ValueError):
    pass


def _split_adjustment_input(value: str) -> Tuple[str, Optional[str]]:
    expression_text, separator, condition_text = value.partition(";")
    expression = expression_text.strip()
    if not expression:
        raise ValueError("Missing expression.")
    if not separator:
        return expression, None
    condition = condition_text.strip()
    if condition.lower().startswith("if "):
        condition = condition[3:].strip()
    if not condition:
        raise _ConditionParseError("Missing condition.")
    return expression, condition


def _tokenize_condition_expression(expression: str) -> List[Tuple[str, str]]:
    try:
        return domain_tokenize_condition(expression)
    except ValueError as exc:
        raise _ConditionParseError(str(exc)) from exc
    pattern = re.compile(
        r"\s*(?:(?P<number>\d+(?:\.\d+)?)|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|"
        r"(?P<op><=|>=|==|!=|<|>)|(?P<lparen>\()|(?P<rparen>\)))"
    )
    tokens: List[Tuple[str, str]] = []
    index = 0
    while index < len(expression):
        match = pattern.match(expression, index)
        if not match:
            raise _ConditionParseError("Invalid token.")
        index = match.end()
        if match.group("number"):
            tokens.append(("NUMBER", match.group("number")))
            continue
        if match.group("ident"):
            ident = match.group("ident")
            lowered = ident.lower()
            if lowered == "and":
                tokens.append(("AND", lowered))
            elif lowered == "or":
                tokens.append(("OR", lowered))
            else:
                tokens.append(("IDENT", ident))
            continue
        if match.group("op"):
            tokens.append(("OP", match.group("op")))
            continue
        if match.group("lparen"):
            tokens.append(("LPAREN", "("))
            continue
        if match.group("rparen"):
            tokens.append(("RPAREN", ")"))
            continue
    return tokens


def _parse_condition_expression(
    expression: str, allowed_identifiers: set[str]
) -> Tuple[str, Any]:
    tokens = _tokenize_condition_expression(expression)
    if not tokens:
        raise _ConditionParseError("Empty condition.")
    index = 0

    def peek() -> Optional[Tuple[str, str]]:
        if index < len(tokens):
            return tokens[index]
        return None

    def consume(expected: Optional[str] = None) -> Tuple[str, str]:
        nonlocal index
        if index >= len(tokens):
            raise _ConditionParseError("Unexpected end of condition.")
        token = tokens[index]
        if expected and token[0] != expected:
            raise _ConditionParseError("Unexpected token.")
        index += 1
        return token

    def parse_expression() -> Tuple[str, Any]:
        node = parse_or()
        if index != len(tokens):
            raise _ConditionParseError("Unexpected token at end of condition.")
        return node

    def parse_or() -> Tuple[str, Any]:
        node = parse_and()
        while True:
            current = peek()
            if current and current[0] == "OR":
                consume("OR")
                node = ("or", node, parse_and())
            else:
                break
        return node

    def parse_and() -> Tuple[str, Any]:
        node = parse_term()
        while True:
            current = peek()
            if current and current[0] == "AND":
                consume("AND")
                node = ("and", node, parse_term())
            else:
                break
        return node

    def parse_term() -> Tuple[str, Any]:
        current = peek()
        if current and current[0] == "LPAREN":
            consume("LPAREN")
            node = parse_or()
            if not peek() or peek()[0] != "RPAREN":
                raise _ConditionParseError("Missing closing parenthesis.")
            consume("RPAREN")
            return node
        return parse_comparison()

    def parse_comparison() -> Tuple[str, Any]:
        token_type, token_value = consume("IDENT")
        if token_value not in allowed_identifiers:
            raise _ConditionParseError("Unknown identifier.")
        op_token = consume("OP")
        number_token = consume("NUMBER")
        try:
            number_value = float(number_token[1])
        except ValueError as exc:
            raise _ConditionParseError("Invalid number.") from exc
        return ("cmp", token_value, op_token[1], number_value)

    return parse_expression()


def _evaluate_condition_expression(
    node: Tuple[str, Any], variables: Mapping[str, float]
) -> bool:
    return domain_evaluate_condition(node, variables)
    kind = node[0]
    if kind == "cmp":
        _, identifier, operator, right = node
        left = float(variables.get(identifier, 0.0))
        if operator == "<":
            return left < right
        if operator == "<=":
            return left <= right
        if operator == ">":
            return left > right
        if operator == ">=":
            return left >= right
        if operator == "==":
            return left == right
        if operator == "!=":
            return left != right
        raise _ConditionParseError("Unsupported operator.")
    if kind == "and":
        return _evaluate_condition_expression(node[1], variables) and _evaluate_condition_expression(
            node[2], variables
        )
    if kind == "or":
        return _evaluate_condition_expression(node[1], variables) or _evaluate_condition_expression(
            node[2], variables
        )
    raise _ConditionParseError("Unsupported condition.")


def _resource_adjustment_inputs(state):
    return tuple(state.get(key) for key in ("resource", "pool", "scope", "mode", "skip_disabled"))


def _resource_adjustment_details(translate, before, after, resource, requested, pool, limits):
    lines = []
    for name, delta in requested.items():
        old = before["countries"][name]
        new = after["countries"][name]
        balance = (cap_exempt_balance if pool == "cap_exempt" else
                   total_military_strength if resource in MILITARY_RESOURCES else regular_balance)
        start, end = balance(old, resource), balance(new, resource)
        resource_label = (translate("admin_resource_adjust", "cap_exempt_label", resource=resource)
                          if pool == "cap_exempt" else resource)
        lines.append(translate(
            "admin_resource_adjust", "requested_applied",
            country=escape(campaign_text(name, translate)), resource=escape(resource_label),
            requested=f"{delta:+d}", applied=f"{end - start:+d}", before=start, after=end,
        ))
        if resource in MILITARY_RESOURCES:
            lines.append(translate(
                "admin_resource_adjust", "pool_result",
                regular_before=regular_balance(old, resource), regular_after=regular_balance(new, resource),
                exempt_before=cap_exempt_balance(old, resource), exempt_after=cap_exempt_balance(new, resource),
                total_before=total_military_strength(old, resource), total_after=total_military_strength(new, resource),
            ))
        if pool == "cap_exempt":
            lines.append(translate("admin_resource_adjust", "exempt_limits"))
        bounded_resources = set()
        for limit in limits.get(name, ()):
            bounded_resources.add(limit.resource)
            lines.append(translate(
                "admin_resource_adjust", "limit_result", resource=escape(limit.resource),
                floor=limit.floor if limit.floor is not None else "—",
                cap=limit.ceiling if limit.ceiling is not None else "—",
            ))
        if resource not in bounded_resources:
            floor = 0 if resource in INFRASTRUCTURE_RESOURCES | MILITARY_RESOURCES else "—"
            lines.append(translate("admin_resource_adjust", "limit_result",
                                   resource=escape(resource), floor=floor, cap="—"))
        resource_keys = (old.get("resources", {}).keys() | new.get("resources", {}).keys()
                         | old.get("extra_resources", {}).keys() | new.get("extra_resources", {}).keys())
        for key in sorted(resource_keys):
            if key == resource:
                continue
            start_other = regular_balance(old, key)
            end_other = regular_balance(new, key)
            if start_other != end_other:
                lines.append(translate(
                    "admin_resource_adjust", "cap_side_effect", resource=escape(key),
                    before=start_other, after=end_other, applied=f"{end_other - start_other:+d}",
                ))
    return "\n".join(lines)


async def _render_resource_preview(context, state, translate, *, page, query=None, user_message=None):
    pending = state["resource_preview"]
    preview = pending["calculation"]
    lines = [translate("admin_resource_adjust", "preview_header",
                       resource=escape(preview.resource), amount=escape(pending["amount"]),
                       affected=preview.applied, skipped=len(pending["reasons"]))]
    lines.append(_resource_adjustment_details(
        translate, preview.before, preview.after, preview.resource, preview.deltas,
        "regular", preview.limits,
    ))
    for name, reason in pending["reasons"].items():
        lines.append(translate("admin_resource_adjust", reason,
                               country=escape(campaign_text(name, translate))))
    pages = paginate_html("\n\n".join(lines), limit=3200)
    page = max(0, min(page, len(pages) - 1))
    token = pending["token"]
    rows = []
    navigation = []
    for index, label in ((page - 1, "◀"), (page + 1, "▶")):
        if 0 <= index < len(pages):
            navigation.append(InlineKeyboardButton(
                label, callback_data=f"admin:resource_adjust:preview:{token}:{index}"))
    if navigation:
        rows.append(navigation)
    if page == len(pages) - 1 and preview.applied:
        rows.append([InlineKeyboardButton(
            translate("admin_resource_adjust", "confirm"),
            callback_data=f"admin:resource_adjust:confirm:{token}")])
    rows.append([InlineKeyboardButton(
        translate("general", "cancel", default="Cancel"),
        callback_data=f"admin:resource_adjust:cancel:{token}")])
    text = pages[page] + "\n\n" + translate(
        "admin_resource_adjust", "preview_footer", page=page + 1, pages=len(pages))
    markup = InlineKeyboardMarkup(rows)
    if query is not None:
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)
    elif state.get("message_context") and getattr(context, "bot", None) is not None:
        await context.bot.edit_message_text(
            text, **state["message_context"], parse_mode=ParseMode.HTML, reply_markup=markup)
    elif user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML, reply_markup=markup)


async def _handle_resource_preview(query, params, context, config, db):
    state = _admin_state(context)
    translate = state["translator"]
    pending = state.get("resource_preview")
    manager = database_manager(context)
    if (not pending or state.get("stage") != "preview" or len(params) < 2 or params[1] != pending["token"]
            or pending["actor_id"] != query.from_user.id
            or pending["inputs"] != _resource_adjustment_inputs(state)
            or pending["calculation"].database is not db
            or (manager is not None and (manager.active is not db
                or manager.generation != pending["generation"]))):
        await query.answer(translate("admin_resource_adjust", "preview_expired"), show_alert=True)
        return
    if params[0] == "preview":
        try:
            page = int(params[2])
        except (ValueError, IndexError):
            return
        await _render_resource_preview(context, state, translate, page=page, query=query)
        return
    preview = pending["calculation"]
    if params[0] == "confirm" and not preview.applied:
        await query.answer(translate("admin_resource_adjust", "preview_expired"), show_alert=True)
        return
    state.pop("resource_preview", None)
    if params[0] == "cancel":
        _clear_admin_state(context)
        await query.edit_message_text(
            translate("admin_resource_adjust", "preview_cancelled"),
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        return
    try:
        changes = AdminResourceService(db).confirm_many(
            preview, caps=_runtime_resource_caps(context, config, db),
            config=config, actor_id=query.from_user.id,
        )
    except StaleResourcePreview:
        state["stage"] = "amount"
        _set_awaiting_input(context, {"flow": "admin", "handler": "resource_adjust", "input_type": "string"})
        await _display_input_prompt(
            context, state, translate("admin_resource_adjust", "preview_expired") + "\n\n" + state.get("input_header", ""),
            query=query,
        )
        return
    except OSError:
        state["stage"] = "amount"
        _set_awaiting_input(context, {"flow": "admin", "handler": "resource_adjust", "input_type": "string"})
        await _display_input_prompt(
            context, state, translate("admin_resource_adjust", "preview_write_failed") + "\n\n" + state.get("input_header", ""),
            query=query,
        )
        return
    await _finish_resource_adjustment(
        context, db, state, translate, changes,
        translate("admin_resource_adjust", "preview_applied", count=preview.applied),
        preview.resource, "regular", state["scope"], state["mode"], pending["expression"],
        actor_from_user(query.from_user, role="admin"), time.time(),
    )


async def _apply_resource_adjustment(
    context, config: BotConfig, db: Database, amount: int | str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    resource = state.get("resource")
    pool = state.get("pool", "regular")
    scope = state.get("scope")
    mode = state.get("mode")
    if not resource or not scope or not mode:
        return
    expression: Optional[str] = None
    condition_text: Optional[str] = None
    condition_expr: Optional[Tuple[str, Any]] = None
    delta: Optional[int] = None
    set_amount: Optional[int] = None
    if scope == "single":
        amount_value: Optional[int] = None
        if isinstance(amount, str):
            try:
                raw_amount = amount.strip()
                if pool == "cap_exempt" and raw_amount.startswith("="):
                    set_amount = int(raw_amount[1:])
                    if set_amount < 0:
                        raise ValueError
                    amount_value = set_amount
                else:
                    amount_value = int(raw_amount)
            except ValueError:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "validation",
                            "invalid_integer",
                            default="Please provide a valid integer.",
                        )
                    )
                default_header = translate(
                    "admin_resource_adjust",
                    "prompt_value_default",
                    default="Enter a value.",
                )
                await _display_input_prompt(
                    context,
                    state,
                    state.get("input_header", default_header),
                )
                return
        else:
            amount_value = amount
        magnitude = abs(amount_value)
        delta = magnitude if mode == "give" else -magnitude
        if delta == 0 and set_amount is None:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_resource_adjust",
                        "nothing_to_change",
                        default="Nothing to change.",
                    )
                )
            default_header = translate(
                "admin_resource_adjust",
                "prompt_value_default",
                default="Enter a value.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
    else:
        if isinstance(amount, str):
            try:
                expression, condition_text = _split_adjustment_input(amount.strip())
            except _ConditionParseError:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "admin_resource_adjust",
                            "condition_invalid",
                            default=(
                                "Couldn't parse that condition. Use comparisons like "
                                "<code>factories &gt;= 2</code> combined with <code>and</code>/<code>or</code>."
                            ),
                        ),
                        parse_mode=ParseMode.HTML,
                    )
                default_header = translate(
                    "admin_resource_adjust",
                    "prompt_value_default",
                    default="Enter a value.",
                )
                await _display_input_prompt(
                    context,
                    state,
                    state.get("input_header", default_header),
                )
                return
            except ValueError:
                expression = ""
        else:
            magnitude = abs(amount)
            delta = magnitude if mode == "give" else -magnitude
            if delta == 0:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "admin_resource_adjust",
                            "nothing_to_change",
                            default="Nothing to change.",
                        )
                    )
                default_header = translate(
                    "admin_resource_adjust",
                    "prompt_value_default",
                    default="Enter a value.",
                )
                await _display_input_prompt(
                    context,
                    state,
                    state.get("input_header", default_header),
                )
                return

    if scope != "single" and isinstance(amount, str) and not expression:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_resource_adjust",
                    "expression_invalid",
                    default=(
                        "Couldn't evaluate that expression. Use numbers, + - * /, "
                        "parentheses, and resource names."
                    ),
                )
            )
        default_header = translate(
            "admin_resource_adjust",
            "prompt_value_default",
            default="Enter a value.",
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", default_header),
        )
        return

    caps = _runtime_resource_caps(context, config, db)
    caps_active = bool(caps)
    changes: Dict[str, Tuple[int, int]] = {}
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()

    if scope == "single":
        country = state.get("country")
        if not country:
            return

        details = ResourceAdjustmentDetails()
        try:
            changes = AdminResourceService(db).adjust_single(
                country=country, resource=resource, delta=delta, pool=pool,
                set_amount=set_amount, caps=caps if caps_active else None, details=details,
                config=config if user_message is not None else None,
                actor_id=getattr(getattr(user_message, "from_user", None), "id", None),
            )
        except PermissionError:
            _clear_admin_state(context)
            if user_message is not None:
                await user_message.reply_text(translate("errors", "not_admin", default="You are not an administrator."))
            return
        except ResourceBalanceError:
            if user_message is not None:
                await user_message.reply_text(translate(
                    "admin_resource_adjust", "insufficient_total",
                    default="The country does not have enough units in that pool."))
            return
        result_text = translate(
            "admin_resource_adjust", "single_applied",
            country=escape(campaign_text(country, translate)),
        )
        if set_amount is not None:
            result_text += "\n" + translate(
                "admin_resource_adjust", "result_exempt_set",
                resource=escape(format_resource_label(resource, _resource_emojis(context), translator=translate)),
                amount=set_amount, country=escape(campaign_text(country, translate)),
            )

    else:
        skip_disabled = state.get("skip_disabled", True)
        if resource not in BASE_RESOURCES:
            warning = translate(
                "admin_resource_adjust",
                "global_base_only",
                default=(
                    "Global adjustments are limited to base resources. "
                    "Please start over and pick a base resource."
                ),
            )
            if user_message is not None:
                await user_message.reply_text(warning, parse_mode=ParseMode.HTML)
            default_header = translate(
                "admin_resource_adjust",
                "prompt_value_default",
                default="Enter a value.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return

        total_countries = 0
        expression_deltas: Dict[str, int] = {}
        expression_used = expression is not None
        do_update = True

        if expression_used:
            snapshot = db.snapshot()
            countries = snapshot.get("countries", {})
            total_countries = len(countries)
            allowed_identifiers, global_values = _resource_expression_identifiers(snapshot)
            if condition_text:
                try:
                    condition_expr = _parse_condition_expression(
                        condition_text, allowed_identifiers
                    )
                except _ConditionParseError:
                    if user_message is not None:
                        await user_message.reply_text(
                            translate(
                                "admin_resource_adjust",
                                "condition_invalid",
                                default=(
                                    "Couldn't parse that condition. Use comparisons like "
                                    "<code>factories &gt;= 2</code> combined with <code>and</code>/<code>or</code>."
                                ),
                            ),
                            parse_mode=ParseMode.HTML,
                        )
                    default_header = translate(
                        "admin_resource_adjust",
                        "prompt_value_default",
                        default="Enter a value.",
                    )
                    await _display_input_prompt(
                        context,
                        state,
                        state.get("input_header", default_header),
                    )
                    return
            for country_name, country_data in countries.items():
                disabled = set(country_data.get("disabled_resources", []))
                if skip_disabled and resource in disabled:
                    continue
                variables = _resource_expression_variables(
                    country_data, allowed_identifiers, global_values
                )
                if condition_expr and not _evaluate_condition_expression(
                    condition_expr, variables
                ):
                    continue
                try:
                    value = _evaluate_resource_expression(
                        expression, variables, allowed_identifiers
                    )
                    amount_value = abs(_normalize_expression_result(value))
                except ValueError:
                    if user_message is not None:
                        await user_message.reply_text(
                            translate(
                                "admin_resource_adjust",
                                "expression_invalid",
                                default=(
                                    "Couldn't evaluate that expression. Use numbers, + - * /, "
                                    "parentheses, and resource names."
                                ),
                            )
                        )
                    default_header = translate(
                        "admin_resource_adjust",
                        "prompt_value_default",
                        default="Enter a value.",
                    )
                    await _display_input_prompt(
                        context,
                        state,
                        state.get("input_header", default_header),
                    )
                    return
                country_delta = amount_value if mode == "give" else -amount_value
                if country_delta != 0:
                    expression_deltas[country_name] = country_delta

            if total_countries == 0:
                result_text = translate(
                    "admin_resource_adjust",
                    "no_countries",
                    default="No countries registered to adjust.",
                )
                do_update = False

        if do_update:
            # The same snapshot supplies variables, conditions, balances and caps.
            if not expression_used:
                snapshot = db.snapshot()
                total_countries = len(snapshot.get("countries", {}))
                expression_deltas = {
                    name: delta for name, record in snapshot.get("countries", {}).items()
                    if not skip_disabled or resource not in record.get("disabled_resources", [])
                }
            try:
                preview = AdminResourceService(db).preview_many(
                    snapshot=snapshot, resource=resource, deltas=expression_deltas, caps=caps,
                    skip_disabled=skip_disabled,
                )
            except ResourceBalanceError:
                if user_message is not None:
                    await user_message.reply_text(translate(
                        "admin_resource_adjust", "insufficient_total",
                        default="A country does not have enough units for this adjustment."))
                return
            reasons = {}
            for name, record in snapshot.get("countries", {}).items():
                if name not in expression_deltas:
                    reasons[name] = ("skip_disabled" if skip_disabled and resource in
                                     record.get("disabled_resources", []) else "skip_condition_zero")
            manager = database_manager(context)
            state["resource_preview"] = {
                "calculation": preview, "token": secrets.token_urlsafe(8),
                "actor_id": getattr(getattr(user_message, "from_user", None), "id", None),
                "inputs": _resource_adjustment_inputs(state), "expression": expression,
                "amount": str(amount), "reasons": reasons,
                "generation": manager.generation if manager else None,
            }
            state["stage"] = "preview"
            _clear_awaiting_input(context)
            await _render_resource_preview(context, state, translate, page=0, user_message=user_message)
            return

    if scope == "single" and changes:
        requested = {country: set_amount - changes[country][0] if set_amount is not None else delta}
        result_text += "\n\n" + _resource_adjustment_details(
            translate, details.before, details.after, resource, requested, pool, details.limits,
        )

    await _finish_resource_adjustment(
        context, db, state, translate, changes, result_text, resource, pool, scope, mode,
        expression, actor, timestamp, user_message,
    )


async def _finish_resource_adjustment(
    context, db, state, translate, changes, result_text, resource, pool, scope, mode,
    expression, actor, timestamp, user_message=None,
):
    message_context = state.get("message_context")
    translate = translate or _admin_translator(context)
    _clear_admin_state(context)

    bot = getattr(context, "bot", None)
    notifications: List[Tuple[int, str]] = []
    if bot is not None and changes:
        emoji_map = _resource_emojis(context)
        for country_name, change in changes.items():
            before_value, after_value = change
            if before_value == after_value:
                continue
            try:
                player_ids = db.list_players_for_country(country_name)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning(
                    "Failed to list players for country %s: %s", country_name, exc
                )
                continue
            if not player_ids:
                continue
            delta_display = f"{after_value - before_value:+d}"
            for player_id in player_ids:
                player_translator = _get_translator(context, player_id)
                escaped_country = escape(campaign_text(country_name, player_translator))
                resource_label = format_resource_label(
                    resource,
                    emoji_map,
                    translator=player_translator,
                )
                if pool == "cap_exempt":
                    resource_label = player_translator(
                        "admin_resource_adjust", "cap_exempt_label",
                        default="Cap-exempt {resource}", resource=resource_label,
                    )
                message_text = player_translator(
                    "admin_resource_adjust",
                    "notification_player",
                    default="📢 <b>{country}</b>: {resource} {before} → {after} ({delta}).",
                    country=escaped_country,
                    resource=escape(resource_label),
                    before=before_value,
                    after=after_value,
                    delta=delta_display,
                )
                notifications.append((player_id, message_text))

    if bot is not None and notifications:
        for player_id, text in notifications:
            try:
                await bot.send_message(
                    chat_id=player_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                )
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning(
                    "Failed to notify player %s about resource adjustment: %s",
                    player_id,
                    exc,
                )
    if changes:
        for country_name, change in changes.items():
            before_value, after_value = change
            delta_value = after_value - before_value
            metadata = {
                "mode": mode,
                "scope": scope,
                "resource": resource,
                "delta": delta_value,
                "skip_disabled": state.get("skip_disabled", False),
                "handler": "_apply_resource_adjustment",
                "pool": pool,
            }
            if expression is not None:
                metadata["expression"] = expression
            log_game_event(
                "admin_resource_adjustment",
                actor=actor,
                target_country=country_name,
                resources_before={resource: before_value},
                resources_after={resource: after_value},
                metadata=metadata,
                timestamp=timestamp,
                logger=game_logger,
            )
    pages = paginate_html(result_text)
    panel = admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"]))
    for index, page in enumerate(pages):
        markup = panel if index == len(pages) - 1 else None
        if message_context and index == 0:
            await context.bot.edit_message_text(
                page, **message_context, parse_mode=ParseMode.HTML, reply_markup=markup,
            )
        elif message_context:
            await context.bot.send_message(
                chat_id=message_context["chat_id"], text=page,
                parse_mode=ParseMode.HTML, reply_markup=markup,
            )
        elif user_message is not None:
            await user_message.reply_text(page, parse_mode=ParseMode.HTML, reply_markup=markup)


async def _apply_extra_resources(
    context, config: BotConfig, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    before_snapshot = db.snapshot()
    before_info = before_snapshot.get("countries", {}).get(country, {})
    before_disabled = list(before_info.get("disabled_resources", [])) if isinstance(before_info, dict) else []
    tokens = [chunk.strip() for chunk in re.split(r"[\n,]+", text_value) if chunk.strip()]
    if not tokens:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "parse_missing",
                    default="Provide at least one resource and amount, e.g. <code>uranium 5</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        default_header = translate(
            "admin_extra_resources",
            "input_header_default",
            default="Enter resource updates.",
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", default_header),
        )
        return

    updates: List[Tuple[str, int]] = []
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    before_snapshot = db.snapshot()
    before_info = before_snapshot.get("countries", {}).get(country, {})
    before_extras = dict(before_info.get("extra_resources", {})) if isinstance(before_info, dict) else {}
    for token in tokens:
        normalized = re.sub(r"[:=]", " ", token)
        parts = [segment for segment in normalized.split() if segment]
        if len(parts) != 2:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_extra_resources",
                        "parse_invalid_entry",
                        default="Couldn't parse entry <code>{token}</code>. Use 'resource amount'.",
                        token=escape(token),
                    ),
                    parse_mode=ParseMode.HTML,
                )
            default_header = translate(
                "admin_extra_resources",
                "input_header_default",
                default="Enter resource updates.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
        resource_name = parts[0].strip().lower().replace(" ", "_")
        if is_reserved_pool_name(resource_name):
            if user_message is not None:
                await user_message.reply_text(translate(
                    "admin_extra_resources", "reserved_pool",
                    default="Cap-exempt units must be managed through the military pool controls."))
            return
        try:
            amount = int(parts[1])
        except ValueError:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_extra_resources",
                        "parse_invalid_amount",
                        default="Amounts must be integers. Example: <code>aluminium 3</code>.",
                    ),
                    parse_mode=ParseMode.HTML,
                )
            default_header = translate(
                "admin_extra_resources",
                "input_header_default",
                default="Enter resource updates.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
        updates.append((resource_name, amount))

    AdminResourceService(db).set_extra_resources(
        country=country, updates=updates,
        actor_id=getattr(getattr(user_message, "from_user", None), "id", None),
    )
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "country_removed",
                    default="Country no longer exists. Returning to the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    emoji_map = _resource_emojis(context)
    header = _extra_resource_prompt(country, snapshot, emoji_map, translate)
    state["input_header"] = header
    extras_text = _format_extra_mapping(
        info.get("extra_resources", {}), emoji_map, translate=translate
    )
    if user_message is not None:
        await user_message.reply_text(
            translate(
                "admin_extra_resources",
                "update_success",
                default="Extra resources for <b>{country}</b> updated. Current extras: {extras}.",
                country=escape(campaign_text(country, translate)),
                extras=extras_text,
            ),
            parse_mode=ParseMode.HTML,
        )
    after_extras = {}
    try:
        for key, value in info.get("extra_resources", {}).items():
            after_extras[key] = int(value)
    except Exception:
        after_extras = {
            key: value
            for key, value in info.get("extra_resources", {}).items()
        }
    before_payload: Dict[str, int] = {}
    for key, value in before_extras.items():
        try:
            before_payload[key] = int(value)
        except (TypeError, ValueError):
            continue
    log_game_event(
        "admin_extra_resources_update",
        actor=actor,
        target_country=country,
        resources_before=before_payload,
        resources_after=after_extras,
        metadata={
            "updates": updates,
            "handler": "_apply_extra_resources",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    await _display_input_prompt(context, state, header)


async def _apply_disabled_resources(
    context, config: BotConfig, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    tokens = [chunk.strip() for chunk in re.split(r"[\n,]+", text_value) if chunk.strip()]
    clear_requested = False
    actions: List[Tuple[str, str]] = []
    for token in tokens:
        lowered = token.lower()
        if lowered in {"clear", "reset", "none"}:
            clear_requested = True
            continue
        action = "add"
        name_token = token
        if name_token[0] in "+-":
            action = "remove" if name_token[0] == "-" else "add"
            name_token = name_token[1:]
        resource_name = name_token.strip().lower().replace(" ", "_")
        if not resource_name:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_disabled_resources",
                        "parse_missing_name",
                        default="Please specify resource names to disable or enable.",
                    ),
                    parse_mode=ParseMode.HTML,
                )
            default_header = translate(
                "admin_disabled_resources",
                "input_header_default",
                default="Enter resource names.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
        actions.append((action, resource_name))

    if not actions and not clear_requested:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "parse_missing_entries",
                    default="Provide resource names separated by commas or use 'clear' to remove all.",
                ),
                parse_mode=ParseMode.HTML,
            )
        default_header = translate(
            "admin_disabled_resources",
            "input_header_default",
            default="Enter resource names.",
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", default_header),
        )
        return

    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "country_removed",
                    default="Country no longer exists. Returning to the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    before_disabled = list(info.get("disabled_resources", []))
    disabled_set = set(info.get("disabled_resources", []))
    if clear_requested:
        disabled_set.clear()
    for action, resource_name in actions:
        if action == "add":
            disabled_set.add(resource_name)
        else:
            disabled_set.discard(resource_name)

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        country_data["disabled_resources"] = sorted(disabled_set)

    db.update(mutator)
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "country_removed",
                    default="Country no longer exists. Returning to the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    emoji_map = _resource_emojis(context)
    header = _disabled_resource_prompt(country, snapshot, emoji_map, translate)
    state["input_header"] = header
    disabled_text = _format_resource_names(
        info.get("disabled_resources", []), emoji_map, translate=translate
    )
    if user_message is not None:
        await user_message.reply_text(
            translate(
                "admin_disabled_resources",
                "update_success",
                default="Disabled resources for <b>{country}</b> updated: {disabled}.",
                country=escape(campaign_text(country, translate)),
                disabled=disabled_text,
            ),
            parse_mode=ParseMode.HTML,
        )
    after_disabled = list(info.get("disabled_resources", []))
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    log_game_event(
        "admin_disabled_resources_update",
        actor=actor,
        target_country=country,
        resources_before={name: True for name in before_disabled},
        resources_after={name: True for name in after_disabled},
        metadata={
            "actions": actions,
            "cleared": clear_requested,
            "handler": "_apply_disabled_resources",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    await _display_input_prompt(context, state, header)


async def _apply_player_assignment(
    context, config: BotConfig, db: Database, user_id: int, user_message=None
) -> None:
    state = _admin_state(context)
    country = state.get("country")
    translate = _admin_translator(context)
    actor_id = getattr(getattr(user_message, "from_user", None), "id", None)
    if state.get("flow") != "add_player" or state.get("stage") != "manual" or not country or actor_id is None or not is_admin(actor_id, config, db) or not ownership_preview.session_current(
            state.get("assignment_binding"), context, db, actor_id):
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_assign_player",
                    "selection_expired",
                    default="Selection expired. Start again.",
                )
            )
        return
    if (country not in db.snapshot().get("countries", {})
            or db.snapshot()["countries"][country] != state.get("assignment_country_record")):
        await user_message.reply_text(
            translate("admin_assign_player", "country_unavailable_alert", default="Country not available")
        )
        return
    ownership_preview.select_player(state, db, user_id, manual=True)
    await ownership_preview.render(context, db, user_message=user_message)


async def _apply_admin_promotion(
    context,
    config: BotConfig,
    db: Database,
    user_id: int,
    *,
    query=None,
    message=None,
    toggle: bool = False,
    enable: Optional[bool] = None,
) -> None:
    existing_admins = _role_active_ids("admin", config, db)
    locked_admins = _role_locked_ids("admin", config, db)
    translate = _admin_translator(context)
    is_admin = user_id in existing_admins or user_id in locked_admins

    if toggle:
        enable = not is_admin
    if enable is None:
        enable = True

    if enable and is_admin:
        if query is not None:
            await query.answer(
                translate(
                    "admin_add_admin",
                    "already_admin_alert",
                    default="Already an admin",
                )
            )
        elif message is not None:
            await message.reply_text(
                translate(
                    "admin_add_admin",
                    "already_admin_reply",
                    default="User is already an admin.",
                )
            )
        return

    if not enable:
        if user_id in locked_admins:
            warning = translate(
                "admin_add_admin",
                "locked_admin_alert",
                default="This admin entry cannot be removed.",
            )
            if query is not None:
                await query.answer(warning, show_alert=True)
            elif message is not None:
                await message.reply_text(warning)
            return
        if user_id not in db.list_admins():
            warning = translate(
                "admin_add_admin",
                "not_admin_alert",
                default="User is not in the admin list.",
            )
            if query is not None:
                await query.answer(warning, show_alert=True)
            elif message is not None:
                await message.reply_text(warning)
            return

    initiator = getattr(query, "from_user", None) or getattr(message, "from_user", None)
    actor = actor_from_user(initiator, role="admin")
    timestamp = time.time()
    snapshot_before = db.snapshot()
    previous_admins = snapshot_before.get("admins", []) if isinstance(snapshot_before, dict) else []
    try:
        chat = await context.bot.get_chat(user_id)
        display = chat.full_name
    except Exception:
        display = str(user_id)

    if enable:
        db.add_admin(user_id)
    else:
        db.remove_admin(user_id)
    updated_admins = db.list_admins()
    _sync_role_environment("admin", config, db)

    event = "admin_promotion" if enable else "admin_removal"
    log_game_event(
        event,
        actor=actor,
        target_country=None,
        resources_before={},
        resources_after={},
        metadata={
            "promoted_user": user_id,
            "previous_admins": previous_admins,
            "updated_admins": updated_admins,
            "handler": "_apply_admin_promotion",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    text = translate(
        "admin_panel",
        "admin_added" if enable else "admin_removed",
        default=(
            "User <b>{user}</b> added to the admin list."
            if enable
            else "User <b>{user}</b> removed from the admin list."
        ),
        user=escape(display),
    )
    if query is not None and query.message is not None:
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
        _clear_admin_state(context)
        return

    state = _admin_state(context)
    message_context = state.get("message_context")
    _clear_admin_state(context)
    if message_context:
        await context.bot.edit_message_text(
            text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
    elif message is not None:
        await message.reply_text(text, parse_mode=ParseMode.HTML)
