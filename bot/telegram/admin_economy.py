"""Admin resource-cap and country-modifier workflows."""
from __future__ import annotations

from ..domain.campaign_modifiers import PURCHASE_MODIFIER_KEYS
from ..domain.pricing import InvalidPrice, pricing_number

from ..campaign_localization import campaign_text

from html import escape
import re
from typing import Any, Dict, List, Mapping, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig, SUPPORTED_MODIFIER_KEYS, resource_caps_to_dict
from ..application.resource_caps import GlobalResourceCapService
from ..domain.economy import ResourceCapValueError, finite_cap_ratio
from ..runtime_config import runtime_config
from ..database import Database
from ..domain.campaign_modifiers import (
    MODIFIER_ALIASES,
    canonical_modifier_key as _canonical_modifier_key,
)
from ..i18n import Translator
from ..keyboards import admin_panel_keyboard
from ..presentation import modifier_label, paginate_html
from ..modifier_presentation import describe_modifier_breakdown
from ..utils import format_resource_label
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_pagination_row,
    _clear_admin_state,
    _clear_awaiting_input,
    _display_input_prompt,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_admin_translator,
    _resolve_keyboard_token,
    _store_message_context,
)
from .admin_entities import _resource_emojis, _show_country_list
from .admin_help import render_admin_help
from .common import (
    _paginate,
    _set_awaiting_input,
)
from .runtime_cache import _refresh_resource_caps_cache

def _modifier_value(
    values: Dict[str, float],
    modifier_key: str,
    defaults: Optional[Dict[str, float]] = None,
) -> Optional[float]:
    canonical = _canonical_modifier_key(modifier_key)
    if canonical in values:
        return values[canonical]
    if canonical != modifier_key and modifier_key in values:
        return values[modifier_key]
    for alias, target in MODIFIER_ALIASES.items():
        if target == canonical and alias in values:
            return values[alias]
    if defaults is None:
        return None
    return defaults.get(canonical, defaults.get(modifier_key, 1.0))


def _apply_caps_to_all_countries(db: Database, caps: Mapping[str, Any]) -> None:
    from ..application.admin_resources import AdminResourceService
    AdminResourceService(db).enforce_new_caps(caps)


def _edit_global_cap(context, config: BotConfig, db: Database,
                     resource: str, cap: dict[str, Any] | None) -> bool:
    fallback = resource_caps_to_dict(config.resource_caps) if runtime_config(context) else {}
    changed = GlobalResourceCapService(db).edit(
        resource=resource, cap=cap, fallback_caps=fallback)
    _refresh_resource_caps_cache(context, db)
    return changed


async def _cap_input_error(context, state, translate, user_message) -> None:
    if user_message is not None:
        await user_message.reply_text(translate(
            "admin_resource_caps", "ratio.finite_required",
            default="Use a finite ratio whose limit can be calculated for every country."),
            parse_mode=ParseMode.HTML)
    await _display_input_prompt(context, state, state.get("input_header") or translate(
        "admin_resource_caps", "ratio.input_prompt", default="Enter the ratio"))


def _format_ratio_value(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "?"
    formatted = f"{number:.3f}".rstrip("0").rstrip(".")
    return formatted or "0"


def _resource_cap_summary_line(
    resource: str,
    entry: Mapping[str, Any],
    emoji_map: Mapping[str, str],
    translate: Translator,
) -> str:
    label = format_resource_label(resource, emoji_map, translator=translate)
    parts: List[str] = []
    min_value = entry.get("min") if isinstance(entry, Mapping) else None
    max_value = entry.get("max") if isinstance(entry, Mapping) else None
    if isinstance(min_value, (int, float)):
        parts.append(
            translate(
                "admin_resource_caps",
                "summary_min",
                default="min <code>{value}</code>",
                value=escape(str(int(min_value))),
            )
        )
    if isinstance(max_value, (int, float)):
        parts.append(
            translate(
                "admin_resource_caps",
                "summary_max",
                default="max <code>{value}</code>",
                value=escape(str(int(max_value))),
            )
        )
    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    if isinstance(ratios, Mapping) and ratios:
        ratio_segments: List[str] = []
        for base, value in sorted(ratios.items()):
            base_label = format_resource_label(
                str(base), emoji_map, translator=translate
            )
            ratio_segments.append(
                translate(
                    "admin_resource_caps",
                    "summary_ratio_item",
                    default="{base} × <code>{value}</code>",
                    base=escape(base_label),
                    value=escape(_format_ratio_value(value)),
                )
            )
        parts.append(
            translate(
                "admin_resource_caps",
                "summary_ratios_prefix",
                default="ratios: ",
            )
            + ", ".join(ratio_segments)
        )
    detail = (
        ", ".join(parts)
        if parts
        else translate(
            "admin_resource_caps",
            "summary_no_limits",
            default="No limits configured",
        )
    )
    return translate(
        "admin_resource_caps",
        "summary_line",
        default="• <b>{label}</b>: {detail}",
        label=escape(label),
        detail=detail,
    )


def _resource_caps_overview(
    caps: Mapping[str, Any], emoji_map: Mapping[str, str], translate: Translator
) -> str:
    lines = [
        translate(
            "admin_resource_caps",
            "overview_heading",
            default="<b>Resource caps</b>",
        )
    ]
    if not caps:
        lines.append("")
        lines.append(
            translate(
                "admin_resource_caps",
                "overview_empty",
                default="No resource caps configured yet. Use the button below to add one.",
            )
        )
        return "\n".join(lines)
    lines.append("")
    lines.append(
        translate(
            "admin_resource_caps",
            "overview_current_heading",
            default="Current caps:",
        )
    )
    for resource in sorted(caps):
        entry = caps.get(resource)
        mapping = entry if isinstance(entry, Mapping) else {}
        lines.append(
            _resource_cap_summary_line(resource, mapping, emoji_map, translate)
        )
    return "\n".join(lines)


def _resource_cap_detail_text(
    resource: str,
    entry: Mapping[str, Any],
    emoji_map: Mapping[str, str],
    translate: Translator,
    *,
    highlight: Optional[str] = None,
) -> str:
    label = format_resource_label(resource, emoji_map, translator=translate)
    lines: List[str] = []
    if highlight:
        lines.append(highlight)
        lines.append("")
    lines.append(
        translate(
            "admin_resource_caps",
            "detail_heading",
            default="<b>{label}</b> cap configuration:",
            label=escape(label),
        )
    )
    min_value = entry.get("min") if isinstance(entry, Mapping) else None
    max_value = entry.get("max") if isinstance(entry, Mapping) else None
    if isinstance(min_value, (int, float)):
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_min_set",
                default="• Minimum: <code>{value}</code>",
                value=escape(str(int(min_value))),
            )
        )
    else:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_min_unset",
                default="• Minimum: <i>not set</i>",
            )
        )
    if isinstance(max_value, (int, float)):
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_max_set",
                default="• Maximum: <code>{value}</code>",
                value=escape(str(int(max_value))),
            )
        )
    else:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_max_unset",
                default="• Maximum: <i>not set</i>",
            )
        )
    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    if isinstance(ratios, Mapping) and ratios:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_ratios_heading",
                default="• Ratios:",
            )
        )
        for base, value in sorted(ratios.items()):
            base_label = format_resource_label(
                str(base), emoji_map, translator=translate
            )
            lines.append(
                translate(
                    "admin_resource_caps",
                    "detail_ratio_item",
                    default="&nbsp;&nbsp;• {base} × <code>{value}</code>",
                    base=escape(base_label),
                    value=escape(_format_ratio_value(value)),
                )
            )
    else:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_ratios_empty",
                default="• Ratios: <i>none</i>",
            )
        )
    return "\n".join(lines)


def _resource_caps_list_keyboard(
    context, caps: Mapping[str, Any], translate: Translator
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = "admin:resource_caps"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = _resource_emojis(context)
    if caps:
        for resource in sorted(caps):
            token = _register_keyboard_token(state, namespace, resource, prefix="c")
            label = format_resource_label(
                resource, emoji_map, translator=translate
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=label, callback_data=f"admin:resource_caps:select:{token}"
                    )
                ]
            )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_resource_caps",
                        "list_empty",
                        default="No resource caps",
                    ),
                    callback_data="admin:noop",
                )
            ]
        )
    rows.append([InlineKeyboardButton(
        text=translate("admin_resource_caps", "country_button", default="🌐 Country limits"),
        callback_data="admin:resource_caps:country",
    )])
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "list_add_button",
                    default="➕ Add cap",
                ),
                callback_data="admin:resource_caps:add",
            ),
            InlineKeyboardButton(
                text=translate("admin_help", "button", default="❓ Help"),
                callback_data="admin:resource_caps:help:list",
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


def _resource_cap_detail_keyboard(
    context,
    resource: str,
    entry: Mapping[str, Any],
    translate: Translator,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    _reset_keyboard_tokens(state, "admin:resource_caps:localize")
    localize_token = _register_keyboard_token(
        state, "admin:resource_caps:localize", resource, prefix="l"
    )
    min_row = [
        InlineKeyboardButton(
            text=translate(
                "admin_resource_caps",
                "button_set_min",
                default="Set min",
            ),
            callback_data="admin:resource_caps:set_min",
        )
    ]
    if isinstance(entry.get("min"), (int, float)):
        min_row.append(
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "button_clear_min",
                    default="Clear min",
                ),
                callback_data="admin:resource_caps:clear_min",
            )
        )
    rows.append(min_row)
    max_row = [
        InlineKeyboardButton(
            text=translate(
                "admin_resource_caps",
                "button_set_max",
                default="Set max",
            ),
            callback_data="admin:resource_caps:set_max",
        )
    ]
    if isinstance(entry.get("max"), (int, float)):
        max_row.append(
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "button_clear_max",
                    default="Clear max",
                ),
                callback_data="admin:resource_caps:clear_max",
            )
        )
    rows.append(max_row)

    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    state = _admin_state(context)
    namespace = f"admin:resource_caps:ratio:{resource}"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = _resource_emojis(context)
    if isinstance(ratios, Mapping) and ratios:
        for base, value in sorted(ratios.items()):
            token = _register_keyboard_token(state, namespace, str(base), prefix="r")
            base_label = format_resource_label(
                str(base),
                emoji_map,
                translator=translate,
            )
            ratio_display = _format_ratio_value(value)
            rows.append(
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_resource_caps",
                            "detail_ratio_button",
                            default="{base} × {value}",
                            base=base_label,
                            value=ratio_display,
                        ),
                        callback_data=f"admin:resource_caps:ratio:select:{token}",
                    )
                ]
            )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "detail_add_ratio_button",
                    default="➕ Add ratio",
                ),
                callback_data="admin:resource_caps:ratio:add",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "detail_remove_button",
                    default="🗑️ Remove cap",
                ),
                callback_data="admin:resource_caps:delete",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "button_set_localized",
                    default="🌐 Set localized name",
                ),
                callback_data=f"admin:extra_resources:localize:resource:select:{localize_token}",
            ),
            InlineKeyboardButton(
                text=translate("admin_help", "button", default="❓ Help"),
                callback_data="admin:resource_caps:help:detail",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:resource_caps:back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _resource_cap_ratio_text(
    resource: str,
    base_resource: str,
    entry: Mapping[str, Any],
    emoji_map: Mapping[str, str],
    translate: Translator,
    *,
    highlight: Optional[str] = None,
) -> str:
    label = format_resource_label(resource, emoji_map, translator=translate)
    base_label = format_resource_label(
        base_resource, emoji_map, translator=translate
    )
    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    value = None
    if isinstance(ratios, Mapping):
        value = ratios.get(base_resource)
    ratio_display = _format_ratio_value(value)
    lines: List[str] = []
    if highlight:
        lines.append(highlight)
        lines.append("")
    lines.append(
        translate(
            "admin_resource_caps",
            "ratio_heading",
            default=(
                "Adjust cap ratio for <b>{target}</b> based on <b>{base}</b>.\n"
                "Current value: <code>{value}</code>"
            ),
            target=escape(label),
            base=escape(base_label),
            value=escape(ratio_display),
        )
    )
    lines.append(
        translate(
            "admin_resource_caps",
            "ratio_help",
            default="Use the buttons below to update or remove this ratio.",
        )
    )
    return "\n".join(lines)


def _resource_cap_ratio_keyboard(translate: Translator) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_resource_caps",
                        "button_set_ratio",
                        default="Set ratio",
                    ),
                    callback_data="admin:resource_caps:ratio:edit",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_resource_caps",
                        "button_remove_ratio",
                        default="Remove ratio",
                    ),
                    callback_data="admin:resource_caps:ratio:remove",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:resource_caps:ratio:back",
                )
            ],
        ]
    )


async def _render_resource_caps_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if not translate:
        user_id = getattr(getattr(query, "from_user", None), "id", None)
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    caps = db.get_resource_caps()
    emoji_map = _resource_emojis(context)
    text = _resource_caps_overview(caps, emoji_map, translate)
    if highlight:
        text = f"{highlight}\n\n{text}"
    keyboard = _resource_caps_list_keyboard(context, caps, translate)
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


async def _render_resource_cap_detail(
    context,
    state: Dict,
    db: Database,
    resource: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if not translate:
        user_id = getattr(getattr(query, "from_user", None), "id", None)
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    caps = db.get_resource_caps()
    entry = caps.get(resource)
    mapping = entry if isinstance(entry, Mapping) else {}
    emoji_map = _resource_emojis(context)
    state["localize_back_callback"] = "admin:resource_caps:back"
    text = _resource_cap_detail_text(
        resource,
        mapping,
        emoji_map,
        translate,
        highlight=highlight,
    )
    keyboard = _resource_cap_detail_keyboard(context, resource, mapping, translate)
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


async def _render_resource_cap_ratio(
    context,
    state: Dict,
    db: Database,
    resource: str,
    base_resource: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if not translate:
        user_id = getattr(getattr(query, "from_user", None), "id", None)
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    caps = db.get_resource_caps()
    entry = caps.get(resource)
    mapping = entry if isinstance(entry, Mapping) else {}
    emoji_map = _resource_emojis(context)
    text = _resource_cap_ratio_text(
        resource,
        base_resource,
        mapping,
        emoji_map,
        translate,
        highlight=highlight,
    )
    keyboard = _resource_cap_ratio_keyboard(translate)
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


def _format_global_variable_value(
    value: Any, translate: Optional[Translator] = None
) -> str:
    if translate is not None:
        if value is None:
            unset = translate("admin_globals", "unset", default="unset")
            return unset or "unset"
        if isinstance(value, bool):
            key = "boolean_true" if value else "boolean_false"
            default = "true" if value else "false"
            translated = translate("admin_globals", key, default=default)
            return translated or default
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _modifier_names() -> List[str]:
    return sorted(SUPPORTED_MODIFIER_KEYS)


def _build_modifier_keyboard(
    context,
    modifier_names: List[str],
    values: Dict[str, float],
    prefix: str,
    back_callback: str,
    page: int,
    *,
    namespace: Optional[str] = None,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    token_namespace = namespace or prefix
    _reset_keyboard_tokens(state, token_namespace)
    translator = _resolve_admin_translator(context, translate)
    if translator:
        empty_label = translator(
            "admin_modifiers",
            "keyboard_empty",
            default="No modifiers",
        )
        default_back_label = translator(
            "admin_modifiers",
            "keyboard_back",
            default=translator("general", "back", default="⬅️ Back"),
        )
    else:
        empty_label = "No modifiers"
        default_back_label = "⬅️ Back"
    back_text = back_label or default_back_label
    supported_names = sorted(
        {
            _canonical_modifier_key(name)
            for name in modifier_names
            if _canonical_modifier_key(name) in SUPPORTED_MODIFIER_KEYS
        }
    )
    if supported_names:
        visible, total_pages, current_page = _paginate(supported_names, page)
        for name in visible:
            value = _modifier_value(values, name)
            label = modifier_label(name, translator)
            display = (
                f"{label} ({value:.2f})"
                if isinstance(value, (int, float))
                else label
            )
            token = _register_keyboard_token(state, token_namespace, name, prefix="m")
            rows.append(
                [
                    InlineKeyboardButton(
                        text=display,
                        callback_data=f"{prefix}:select:{token}",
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
    if supported_names and state.get("flow") == "modifiers" and state.get("country"):
        rows.append([InlineKeyboardButton(
            text=translator("modifier_breakdown", "button"),
            callback_data="admin:modifiers:breakdown:0")])
    rows.append([InlineKeyboardButton(text=back_text, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


async def _admin_modifier_breakdown(query, context, db, state, translate, page):
    snapshot = db.snapshot()
    country = state.get("country")
    if state.get("flow") != "modifiers" or country not in snapshot.get("countries", {}):
        await query.answer(translate("admin_modifiers", "country_unavailable"), show_alert=True)
        return
    heading = translate("admin_modifiers", "prompt_modifier",
                        country=escape(campaign_text(country, translate)))
    pages = paginate_html(heading + "\n\n" + describe_modifier_breakdown(
        snapshot, country, translate, include_neutral=True))
    page = max(0, min(page, len(pages) - 1))
    rows = []
    navigation = []
    for target, label in ((page - 1, translate("admin_list_navigation", "prev")),
                          (page + 1, translate("admin_list_navigation", "next"))):
        if 0 <= target < len(pages):
            navigation.append(InlineKeyboardButton(
                label, callback_data=f"admin:modifiers:breakdown:{target}"))
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton(translate("general", "back"),
                                     callback_data="admin:modifiers:modifier:back")])
    await query.edit_message_text(pages[page], parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(rows))


async def _admin_modifiers(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "modifiers", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:modifiers:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_modifiers",
                "prompt_country",
                default="Select a country to adjust modifiers:",
            ),
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "breakdown":
        try:
            page = int(params[1]) if len(params) > 1 else 0
        except ValueError:
            page = 0
        await _admin_modifier_breakdown(query, context, db, state, translate, page)
        return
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
                prefix="admin:modifiers:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_modifiers",
                    "prompt_country",
                    default="Select a country to adjust modifiers:",
                ),
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:modifiers:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_modifiers",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            names = _modifier_names()
            values = snapshot.get("countries", {}).get(country, {}).get("modifiers", {})
            state.update(
                {
                    "country": country,
                    "stage": "modifier",
                    "modifier_page": 0,
                    "modifiers": names,
                    "modifier_values": values,
                }
            )
            keyboard = _build_modifier_keyboard(
                context,
                names,
                values,
                prefix="admin:modifiers:modifier",
                back_callback="admin:modifiers:country:back",
                page=0,
                translate=translate,
            )
            await query.edit_message_text(
                translate(
                    "admin_modifiers",
                    "prompt_modifier",
                    default="Select a modifier for <b>{country}</b>:",
                    country=escape(campaign_text(str(country), translate)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("modifiers", None)
            state.pop("modifier_values", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:modifiers:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_modifiers",
                    "prompt_country",
                    default="Select a country to adjust modifiers:",
                ),
                translate=translate,
            )
            return
        return

    if stage == "modifier":
        modifiers = state.get("modifiers", [])
        country = state.get("country")
        values = db.snapshot().get("countries", {}).get(country, {}).get("modifiers", {})
        state["modifier_values"] = values
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["modifier_page"] = page
            keyboard = _build_modifier_keyboard(
                context,
                modifiers,
                values,
                prefix="admin:modifiers:modifier",
                back_callback="admin:modifiers:country:back",
                page=page,
                translate=translate,
            )
            await query.edit_message_text(
                translate(
                    "admin_modifiers",
                    "prompt_modifier",
                    default="Select a modifier for <b>{country}</b>:",
                    country=escape(campaign_text(str(country), translate)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            modifier = _resolve_keyboard_token(
                context, "admin:modifiers:modifier", token
            )
            canonical_modifier = (
                _canonical_modifier_key(modifier) if modifier else None
            )
            if canonical_modifier not in SUPPORTED_MODIFIER_KEYS:
                await query.answer(
                    translate(
                        "admin_modifiers",
                        "modifier_unavailable",
                        default="Modifier not available.",
                    ),
                    show_alert=True,
                )
                return
            modifier = canonical_modifier
            current_value = _modifier_value(
                values, modifier, config.default_modifiers.dict()
            )
            header = translate(
                "admin_modifiers",
                "input_header_value",
                default="Set the value for <b>{modifier}</b> in <b>{country}</b> (current: {current}).",
                modifier=escape(str(modifier)),
                country=escape(campaign_text(str(country), translate)),
                current=escape(_format_global_variable_value(current_value)),
            )
            state.update(
                {
                    "stage": "value",
                    "modifier": modifier,
                    "input_header": header,
                    "input_back_callback": "admin:modifiers:modifier:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "modifier_value",
                    "input_type": "float",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            _clear_awaiting_input(context)
            keyboard = _build_modifier_keyboard(
                context,
                modifiers,
                values,
                prefix="admin:modifiers:modifier",
                back_callback="admin:modifiers:country:back",
                page=state.get("modifier_page", 0),
                translate=translate,
            )
            await query.edit_message_text(
                translate(
                    "admin_modifiers",
                    "prompt_modifier",
                    default="Select a modifier for <b>{country}</b>:",
                    country=escape(campaign_text(str(country), translate)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        return

    if stage == "value":
        header = state.get("input_header") or translate(
            "admin_modifiers",
            "input_header_value_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_resource_caps(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    if params and params[0] == "country":
        from .admin_country_caps import handle_country_caps
        await handle_country_caps(query, params[1:], context, config, db)
        return
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    state["flow"] = "resource_caps"
    emoji_map = _resource_emojis(context)

    if not params:
        _clear_awaiting_input(context)
        state.pop("country_cap_tokens", None)
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query)
        return

    command = params[0]

    if command == "help":
        _clear_awaiting_input(context)
        destination = params[1] if len(params) > 1 else "list"
        if destination == "detail" and not state.get("resource"):
            await query.answer(
                tr("alerts.selection_expired", "Resource selection expired"),
                show_alert=True,
            )
            await _render_resource_caps_menu(context, state, db, query=query)
            return
        await render_admin_help(
            query,
            translate,
            "resource_caps",
            back_callback=(
                "admin:resource_caps:detail"
                if destination == "detail"
                else "admin:resource_caps"
            ),
            context=context,
        )
        return

    if command == "back":
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query)
        return

    if command == "detail":
        resource = state.get("resource")
        if not resource:
            await query.answer(
                tr("alerts.selection_expired", "Resource selection expired"),
                show_alert=True,
            )
            await _render_resource_caps_menu(context, state, db, query=query)
            return
        state["stage"] = "detail"
        await _render_resource_cap_detail(context, state, db, resource, query=query)
        return

    if command == "select" and len(params) > 1:
        token = params[1]
        resource = _resolve_keyboard_token(context, "admin:resource_caps", token)
        if not resource:
            await query.answer(
                tr("alerts.not_available", "Resource cap not available"),
                show_alert=True,
            )
            return
        state["stage"] = "detail"
        state["resource"] = resource
        state.pop("ratio_base", None)
        await _render_resource_cap_detail(context, state, db, resource, query=query)
        return

    if command == "add":
        header = tr(
            "inputs.add_header",
            (
                "Enter the resource name to configure caps for:\n"
                "Use lowercase words separated by spaces or underscores."
            ),
        )
        state["stage"] = "add"
        state["input_header"] = header
        state["input_back_callback"] = "admin:resource_caps:back"
        state["input_cancel_callback"] = "admin:panel:back"
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "resource_caps_add", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    resource = state.get("resource")
    if command != "ratio" and not resource:
        await query.answer(
            tr("alerts.select_first", "Select a resource first"), show_alert=True
        )
        return

    if command == "delete":
        if not _edit_global_cap(context, config, db, resource, None):
            await query.answer(
                tr("alerts.already_removed", "Resource cap already removed"),
                show_alert=True,
            )
            await _render_resource_caps_menu(context, state, db, query=query)
            return
        highlight = (
            tr(
                "highlights.cap_removed",
                "<i>{label} cap removed.</i>",
                label=escape(
                    format_resource_label(
                        resource, emoji_map, translator=translate
                    )
                ),
            )
        )
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query, highlight=highlight)
        return

    if command in {"set_min", "set_max"}:
        label = format_resource_label(resource, emoji_map, translator=translate)
        header_key = (
            "inputs.set_min_header" if command == "set_min" else "inputs.set_max_header"
        )
        header = tr(
            header_key,
            (
                "Enter a minimum value for <b>{label}</b>:"
                if command == "set_min"
                else "Enter a maximum value for <b>{label}</b>:"
            ),
            label=escape(label),
        )
        state["stage"] = "detail"
        state["input_header"] = header
        state["input_back_callback"] = "admin:resource_caps:detail"
        state["input_cancel_callback"] = "admin:panel:back"
        handler = "resource_caps_set_min" if command == "set_min" else "resource_caps_set_max"
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": handler, "input_type": "int"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if command in {"clear_min", "clear_max"}:
        caps = db.get_resource_caps()
        entry = caps.get(resource)
        if not isinstance(entry, dict) or command == "clear_min" and "min" not in entry:
            await query.answer(
                tr("alerts.minimum_not_set", "Minimum not set"), show_alert=True
            )
            return
        if command == "clear_max" and (not isinstance(entry, dict) or "max" not in entry):
            await query.answer(
                tr("alerts.maximum_not_set", "Maximum not set"), show_alert=True
            )
            return
        updated = dict(entry)
        key = "min" if command == "clear_min" else "max"
        updated.pop(key, None)
        if "per_resource" in updated and not updated["per_resource"]:
            updated.pop("per_resource")
        _edit_global_cap(context, config, db, resource, updated)
        action = "Minimum" if command == "clear_min" else "Maximum"
        highlight = tr(
            "highlights.minimum_cleared"
            if command == "clear_min"
            else "highlights.maximum_cleared",
            "<i>Minimum removed.</i>"
            if command == "clear_min"
            else "<i>Maximum removed.</i>",
        )
        await _render_resource_cap_detail(context, state, db, resource, query=query, highlight=highlight)
        return

    if command == "ratio":
        if not resource:
            await query.answer(
                tr("alerts.select_first", "Select a resource first"), show_alert=True
            )
            return
        if len(params) < 2:
            await query.answer()
            return
        action = params[1]
        if action == "add":
            header = tr(
                "inputs.ratio_add_header",
                "Enter the base resource and ratio (e.g. <code>steel 1.5</code>):",
            )
            state["stage"] = "detail"
            state["input_header"] = header
            state["input_back_callback"] = "admin:resource_caps:detail"
            state["input_cancel_callback"] = "admin:panel:back"
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "resource_caps_ratio_add",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "select" and len(params) > 2:
            namespace = f"admin:resource_caps:ratio:{resource}"
            token = params[2]
            base_resource = _resolve_keyboard_token(context, namespace, token)
            if not base_resource:
                await query.answer(
                    tr("alerts.ratio_not_available", "Ratio not available"),
                    show_alert=True,
                )
                return
            state["stage"] = "ratio"
            state["ratio_base"] = base_resource
            await _render_resource_cap_ratio(context, state, db, resource, base_resource, query=query)
            return
        if action == "back":
            state["stage"] = "detail"
            state.pop("ratio_base", None)
            await _render_resource_cap_detail(context, state, db, resource, query=query)
            return
        if action == "remove":
            base_resource = state.get("ratio_base")
            if not base_resource:
                await query.answer(
                    tr("alerts.ratio_select_first", "Select a ratio first"),
                    show_alert=True,
                )
                return
            caps = db.get_resource_caps()
            entry = caps.get(resource)
            if not isinstance(entry, dict):
                await query.answer(
                    tr("alerts.ratio_not_found", "Ratio not found"), show_alert=True
                )
                return
            ratios = dict(entry.get("per_resource", {}))
            if base_resource not in ratios:
                await query.answer(
                    tr("alerts.ratio_not_found", "Ratio not found"), show_alert=True
                )
                return
            ratios.pop(base_resource, None)
            updated = dict(entry)
            if ratios:
                updated["per_resource"] = ratios
            else:
                updated.pop("per_resource", None)
            _edit_global_cap(context, config, db, resource, updated)
            state["stage"] = "detail"
            state.pop("ratio_base", None)
            highlight = (
                tr(
                    "highlights.ratio_removed",
                    "<i>Ratio for {base} removed.</i>",
                    base=escape(
                        format_resource_label(
                            base_resource, emoji_map, translator=translate
                        )
                    ),
                )
            )
            await _render_resource_cap_detail(context, state, db, resource, query=query, highlight=highlight)
            return
        if action == "edit":
            base_resource = state.get("ratio_base")
            if not base_resource:
                await query.answer(
                    tr("alerts.ratio_select_first", "Select a ratio first"),
                    show_alert=True,
                )
                return
            label = format_resource_label(resource, emoji_map, translator=translate)
            base_label = format_resource_label(
                base_resource, emoji_map, translator=translate
            )
            header = tr(
                "inputs.ratio_edit_header",
                "Enter a new ratio for <b>{target}</b> per <b>{base}</b>:",
                target=escape(label),
                base=escape(base_label),
            )
            state["stage"] = "ratio"
            state["input_header"] = header
            state["input_back_callback"] = "admin:resource_caps:ratio:back"
            state["input_cancel_callback"] = "admin:panel:back"
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "resource_caps_ratio_update",
                    "input_type": "float",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        await query.answer()
        return

    await query.answer()


async def _apply_resource_cap_add(
    context, config: BotConfig, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    raw_name = value_text.strip().lower()
    normalized = re.sub(r"[^a-z0-9_\s-]", "", raw_name)
    normalized = normalized.replace("-", " ")
    normalized = re.sub(r"\s+", "_", normalized).strip("_")
    if not normalized:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_resource_caps",
                    "inputs.invalid_resource_name",
                    default=(
                        "Please provide a resource name using letters, numbers, "
                        "or underscores."
                    ),
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate(
                "admin_resource_caps",
                "inputs.add_header",
                default=(
                    "Enter the resource name to configure caps for:\n"
                    "Use lowercase words separated by spaces or underscores."
                ),
            ),
        )
        return

    emoji_map = _resource_emojis(context)
    existing = db.get_resource_caps()
    if normalized in existing:
        _clear_awaiting_input(context)
        state["resource"] = normalized
        state["stage"] = "detail"
        highlight = translate(
            "admin_resource_caps",
            "highlights.cap_exists",
            default="<i>{label} already exists.</i>",
            label=escape(
                format_resource_label(normalized, emoji_map, translator=translate)
            ),
        )
        await _render_resource_cap_detail(context, state, db, normalized, highlight=highlight)
        return

    _edit_global_cap(context, config, db, normalized, {})
    _clear_awaiting_input(context)
    state["resource"] = normalized
    state["stage"] = "detail"
    highlight = translate(
        "admin_resource_caps",
        "highlights.cap_created",
        default="<i>{label} cap created.</i>",
        label=escape(
            format_resource_label(normalized, emoji_map, translator=translate)
        ),
    )
    await _render_resource_cap_detail(context, state, db, normalized, highlight=highlight)


async def _apply_resource_cap_bound(
    context,
    config: BotConfig,
    db: Database,
    value: int,
    field: str,
    user_message=None,
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    resource = state.get("resource")
    if not resource:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_resource_caps",
                    "alerts.selection_invalid",
                    default=(
                        "Resource selection is no longer valid. Please reopen the admin panel."
                    ),
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    caps = db.get_resource_caps()
    entry = caps.get(resource)
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated[field] = int(value)
    _edit_global_cap(context, config, db, resource, updated)
    _clear_awaiting_input(context)
    value_display = escape(str(int(value)))
    highlight = translate(
        "admin_resource_caps",
        "highlights.minimum_set" if field == "min" else "highlights.maximum_set",
        default=(
            "<i>Minimum set to <code>{value}</code>.</i>"
            if field == "min"
            else "<i>Maximum set to <code>{value}</code>.</i>"
        ),
        value=value_display,
    )
    await _render_resource_cap_detail(context, state, db, resource, highlight=highlight)


async def _apply_resource_cap_ratio_add(
    context, config: BotConfig, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    resource = state.get("resource")
    if not resource:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "alerts.selection_invalid",
                    "Resource selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    tokens = [segment for segment in re.split(r"[\s,]+", value_text.strip()) if segment]
    if len(tokens) != 2:
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "ratio.instructions",
                    "Please provide a base resource and ratio, e.g. <code>steel 1.5</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                tr("ratio.input_prompt", "Enter the ratio"),
            ),
        )
        return

    base_token = re.sub(r"[^a-z0-9_\s-]", "", tokens[0].lower())
    base_token = base_token.replace("-", " ")
    base_token = re.sub(r"\s+", "_", base_token).strip("_")
    if not base_token:
        if user_message is not None:
            await user_message.reply_text(
                tr("ratio.base_required", "Please specify a valid base resource name."),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                tr("ratio.input_prompt", "Enter the ratio"),
            ),
        )
        return

    ratio_text = tokens[1].replace(",", ".")
    try:
        ratio_value = float(ratio_text)
    except ValueError:
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "ratio.number_required",
                    "Ratio must be a number, e.g. <code>1.25</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                tr("ratio.input_prompt", "Enter the ratio"),
            ),
        )
        return

    caps = db.get_resource_caps()
    entry = caps.get(resource)
    ratios = dict(entry.get("per_resource", {})) if isinstance(entry, dict) else {}
    try:
        ratio_value = finite_cap_ratio(ratio_value)
    except ResourceCapValueError:
        await _cap_input_error(context, state, translate, user_message)
        return
    ratios[base_token] = ratio_value
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated["per_resource"] = ratios
    try:
        _edit_global_cap(context, config, db, resource, updated)
    except ResourceCapValueError:
        await _cap_input_error(context, state, translate, user_message)
        return
    _clear_awaiting_input(context)
    emoji_map = _resource_emojis(context)
    highlight = tr(
        "highlights.ratio_set",
        "<i>Ratio for {base} set to <code>{value}</code>.</i>",
        base=escape(format_resource_label(base_token, emoji_map, translator=translate)),
        value=escape(_format_ratio_value(ratio_value)),
    )
    state["stage"] = "detail"
    state["ratio_base"] = base_token
    await _render_resource_cap_detail(context, state, db, resource, highlight=highlight)


async def _apply_resource_cap_ratio_update(
    context, config: BotConfig, db: Database, value: float, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    resource = state.get("resource")
    base_resource = state.get("ratio_base")
    if not resource or not base_resource:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "alerts.ratio_selection_invalid",
                    "Ratio selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    caps = db.get_resource_caps()
    entry = caps.get(resource)
    ratios = dict(entry.get("per_resource", {})) if isinstance(entry, dict) else {}
    try:
        value = finite_cap_ratio(value)
    except ResourceCapValueError:
        await _cap_input_error(context, state, translate, user_message)
        return
    ratios[base_resource] = value
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated["per_resource"] = ratios
    try:
        _edit_global_cap(context, config, db, resource, updated)
    except ResourceCapValueError:
        await _cap_input_error(context, state, translate, user_message)
        return
    _clear_awaiting_input(context)
    highlight = tr(
        "highlights.ratio_updated",
        "<i>Ratio updated to <code>{value}</code>.</i>",
        value=escape(_format_ratio_value(value)),
    )
    await _render_resource_cap_ratio(context, state, db, resource, base_resource, highlight=highlight)


async def _apply_modifier_update(
    context, config: BotConfig, db: Database, value: float | str, user_message=None
) -> None:
    state = _admin_state(context)
    country = state.get("country")
    modifier = state.get("modifier")
    translate = _admin_translator(context)
    canonical_modifier = (
        _canonical_modifier_key(modifier) if isinstance(modifier, str) else None
    )
    if not country or canonical_modifier not in SUPPORTED_MODIFIER_KEYS:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_modifiers",
                    "selection_invalid",
                    default="Modifier selection is no longer valid. Please try again.",
                )
            )
        _clear_admin_state(context)
        return

    if canonical_modifier in PURCHASE_MODIFIER_KEYS:
        try:
            value = pricing_number(value)
        except InvalidPrice:
            if user_message is not None:
                await user_message.reply_text(translate(
                    "admin_modifiers", "invalid_price_factor",
                    default="Construction multipliers must be finite and nonnegative. Zero allows free construction.",
                ))
            return
    else:
        value = float(value)

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        modifiers = country_data.setdefault("modifiers", {})
        modifiers[canonical_modifier] = value

    db.update(mutator)
    message_context = state.get("message_context")
    value_display = f"{value:g}"
    text = translate(
        "admin_modifiers",
        "update_confirmation",
        default="Modifier <b>{modifier}</b> for <b>{country}</b> set to <b>{value}</b>.",
        modifier=escape(canonical_modifier),
        country=escape(campaign_text(str(country), translate)),
        value=escape(value_display),
    )
    _clear_admin_state(context)
    if message_context:
        await context.bot.edit_message_text(
            text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
    elif user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML)
