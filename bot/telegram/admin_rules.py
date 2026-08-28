"""Admin rules, modifiers, resource caps, and passive-effect workflows."""
from __future__ import annotations

from html import escape
import re
from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig, parse_passive_effects, passive_effects_to_dict
from ..database import Database
from ..i18n import Translator
from ..keyboards import admin_panel_keyboard
from ..utils import build_country, enforce_caps, format_resource_label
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
from .common import (
    _normalise_condition_key,
    _paginate,
    _runtime_resource_caps,
    _set_awaiting_input,
)
from .runtime_cache import _refresh_resource_caps_cache


ADMIN_RULES_OVERVIEW_TITLE = "<b>Global rules</b>"


ADMIN_RULES_NO_RULES = "No rules configured."


ADMIN_RULES_SELECT_PROMPT = "Select a rule to toggle it or edit its modifiers."


ADMIN_RULES_STATUS_ENABLED = "Enabled"


ADMIN_RULES_STATUS_DISABLED = "Disabled"


ADMIN_RULES_STATUS_ENABLED_SUMMARY = ADMIN_RULES_STATUS_ENABLED.lower()


ADMIN_RULES_STATUS_DISABLED_SUMMARY = ADMIN_RULES_STATUS_DISABLED.lower()


ADMIN_RULES_NO_MODIFIERS = "No modifiers configured."


ADMIN_RULES_NO_MODIFIERS_SUMMARY = "no modifiers"


ADMIN_RULES_TOGGLE_ENABLE = "✅ Enable rule"


ADMIN_RULES_TOGGLE_DISABLE = "❌ Disable rule"


ADMIN_RULES_NO_MODIFIERS_AVAILABLE = "No modifiers available"


ADMIN_RULES_BACK_TO_LIST = "⬅️ Rule list"


MODIFIER_LABELS = {
    "factory_production": {"label": "Factory production"},
    "military_factory_production": {"label": "Military factory production"},
    "shipyard_production": {"label": "Shipyard production"},
    "division_cap_multiplier": {"label": "Division cap multiplier"},
    "ship_cap_multiplier": {"label": "Ship cap multiplier"},
    "factory_cost_multiplier": {"label": "Factory cost multiplier"},
    "military_factory_cost_multiplier": {
        "label": "Military factory cost multiplier",
    },
    "shipyard_cost_multiplier": {
        "label": "Shipyard cost multiplier",
    },
}


MODIFIER_ALIASES = {"income_multiplier": "factory_production"}


def _canonical_modifier_key(modifier_key: str) -> str:
    return MODIFIER_ALIASES.get(modifier_key, modifier_key)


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


RULE_DEFINITIONS = {
    "double_money_on_full_happiness": {
        "label": "Double money on full happiness",
        "modifiers": {
            "multiplier": {
                "type": "float",
                "label": "Money multiplier",
                "min": 1.0,
            },
            "happiness_threshold": {
                "type": "int",
                "label": "Happiness threshold",
                "min": 0,
                "max": 100,
            },
        },
    },
    "broadcast_standard_trades": {
        "label": "Broadcast standard trades",
        "modifiers": {},
    },
}


def _parse_passive_effect_map(
    text: str,
    *,
    value_type: str = "int",
) -> Optional[Dict[str, float | int]]:
    stripped = text.strip()
    if not stripped:
        return {}
    if stripped.lower() in {"none", "clear", "empty"}:
        return {}
    tokens = [segment.strip() for segment in re.split(r"[,\n]+", stripped) if segment.strip()]
    if not tokens:
        return {}
    parsed: Dict[str, float | int] = {}
    for token in tokens:
        if ":" not in token:
            return None
        name_part, value_part = token.split(":", 1)
        name_token = _normalise_condition_key(name_part)
        if not name_token:
            return None
        value_str = value_part.strip().replace(",", ".")
        try:
            if value_type == "float":
                value = float(value_str)
            else:
                value = int(float(value_str))
        except ValueError:
            return None
        parsed[name_token] = value
    return parsed


def _parse_passive_effect_countries(value: Any) -> Optional[List[str]]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.lower() in {"all", "none", "clear", "empty"}:
            return []
        entries = [segment.strip() for segment in re.split(r"[,\n]+", stripped)]
    elif isinstance(value, (list, tuple, set)):
        entries = list(value)
    else:
        entries = [value]
    normalized: List[str] = []
    seen: set[str] = set()
    for entry in entries:
        if entry is None:
            continue
        name = str(entry).strip()
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(name)
    return normalized


def _passive_effect_countries_text(
    effect: Mapping[str, Any],
    translate: Translator,
) -> str:
    countries = _parse_passive_effect_countries(effect.get("countries")) or []
    if countries:
        return ", ".join(countries)
    return (
        translate(
            "admin_passive_effects",
            "countries_all",
            default="all",
        )
        or "all"
    )


def _passive_effect_countries_summary(
    effect: Mapping[str, Any],
    translate: Translator,
) -> str:
    countries_text = _passive_effect_countries_text(effect, translate)
    return (
        translate(
            "admin_passive_effects",
            "summary_countries",
            default="Countries: {countries}",
            countries=escape(countries_text),
        )
        or f"Countries: {escape(countries_text)}"
    )


def _apply_caps_to_all_countries(db: Database, caps: Mapping[str, Any]) -> None:
    if not caps:
        return

    def mutator(data: Dict[str, Any]) -> None:
        for name, info in data.get("countries", {}).items():
            payload = dict(info)
            payload.setdefault("name", name)
            country = build_country(payload)
            enforce_caps(country, caps)
            info.setdefault("resources", {})
            info["resources"].update(country.resources)

    db.update(mutator)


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
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "list_add_button",
                    default="➕ Add cap",
                ),
                callback_data="admin:resource_caps:add",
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
            base_label = format_resource_label(str(base), emoji_map)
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
            )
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


def _coerce_passive_effect_int(effect: Mapping[str, Any], key: str, default: int) -> int:
    try:
        value = int(effect.get(key, default))
    except (TypeError, ValueError):
        return default
    return value


def _passive_effect_scope_label(scope: str, translate: Translator) -> str:
    scope_normalized = (scope or "").strip().lower()
    if scope_normalized == "global":
        return translate(
            "admin_passive_effects",
            "scope_global",
            default="Global",
        ) or "Global"
    return translate(
        "admin_passive_effects",
        "scope_country",
        default="Country",
    ) or "Country"


def _passive_effect_status_label(enabled: bool, translate: Translator) -> str:
    return (
        translate(
            "admin_passive_effects",
            "status_enabled" if enabled else "status_disabled",
            default="Enabled" if enabled else "Disabled",
        )
        or ("Enabled" if enabled else "Disabled")
    )


def _passive_effect_schedule_text(effect: Mapping[str, Any], translate: Translator) -> str:
    interval = max(1, _coerce_passive_effect_int(effect, "interval", 1))
    start_move = max(1, _coerce_passive_effect_int(effect, "start_move", 1))
    end_move_raw = effect.get("end_move")
    end_move: Optional[int]
    try:
        end_move = int(end_move_raw) if end_move_raw is not None else None
    except (TypeError, ValueError):
        end_move = None
    if end_move is not None and end_move < start_move:
        end_move = None
    if end_move is None:
        return (
            translate(
                "admin_passive_effects",
                "schedule_open",
                default="every {interval} move(s), from {start}",
                interval=interval,
                start=start_move,
            )
            or f"every {interval} move(s), from {start_move}"
        )
    return (
        translate(
            "admin_passive_effects",
            "schedule_range",
            default="every {interval} move(s), from {start} to {end}",
            interval=interval,
            start=start_move,
            end=end_move,
        )
        or f"every {interval} move(s), from {start_move} to {end_move}"
    )


def _passive_effect_changes_summary(
    effect: Mapping[str, Any],
    translate: Translator,
    resource_emojis: Optional[Dict[str, str]] = None,
) -> str:
    resource_changes = (
        effect.get("resource_changes") if isinstance(effect.get("resource_changes"), Mapping) else {}
    )
    global_changes = (
        effect.get("global_changes") if isinstance(effect.get("global_changes"), Mapping) else {}
    )
    per_resource = (
        effect.get("per_resource") if isinstance(effect.get("per_resource"), Mapping) else {}
    )
    per_building = (
        effect.get("per_building") if isinstance(effect.get("per_building"), Mapping) else {}
    )
    parts: List[str] = []
    for resource, delta in resource_changes.items():
        label = format_resource_label(resource, resource_emojis, translator=translate)
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"{label} {prefix}{int(delta)}")
    for name, delta in global_changes.items():
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"🌐 {name} {prefix}{int(delta)}")
    if per_resource:
        for resource, ratio in per_resource.items():
            label = format_resource_label(resource, resource_emojis, translator=translate)
            parts.append(f"{label} ×{_format_ratio_value(ratio)}")
    if per_building:
        for resource, ratio in per_building.items():
            label = format_resource_label(resource, resource_emojis, translator=translate)
            parts.append(f"{label} ×{_format_ratio_value(ratio)}")
    if not parts:
        return translate(
            "admin_passive_effects",
            "summary_no_changes",
            default="no changes",
        ) or "no changes"
    return ", ".join(parts)


def _passive_effects_overview(
    translate: Translator,
    effects: List[Dict[str, Any]],
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    highlight: Optional[Tuple[str, str]] = None,
) -> str:
    title = translate(
        "admin_passive_effects",
        "overview_title",
        default="<b>Passive effects</b>",
    )
    lines = [title or "<b>Passive effects</b>"]
    if highlight is not None:
        effect_id, message = highlight
        lines.append(f"<i>{escape(effect_id)}</i> {escape(message)}.")
        lines.append("")
    if effects:
        for entry in sorted(effects, key=lambda item: str(item.get("id", ""))):
            effect_id = str(entry.get("id", "")).strip()
            if not effect_id:
                continue
            enabled = bool(entry.get("enabled", True))
            scope_label = _passive_effect_scope_label(str(entry.get("scope", "country")), translate)
            status_label = _passive_effect_status_label(enabled, translate).lower()
            schedule = _passive_effect_schedule_text(entry, translate)
            changes = _passive_effect_changes_summary(entry, translate, resource_emojis)
            summary_parts = [escape(changes)]
            if str(entry.get("scope", "country")).strip().lower() == "country":
                summary_parts.append(_passive_effect_countries_summary(entry, translate))
            summary = "; ".join(summary_parts)
            lines.append(
                (
                    f"• <b>{escape(effect_id)}</b>: {escape(status_label)}, "
                    f"{escape(scope_label.lower())}, {escape(schedule)} ({summary})"
                )
            )
    else:
        empty = translate(
            "admin_passive_effects",
            "no_effects",
            default="No passive effects configured.",
        )
        lines.append(empty or "No passive effects configured.")
    lines.append("")
    prompt = translate(
        "admin_passive_effects",
        "select_prompt",
        default="Select a passive effect to toggle or edit it.",
    )
    lines.append(prompt or "Select a passive effect to toggle or edit it.")
    return "\n".join(lines)


def _build_passive_effects_keyboard(
    context,
    effects: List[Dict[str, Any]],
    translate: Translator,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = "admin:passive_effects"
    _reset_keyboard_tokens(state, namespace)
    has_effects = False
    for entry in sorted(effects, key=lambda item: str(item.get("id", ""))):
        effect_id = str(entry.get("id", "")).strip()
        if not effect_id:
            continue
        has_effects = True
        enabled = bool(entry.get("enabled", True))
        prefix = "✅" if enabled else "❌"
        token = _register_keyboard_token(state, namespace, effect_id, prefix="p")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {effect_id}",
                    callback_data=f"admin:passive_effects:select:{token}",
                )
            ]
        )
    if not has_effects:
        empty_label = translate(
            "admin_passive_effects",
            "no_effects",
            default="No passive effects configured.",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=empty_label or "No passive effects configured.",
                    callback_data="admin:noop",
                )
            ]
        )
    back_label = translate("general", "back", default="⬅️ Back") or "⬅️ Back"
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


def _passive_effect_detail_text(
    effect: Mapping[str, Any],
    translate: Translator,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    highlight: Optional[str] = None,
) -> str:
    effect_id = str(effect.get("id", "")).strip()
    lines = [f"<b>{escape(effect_id)}</b>"]
    if highlight:
        lines.append(highlight)
        lines.append("")
    enabled = bool(effect.get("enabled", True))
    scope_label = _passive_effect_scope_label(str(effect.get("scope", "country")), translate)
    status_label = _passive_effect_status_label(enabled, translate)
    interval = max(1, _coerce_passive_effect_int(effect, "interval", 1))
    start_move = max(1, _coerce_passive_effect_int(effect, "start_move", 1))
    end_move_raw = effect.get("end_move")
    try:
        end_move = int(end_move_raw) if end_move_raw is not None else None
    except (TypeError, ValueError):
        end_move = None
    if end_move is not None and end_move < start_move:
        end_move = None
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_status",
            default="Status: <b>{status}</b>.",
            status=escape(status_label),
        )
    )
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_scope",
            default="Scope: <b>{scope}</b>.",
            scope=escape(scope_label),
        )
    )
    countries_text = _passive_effect_countries_text(effect, translate)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_countries",
            default="Countries: <b>{countries}</b>.",
            countries=escape(countries_text),
        )
    )
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_interval",
            default="Interval: every <b>{interval}</b> move(s).",
            interval=interval,
        )
    )
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_start",
            default="Starts at move <b>{start}</b>.",
            start=start_move,
        )
    )
    if end_move is None:
        lines.append(
            translate(
                "admin_passive_effects",
                "detail_end_open",
                default="Ends: <i>no end move</i>.",
            )
        )
    else:
        lines.append(
            translate(
                "admin_passive_effects",
                "detail_end",
                default="Ends at move <b>{end}</b>.",
                end=end_move,
            )
        )
    empty_label = translate(
        "admin_passive_effects",
        "detail_none",
        default="• <i>none</i>",
    ) or "• <i>none</i>"
    resource_changes = (
        effect.get("resource_changes") if isinstance(effect.get("resource_changes"), Mapping) else {}
    )
    global_changes = (
        effect.get("global_changes") if isinstance(effect.get("global_changes"), Mapping) else {}
    )
    per_resource = (
        effect.get("per_resource") if isinstance(effect.get("per_resource"), Mapping) else {}
    )
    per_building = (
        effect.get("per_building") if isinstance(effect.get("per_building"), Mapping) else {}
    )
    lines.append("")
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_resource_changes_heading",
            default="<b>Resource changes</b>:",
        )
    )
    if resource_changes:
        for resource, delta in sorted(resource_changes.items()):
            label = format_resource_label(resource, resource_emojis, translator=translate)
            prefix = "+" if int(delta) >= 0 else ""
            lines.append(
                f"• {escape(label)}: <code>{escape(f'{prefix}{int(delta)}')}</code>"
            )
    else:
        lines.append(empty_label)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_global_changes_heading",
            default="<b>Global changes</b>:",
        )
    )
    if global_changes:
        for variable, delta in sorted(global_changes.items()):
            prefix = "+" if int(delta) >= 0 else ""
            lines.append(
                f"• 🌐 {escape(str(variable))}: <code>{escape(f'{prefix}{int(delta)}')}</code>"
            )
    else:
        lines.append(empty_label)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_per_resource_heading",
            default="<b>Per resource ratios</b>:",
        )
    )
    if per_resource:
        for resource, ratio in sorted(per_resource.items()):
            label = format_resource_label(resource, resource_emojis, translator=translate)
            ratio_value = _format_ratio_value(ratio)
            lines.append(
                f"• {escape(label)} × <code>{escape(ratio_value)}</code>"
            )
    else:
        lines.append(empty_label)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_per_building_heading",
            default="<b>Per building ratios</b>:",
        )
    )
    if per_building:
        for resource, ratio in sorted(per_building.items()):
            label = format_resource_label(resource, resource_emojis, translator=translate)
            ratio_value = _format_ratio_value(ratio)
            lines.append(
                f"• {escape(label)} × <code>{escape(ratio_value)}</code>"
            )
    else:
        lines.append(empty_label)
    return "\n".join(lines)


def _build_passive_effect_detail_keyboard(
    translate: Translator,
    effect_id: str,
    effect: Mapping[str, Any],
) -> InlineKeyboardMarkup:
    enabled = bool(effect.get("enabled", True))
    toggle_label = translate(
        "admin_passive_effects",
        "toggle_disable" if enabled else "toggle_enable",
        default="❌ Disable effect" if enabled else "✅ Enable effect",
    )
    scope_label = translate(
        "admin_passive_effects",
        "edit_scope",
        default="🌐 Toggle scope",
    )
    countries_label = translate(
        "admin_passive_effects",
        "edit_countries",
        default="🌍 Edit countries",
    )
    interval_label = translate(
        "admin_passive_effects",
        "edit_interval",
        default="⏱️ Edit interval",
    )
    start_label = translate(
        "admin_passive_effects",
        "edit_start_move",
        default="🚩 Edit start move",
    )
    end_label = translate(
        "admin_passive_effects",
        "edit_end_move",
        default="🏁 Edit end move",
    )
    clear_end_label = translate(
        "admin_passive_effects",
        "clear_end_move",
        default="🧹 Clear end move",
    )
    resource_changes_label = translate(
        "admin_passive_effects",
        "edit_resource_changes",
        default="✏️ Edit resource changes",
    )
    global_changes_label = translate(
        "admin_passive_effects",
        "edit_global_changes",
        default="✏️ Edit global changes",
    )
    per_resource_label = translate(
        "admin_passive_effects",
        "edit_per_resource",
        default="✏️ Edit per-resource ratios",
    )
    per_building_label = translate(
        "admin_passive_effects",
        "edit_per_building",
        default="✏️ Edit per-building ratios",
    )
    back_label = translate(
        "admin_passive_effects",
        "back_to_list",
        default="⬅️ Effect list",
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=toggle_label or ("❌ Disable effect" if enabled else "✅ Enable effect"),
                    callback_data=f"admin:passive_effects:toggle:{effect_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=scope_label or "🌐 Toggle scope",
                    callback_data="admin:passive_effects:edit:scope",
                )
            ],
            [
                InlineKeyboardButton(
                    text=countries_label or "🌍 Edit countries",
                    callback_data="admin:passive_effects:edit:countries",
                )
            ],
            [
                InlineKeyboardButton(
                    text=interval_label or "⏱️ Edit interval",
                    callback_data="admin:passive_effects:edit:interval",
                ),
                InlineKeyboardButton(
                    text=start_label or "🚩 Edit start move",
                    callback_data="admin:passive_effects:edit:start_move",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=end_label or "🏁 Edit end move",
                    callback_data="admin:passive_effects:edit:end_move",
                ),
                InlineKeyboardButton(
                    text=clear_end_label or "🧹 Clear end move",
                    callback_data="admin:passive_effects:clear:end_move",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=resource_changes_label or "✏️ Edit resource changes",
                    callback_data="admin:passive_effects:edit:resource_changes",
                )
            ],
            [
                InlineKeyboardButton(
                    text=global_changes_label or "✏️ Edit global changes",
                    callback_data="admin:passive_effects:edit:global_changes",
                )
            ],
            [
                InlineKeyboardButton(
                    text=per_resource_label or "✏️ Edit per-resource ratios",
                    callback_data="admin:passive_effects:edit:per_resource",
                )
            ],
            [
                InlineKeyboardButton(
                    text=per_building_label or "✏️ Edit per-building ratios",
                    callback_data="admin:passive_effects:edit:per_building",
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label or "⬅️ Effect list",
                    callback_data="admin:passive_effects:back",
                )
            ],
        ]
    )


def _resolve_passive_effects_snapshot(
    snapshot: Mapping[str, Any],
    config: BotConfig,
) -> List[Dict[str, Any]]:
    raw_effects = snapshot.get("passive_effects")
    if isinstance(raw_effects, list) and raw_effects:
        return list(raw_effects)
    if config.passive_effects:
        return passive_effects_to_dict(config.passive_effects)
    return []


async def _render_passive_effects_menu(
    context,
    state: Dict,
    config: BotConfig,
    db: Database,
    *,
    query=None,
    highlight: Optional[Tuple[str, str]] = None,
) -> None:
    snapshot = db.snapshot()
    effects = _resolve_passive_effects_snapshot(snapshot, config)
    translate = _admin_translator(context)
    resource_emojis = _resource_emojis(context)
    text = _passive_effects_overview(translate, effects, resource_emojis, highlight=highlight)
    keyboard = _build_passive_effects_keyboard(context, effects, translate)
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


async def _render_passive_effect_detail(
    context,
    state: Dict,
    config: BotConfig,
    db: Database,
    effect_id: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    snapshot = db.snapshot()
    effects = _resolve_passive_effects_snapshot(snapshot, config)
    effect_entry = next(
        (entry for entry in effects if str(entry.get("id", "")).strip() == effect_id),
        None,
    )
    translate = _admin_translator(context)
    if not isinstance(effect_entry, dict):
        message = translate(
            "admin_passive_effects",
            "effect_missing_highlight",
            default="is no longer available",
        )
        await _render_passive_effects_menu(
            context,
            state,
            config,
            db,
            query=query,
            highlight=(effect_id, message),
        )
        return
    resource_emojis = _resource_emojis(context)
    text = _passive_effect_detail_text(
        effect_entry,
        translate,
        resource_emojis,
        highlight=highlight,
    )
    keyboard = _build_passive_effect_detail_keyboard(translate, effect_id, effect_entry)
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


def _rule_metadata(rule_name: str) -> Dict[str, Any]:
    return RULE_DEFINITIONS.get(rule_name, {})


def _rule_label(rule_name: str) -> str:
    meta = _rule_metadata(rule_name)
    label = meta.get("label") if isinstance(meta, dict) else None
    if isinstance(label, str) and label:
        return label
    normalized = rule_name.replace("_", " ").strip()
    return normalized.title() if normalized else rule_name


def _rule_modifier_metadata(rule_name: str, modifier: str) -> Dict[str, Any]:
    meta = _rule_metadata(rule_name)
    modifiers = meta.get("modifiers") if isinstance(meta, dict) else None
    if isinstance(modifiers, dict):
        entry = modifiers.get(modifier)
        if isinstance(entry, dict):
            return entry
    return {}


def _rule_modifier_label(rule_name: str, modifier: str) -> str:
    meta = _rule_modifier_metadata(rule_name, modifier)
    label = meta.get("label") if isinstance(meta, dict) else None
    if isinstance(label, str) and label:
        return label
    normalized = modifier.replace("_", " ").strip()
    return normalized.title() if normalized else modifier


def _summarise_no_modifiers(text: str) -> str:
    summary = (text or "").strip()
    if not summary:
        return ADMIN_RULES_NO_MODIFIERS_SUMMARY
    summary = summary.rstrip(".!").strip()
    lower_summary = summary.lower()
    for suffix in (" configured",):
        if lower_summary.endswith(suffix):
            summary = summary[: -len(suffix)].strip()
            break
    if not summary:
        return ADMIN_RULES_NO_MODIFIERS_SUMMARY
    lowered = summary[:1].lower() + summary[1:]
    return lowered


def _rules_overview(
    translate: Translator,
    rules: Dict[str, Any],
    *,
    highlight: Optional[Tuple[str, str]] = None,
) -> str:
    title = translate("admin_rules", "overview_title", default=ADMIN_RULES_OVERVIEW_TITLE)
    lines = [title or ADMIN_RULES_OVERVIEW_TITLE]
    if highlight is not None:
        rule_name, message = highlight
        lines.append(
            f"<i>{escape(_rule_label(rule_name))}</i> {escape(message)}."
        )
        lines.append("")

    if rules:
        enabled_label = translate(
            "admin_rules", "status_enabled", default=ADMIN_RULES_STATUS_ENABLED
        )
        disabled_label = translate(
            "admin_rules", "status_disabled", default=ADMIN_RULES_STATUS_DISABLED
        )
        no_modifiers_label = translate(
            "admin_rules", "no_modifiers", default=ADMIN_RULES_NO_MODIFIERS
        )
        no_modifiers_summary = _summarise_no_modifiers(no_modifiers_label)
        for name in sorted(rules.keys()):
            info = rules.get(name)
            if not isinstance(info, dict):
                continue
            status = "enabled" if bool(info.get("enabled", False)) else "disabled"
            modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
            if modifiers:
                modifier_parts = []
                for key in sorted(modifiers.keys()):
                    value = modifiers[key]
                    modifier_parts.append(
                        f"{escape(key)}={escape(_format_global_variable_value(value))}"
                    )
                modifiers_text = ", ".join(modifier_parts)
            else:
                modifiers_text = no_modifiers_summary or ADMIN_RULES_NO_MODIFIERS_SUMMARY
            status_label = enabled_label if status == "enabled" else disabled_label
            if status_label:
                status_text = status_label.strip().lower()
            else:
                status_text = (
                    ADMIN_RULES_STATUS_ENABLED_SUMMARY
                    if status == "enabled"
                    else ADMIN_RULES_STATUS_DISABLED_SUMMARY
                )
            lines.append(
                f"• <b>{escape(_rule_label(name))}</b>: {status_text} ({modifiers_text})"
            )
    else:
        no_rules = translate("admin_rules", "no_rules", default=ADMIN_RULES_NO_RULES)
        lines.append(no_rules or ADMIN_RULES_NO_RULES)

    lines.append("")
    prompt = translate("admin_rules", "select_prompt", default=ADMIN_RULES_SELECT_PROMPT)
    lines.append(prompt or ADMIN_RULES_SELECT_PROMPT)
    return "\n".join(lines)


def _build_rules_keyboard(
    context, rules: Dict[str, Any], translate: Translator
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = "admin:rules"
    _reset_keyboard_tokens(state, namespace)
    has_rules = False
    for name in sorted(rules.keys()):
        info = rules.get(name)
        if not isinstance(info, dict):
            continue
        has_rules = True
        enabled = bool(info.get("enabled", False))
        prefix = "✅" if enabled else "❌"
        token = _register_keyboard_token(state, namespace, name, prefix="r")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {_rule_label(name)}",
                    callback_data=f"admin:rules:select:{token}",
                )
            ]
        )
    if not has_rules:
        no_rules = translate("admin_rules", "no_rules", default=ADMIN_RULES_NO_RULES)
        rows.append(
            [
                InlineKeyboardButton(
                    text=no_rules or ADMIN_RULES_NO_RULES,
                    callback_data="admin:noop",
                )
            ]
        )
    back_label = translate("general", "back", default="⬅️ Back") or "⬅️ Back"
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


def _rule_detail_text(
    translate: Translator,
    rule_name: str,
    info: Dict[str, Any],
    *,
    highlight: Optional[str] = None,
) -> str:
    lines = [f"<b>{escape(_rule_label(rule_name))}</b>"]
    if highlight:
        lines.append(highlight)
        lines.append("")
    enabled = bool(info.get("enabled", False))
    status_label = translate(
        "admin_rules",
        "status_enabled" if enabled else "status_disabled",
        default=ADMIN_RULES_STATUS_ENABLED if enabled else ADMIN_RULES_STATUS_DISABLED,
    )
    default_status = ADMIN_RULES_STATUS_ENABLED if enabled else ADMIN_RULES_STATUS_DISABLED
    lines.append(f"Status: <b>{escape(status_label or default_status)}</b>.")
    modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
    if modifiers:
        lines.append("")
        lines.append("<b>Modifiers</b>:")
        for key in sorted(modifiers.keys()):
            value = modifiers[key]
            label = _rule_modifier_label(rule_name, key)
            lines.append(
                f"• <code>{escape(label)}</code>: <code>{escape(_format_global_variable_value(value))}</code>"
            )
    else:
        lines.append("")
        no_modifiers = translate(
            "admin_rules", "no_modifiers", default=ADMIN_RULES_NO_MODIFIERS
        )
        lines.append(no_modifiers or ADMIN_RULES_NO_MODIFIERS)
    lines.append("")
    lines.append("Use the buttons below to toggle the rule or edit its modifiers.")
    return "\n".join(lines)


def _build_rule_detail_keyboard(
    context,
    translate: Translator,
    rule_name: str,
    info: Dict[str, Any],
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    enabled = bool(info.get("enabled", False))
    toggle_label = translate(
        "admin_rules",
        "toggle_disable" if enabled else "toggle_enable",
        default=ADMIN_RULES_TOGGLE_DISABLE if enabled else ADMIN_RULES_TOGGLE_ENABLE,
    )
    default_toggle = ADMIN_RULES_TOGGLE_DISABLE if enabled else ADMIN_RULES_TOGGLE_ENABLE
    rows.append(
        [
            InlineKeyboardButton(
                text=toggle_label or default_toggle,
                callback_data=f"admin:rules:toggle:{rule_name}",
            )
        ]
    )
    modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
    namespace = f"admin:rules:modifier:{rule_name}"
    state = _admin_state(context)
    _reset_keyboard_tokens(state, namespace)
    if modifiers:
        for key in sorted(modifiers.keys()):
            token = _register_keyboard_token(state, namespace, key, prefix="m")
            label = _rule_modifier_label(rule_name, key)
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"✏️ {label}",
                        callback_data=f"admin:rules:modifier:{rule_name}:{token}",
                    )
                ]
            )
    else:
        empty_label = translate(
            "admin_rules", "no_modifiers_available", default=ADMIN_RULES_NO_MODIFIERS_AVAILABLE
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=empty_label or ADMIN_RULES_NO_MODIFIERS_AVAILABLE,
                    callback_data="admin:noop",
                )
            ]
        )
    back_label = translate(
        "admin_rules", "back_to_list", default=ADMIN_RULES_BACK_TO_LIST
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=back_label or ADMIN_RULES_BACK_TO_LIST,
                callback_data="admin:rules:back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _refresh_rules_cache(context, db: Database) -> None:
    from ..runtime_config import runtime_config

    if runtime_config(context) is None and context.application:
        snapshot = db.snapshot()
        context.application.bot_data["rules"] = dict(snapshot.get("rules", {}))


async def _render_rules_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[Tuple[str, str]] = None,
) -> None:
    snapshot = db.snapshot()
    rules = snapshot.get("rules", {}) if isinstance(snapshot.get("rules"), dict) else {}
    translate = _admin_translator(context)
    text = _rules_overview(translate, rules, highlight=highlight)
    keyboard = _build_rules_keyboard(context, rules, translate)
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


async def _render_rule_detail(
    context,
    state: Dict,
    db: Database,
    rule_name: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    snapshot = db.snapshot()
    info = snapshot.get("rules", {}).get(rule_name)
    translate = _admin_translator(context)
    if not isinstance(info, dict):
        message = translate(
            "admin_rules",
            "rule_missing_highlight",
            default="is no longer available",
        )
        await _render_rules_menu(
            context,
            state,
            db,
            query=query,
            highlight=(rule_name, message),
        )
        return
    text = _rule_detail_text(translate, rule_name, info, highlight=highlight)
    keyboard = _build_rule_detail_keyboard(context, translate, rule_name, info)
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


def _modifier_names(snapshot: Dict[str, Dict], country: str, config: BotConfig) -> List[str]:
    names = {_canonical_modifier_key(key) for key in config.default_modifiers.dict().keys()}
    modifiers = snapshot.get("countries", {}).get(country, {}).get("modifiers", {})
    names.update(_canonical_modifier_key(key) for key in modifiers.keys())
    return sorted(names)


def _modifier_label(
    modifier_key: str,
    translate: Optional[Translator] = None,
    *,
    include_emoji: bool = True,
) -> str:
    canonical = _canonical_modifier_key(modifier_key)
    meta = MODIFIER_LABELS.get(canonical, {})
    default_label = meta.get("label") or canonical.replace("_", " ").title()
    label = (
        translate("modifiers", canonical, default=default_label)
        if translate is not None
        else default_label
    )
    emoji = None
    if translate and include_emoji:
        translated = translate("modifier_emojis", canonical)
        if translated and translated != canonical:
            emoji = translated
    prefix = f"{emoji} " if emoji else ""
    return f"{prefix}{label}"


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
        manual_label = translator(
            "admin_modifiers",
            "keyboard_manual_entry",
            default="⌨️ Enter modifier key",
        )
        default_back_label = translator(
            "admin_modifiers",
            "keyboard_back",
            default=translator("general", "back", default="⬅️ Back"),
        )
    else:
        empty_label = "No modifiers"
        manual_label = "⌨️ Enter modifier key"
        default_back_label = "⬅️ Back"
    back_text = back_label or default_back_label
    if modifier_names:
        visible, total_pages, current_page = _paginate(modifier_names, page)
        for name in visible:
            value = _modifier_value(values, name)
            label = _modifier_label(name, translator)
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
    rows.append(
        [
            InlineKeyboardButton(
                text=manual_label, callback_data=f"{prefix}:manual"
            )
        ]
    )
    rows.append([InlineKeyboardButton(text=back_text, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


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
            names = _modifier_names(snapshot, country, config)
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
                    country=escape(str(country)),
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
        values = state.get("modifier_values", {})
        country = state.get("country")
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
                    country=escape(str(country)),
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
            if not modifier:
                await query.answer(
                    translate(
                        "admin_modifiers",
                        "modifier_unavailable",
                        default="Modifier not available.",
                    ),
                    show_alert=True,
                )
                return
            current_value = _modifier_value(
                values, modifier, config.default_modifiers.dict()
            )
            header = translate(
                "admin_modifiers",
                "input_header_value",
                default="Set the value for <b>{modifier}</b> in <b>{country}</b> (current: {current}).",
                modifier=escape(str(modifier)),
                country=escape(str(country)),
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
        if len(params) > 1 and params[1] == "manual":
            header = translate(
                "admin_modifiers",
                "input_header_manual",
                default="Type the modifier key to adjust for <b>{country}</b>.",
                country=escape(str(country)),
            )
            state.update(
                {
                    "stage": "manual",
                    "input_header": header,
                    "input_back_callback": "admin:modifiers:modifier:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "modifier_key",
                    "input_type": "string",
                    "error_message": translate(
                        "validation",
                        "modifier_key_required",
                        default="Please enter a modifier key.",
                    ),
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
                    country=escape(str(country)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        return

    if stage == "manual":
        header = state.get("input_header") or translate(
            "admin_modifiers",
            "input_header_manual_default",
            default="Enter the modifier key",
        )
        await _display_input_prompt(context, state, header, query=query)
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
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    state["flow"] = "resource_caps"
    emoji_map = _resource_emojis(context)

    if not params:
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query)
        return

    command = params[0]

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
        if not db.delete_resource_cap(resource):
            await query.answer(
                tr("alerts.already_removed", "Resource cap already removed"),
                show_alert=True,
            )
            await _render_resource_caps_menu(context, state, db, query=query)
            return
        _refresh_resource_caps_cache(context, db)
        caps_snapshot = _runtime_resource_caps(context, config, db)
        _apply_caps_to_all_countries(db, caps_snapshot)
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
        db.set_resource_cap(resource, updated)
        _refresh_resource_caps_cache(context, db)
        caps_snapshot = _runtime_resource_caps(context, config, db)
        _apply_caps_to_all_countries(db, caps_snapshot)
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
            db.set_resource_cap(resource, updated)
            _refresh_resource_caps_cache(context, db)
            caps_snapshot = _runtime_resource_caps(context, config, db)
            _apply_caps_to_all_countries(db, caps_snapshot)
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
    translate = state.get("translator")
    raw_name = value_text.strip().lower()
    normalized = re.sub(r"[^a-z0-9_\s-]", "", raw_name)
    normalized = normalized.replace("-", " ")
    normalized = re.sub(r"\s+", "_", normalized).strip("_")
    if not normalized:
        if user_message is not None:
            await user_message.reply_text(
                "Please provide a resource name using letters, numbers, or underscores.",
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(context, state, state.get("input_header", "Enter a resource name"))
        return

    emoji_map = _resource_emojis(context)
    existing = db.get_resource_caps()
    if normalized in existing:
        _clear_awaiting_input(context)
        state["resource"] = normalized
        state["stage"] = "detail"
        highlight = (
            "<i>"
            f"{escape(format_resource_label(normalized, emoji_map, translator=translate))}"
            " already exists.</i>"
        )
        await _render_resource_cap_detail(context, state, db, normalized, highlight=highlight)
        return

    db.set_resource_cap(normalized, {})
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
    _clear_awaiting_input(context)
    state["resource"] = normalized
    state["stage"] = "detail"
    highlight = (
        "<i>"
        f"{escape(format_resource_label(normalized, emoji_map, translator=translate))}"
        " cap created.</i>"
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
    db.set_resource_cap(resource, updated)
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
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
    ratios[base_token] = ratio_value
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated["per_resource"] = ratios
    db.set_resource_cap(resource, updated)
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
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
    ratios[base_resource] = float(value)
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated["per_resource"] = ratios
    db.set_resource_cap(resource, updated)
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
    _clear_awaiting_input(context)
    highlight = tr(
        "highlights.ratio_updated",
        "<i>Ratio updated to <code>{value}</code>.</i>",
        value=escape(_format_ratio_value(value)),
    )
    await _render_resource_cap_ratio(context, state, db, resource, base_resource, highlight=highlight)


async def _apply_modifier_update(
    context, config: BotConfig, db: Database, value: float, user_message=None
) -> None:
    state = _admin_state(context)
    country = state.get("country")
    modifier = state.get("modifier")
    translate = _admin_translator(context)
    if not country or not modifier:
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

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        modifiers = country_data.setdefault("modifiers", {})
        modifiers[_canonical_modifier_key(modifier)] = value

    db.update(mutator)
    message_context = state.get("message_context")
    value_display = f"{value:g}"
    text = translate(
        "admin_modifiers",
        "update_confirmation",
        default="Modifier <b>{modifier}</b> for <b>{country}</b> set to <b>{value}</b>.",
        modifier=escape(str(modifier)),
        country=escape(str(country)),
        value=escape(value_display),
    )
    _clear_admin_state(context)
    if message_context:
        await context.bot.edit_message_text(
            text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
    elif user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML)


async def _apply_rule_modifier_update(
    context,
    config: BotConfig,
    db: Database,
    value: float,
    user_message=None,
) -> None:
    state = _admin_state(context)
    rule_name = state.get("rule")
    modifier = state.get("modifier")
    translate = _admin_translator(context)
    if not rule_name or not modifier:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_rules",
                    "selection_invalid",
                    default="Rule selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_awaiting_input(context)
        return

    constraints = state.get("modifier_constraints", {})
    value_type = constraints.get("type", "float")
    numeric_value: Any
    if value_type == "int":
        numeric_value = int(value)
    else:
        numeric_value = float(value)

    min_value = constraints.get("min")
    max_value = constraints.get("max")
    error_prompt = state.get("modifier_error")

    if min_value is not None and numeric_value < min_value:
        if user_message is not None:
            await user_message.reply_text(
                error_prompt
                or translate(
                    "admin_rules",
                    "error_value_min",
                    default="Value must be at least {min}.",
                    min=escape(str(min_value)),
                ),
                parse_mode=ParseMode.HTML,
            )
        header = state.get("input_header") or translate(
            "admin_rules",
            "input_header_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header)
        return
    if max_value is not None and numeric_value > max_value:
        if user_message is not None:
            await user_message.reply_text(
                error_prompt
                or translate(
                    "admin_rules",
                    "error_value_max",
                    default="Value must be at most {max}.",
                    max=escape(str(max_value)),
                ),
                parse_mode=ParseMode.HTML,
            )
        header = state.get("input_header") or translate(
            "admin_rules",
            "input_header_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header)
        return

    result = {"status": "missing"}

    def mutator(data: Dict[str, Any]) -> None:
        entry = data.setdefault("rules", {}).get(rule_name)
        if not isinstance(entry, dict):
            return
        modifiers = entry.setdefault("modifiers", {})
        modifiers[modifier] = numeric_value
        result["status"] = "ok"

    db.update(mutator)
    if result["status"] != "ok":
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_rules",
                    "rule_missing_message",
                    default="Rule no longer exists. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_awaiting_input(context)
        await _render_rules_menu(context, state, db)
        return

    _clear_awaiting_input(context)
    _refresh_rules_cache(context, db)
    display_value = _format_global_variable_value(numeric_value)
    rule_label = _rule_label(rule_name)
    modifier_label = _rule_modifier_label(rule_name, modifier)
    confirmation = translate(
        "admin_rules",
        "modifier_update_confirmation",
        default=(
            "<b>{modifier}</b> for <b>{rule}</b> set to <code>{value}</code>."
        ),
        modifier=escape(modifier_label),
        rule=escape(rule_label),
        value=escape(display_value),
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)

    highlight = translate(
        "admin_rules",
        "modifier_update_highlight",
        default="<i>{modifier} updated to <code>{value}</code>.</i>",
        modifier=escape(modifier_label),
        value=escape(display_value),
    )
    state["stage"] = "detail"
    await _render_rule_detail(context, state, db, rule_name, highlight=highlight)


def _passive_effect_field_label(field: str, translate: Translator) -> str:
    return (
        translate(
            "admin_passive_effects",
            f"field_{field}",
            default=field.replace("_", " ").title(),
        )
        or field.replace("_", " ").title()
    )


def _update_passive_effect_entry(
    config: BotConfig,
    db: Database,
    effect_id: str,
    update_fn: Callable[[Dict[str, Any]], None],
) -> Optional[Dict[str, Any]]:
    result: Dict[str, Any] = {"updated": False, "entry": None}

    def mutator(data: Dict[str, Any]) -> None:
        effects = data.get("passive_effects")
        if not isinstance(effects, list) or not effects:
            effects = passive_effects_to_dict(config.passive_effects)
        else:
            effects = list(effects)
        for idx, entry in enumerate(effects):
            if not isinstance(entry, dict):
                continue
            if str(entry.get("id", "")).strip() != effect_id:
                continue
            updated = dict(entry)
            update_fn(updated)
            effects[idx] = updated
            result["updated"] = True
            break
        normalised = passive_effects_to_dict(parse_passive_effects(effects))
        data["passive_effects"] = normalised
        if result["updated"]:
            result["entry"] = next(
                (
                    entry
                    for entry in normalised
                    if str(entry.get("id", "")).strip() == effect_id
                ),
                None,
            )

    db.update(mutator)
    if result["updated"]:
        return result["entry"]
    return None


async def _apply_passive_effect_update(
    context,
    config: BotConfig,
    db: Database,
    value: Any,
    *,
    raw_text: Optional[str] = None,
    user_message=None,
) -> None:
    state = _admin_state(context)
    effect_id = state.get("passive_effect_id")
    field = state.get("passive_effect_field")
    translate = _admin_translator(context)
    if not effect_id or not field:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_passive_effects",
                    "selection_invalid",
                    default="Passive effect selection expired.",
                )
            )
        _clear_awaiting_input(context)
        return

    parsed_value = value
    if field in {"resource_changes", "global_changes"}:
        parsed_value = _parse_passive_effect_map(raw_text or "", value_type="int")
    elif field in {"per_resource", "per_building"}:
        parsed_value = _parse_passive_effect_map(raw_text or "", value_type="float")
    elif field == "countries":
        parsed_value = _parse_passive_effect_countries(raw_text)

    if parsed_value is None:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_passive_effects",
                    "map_invalid",
                    default="Please provide entries in the format <code>key: value</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        header = state.get("input_header") or translate(
            "admin_passive_effects",
            "input_header_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header)
        return

    if field in {"interval", "start_move", "end_move"}:
        try:
            parsed_int = int(parsed_value)
        except (TypeError, ValueError):
            parsed_int = 0
        if parsed_int < 1:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_passive_effects",
                        "error_positive_int",
                        default="Value must be a positive integer.",
                    )
                )
            header = state.get("input_header") or translate(
                "admin_passive_effects",
                "input_header_default",
                default="Enter a value",
            )
            await _display_input_prompt(context, state, header)
            return
        parsed_value = parsed_int

    if field == "end_move":
        snapshot = db.snapshot()
        effects = _resolve_passive_effects_snapshot(snapshot, config)
        current_entry = next(
            (entry for entry in effects if str(entry.get("id", "")).strip() == effect_id),
            None,
        )
        if isinstance(current_entry, dict):
            start_move = _coerce_passive_effect_int(current_entry, "start_move", 1)
            if parsed_value < start_move:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "admin_passive_effects",
                            "error_end_before_start",
                            default="End move must be greater than or equal to the start move.",
                        )
                    )
                header = state.get("input_header") or translate(
                    "admin_passive_effects",
                    "input_header_default",
                    default="Enter a value",
                )
                await _display_input_prompt(context, state, header)
                return

    def updater(entry: Dict[str, Any]) -> None:
        if field in {"resource_changes", "global_changes", "per_resource", "per_building", "countries"}:
            if parsed_value:
                entry[field] = parsed_value
            else:
                entry.pop(field, None)
        else:
            entry[field] = parsed_value

    updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
    if updated_entry is None:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_passive_effects",
                    "effect_not_found",
                    default="Passive effect not found.",
                )
            )
        _clear_awaiting_input(context)
        await _render_passive_effects_menu(context, state, config, db)
        return

    _clear_awaiting_input(context)
    field_label = _passive_effect_field_label(field, translate)
    highlight = translate(
        "admin_passive_effects",
        "update_highlight",
        default="<i>{field} updated.</i>",
        field=escape(field_label),
    )
    await _render_passive_effect_detail(
        context,
        state,
        config,
        db,
        effect_id,
        highlight=highlight,
    )


async def _admin_rules(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    state["flow"] = "rules"
    state.pop("modifier", None)
    state.pop("modifier_constraints", None)
    state.pop("modifier_error", None)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate

    if not params:
        state["stage"] = "list"
        state.pop("rule", None)
        await _render_rules_menu(context, state, db, query=query)
        return

    command = params[0]

    if command == "back":
        state["stage"] = "list"
        state.pop("rule", None)
        await _render_rules_menu(context, state, db, query=query)
        return

    if command == "detail":
        rule_name = state.get("rule")
        if not rule_name:
            await query.answer(
                translate(
                    "admin_rules",
                    "selection_expired",
                    default="Rule selection expired",
                ),
                show_alert=True,
            )
            await _render_rules_menu(context, state, db, query=query)
            return
        await _render_rule_detail(context, state, db, rule_name, query=query)
        return

    if command == "select" and len(params) > 1:
        token = params[1]
        rule_name = _resolve_keyboard_token(context, "admin:rules", token)
        if not rule_name:
            await query.answer(
                translate(
                    "admin_rules",
                    "rule_unavailable",
                    default="Rule not available",
                ),
                show_alert=True,
            )
            return
        state["stage"] = "detail"
        state["rule"] = rule_name
        await _render_rule_detail(context, state, db, rule_name, query=query)
        return

    if command == "toggle" and len(params) > 1:
        rule_name = params[1]
        result = {"updated": False, "enabled": False}

        def mutator(data: Dict[str, Any]) -> None:
            entry = data.setdefault("rules", {}).get(rule_name)
            if not isinstance(entry, dict):
                return
            entry["enabled"] = not bool(entry.get("enabled", False))
            result["updated"] = True
            result["enabled"] = entry["enabled"]

        db.update(mutator)
        if not result["updated"]:
            await query.answer(
                translate(
                    "admin_rules",
                    "rule_not_found",
                    default="Rule not found",
                ),
                show_alert=True,
            )
            await _render_rules_menu(context, state, db, query=query)
            return

        _refresh_rules_cache(context, db)
        state["stage"] = "detail"
        state["rule"] = rule_name
        status_label = translate(
            "admin_rules",
            "status_enabled" if result["enabled"] else "status_disabled",
            default=ADMIN_RULES_STATUS_ENABLED if result["enabled"] else ADMIN_RULES_STATUS_DISABLED,
        )
        status_text = status_label.strip().lower() if status_label else (
            ADMIN_RULES_STATUS_ENABLED_SUMMARY
            if result["enabled"]
            else ADMIN_RULES_STATUS_DISABLED_SUMMARY
        )
        highlight = translate(
            "admin_rules",
            "status_toggle_highlight",
            default="<i>Rule is now {status}.</i>",
            status=escape(status_text),
        )
        await _render_rule_detail(context, state, db, rule_name, query=query, highlight=highlight)
        return

    if command == "modifier" and len(params) > 2:
        rule_name = params[1]
        token = params[2]
        namespace = f"admin:rules:modifier:{rule_name}"
        modifier = _resolve_keyboard_token(context, namespace, token)
        if not modifier:
            await query.answer(
                translate(
                    "admin_rules",
                    "modifier_unavailable",
                    default="Modifier not available",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        info = snapshot.get("rules", {}).get(rule_name)
        if not isinstance(info, dict):
            await query.answer(
                translate(
                    "admin_rules",
                    "rule_not_found",
                    default="Rule not found",
                ),
                show_alert=True,
            )
            await _render_rules_menu(context, state, db, query=query)
            return
        modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
        current_value = modifiers.get(modifier)
        rule_label = _rule_label(rule_name)
        modifier_label = _rule_modifier_label(rule_name, modifier)
        current_display = (
            _format_global_variable_value(current_value)
            if current_value is not None
            else translate(
                "admin_rules",
                "modifier_unset",
                default="unset",
            )
        )
        constraints = _rule_modifier_metadata(rule_name, modifier)
        input_type = constraints.get("type", "float")
        state["stage"] = "modifier"
        state["rule"] = rule_name
        state["modifier"] = modifier
        header = translate(
            "admin_rules",
            "input_header_modifier",
            default=(
                "Enter a new value for <b>{modifier}</b> in <b>{rule}</b> "
                "(current: <code>{current}</code>)."
            ),
            modifier=escape(modifier_label),
            rule=escape(rule_label),
            current=escape(str(current_display)),
        )
        state["input_header"] = header
        state["input_back_callback"] = "admin:rules:detail"
        state["input_cancel_callback"] = "admin:panel:back"
        state["modifier_constraints"] = constraints
        min_value = constraints.get("min")
        max_value = constraints.get("max")
        if min_value is not None or max_value is not None:
            if min_value is not None and max_value is not None:
                error_prompt = translate(
                    "admin_modifiers",
                    "error_value_between",
                    default="Please provide a value between {min} and {max}.",
                    min=escape(str(min_value)),
                    max=escape(str(max_value)),
                )
            elif min_value is not None:
                error_prompt = translate(
                    "admin_modifiers",
                    "error_value_min",
                    default="Please provide a value greater than or equal to {min}.",
                    min=escape(str(min_value)),
                )
            else:
                error_prompt = translate(
                    "admin_modifiers",
                    "error_value_max",
                    default="Please provide a value less than or equal to {max}.",
                    max=escape(str(max_value)),
                )
            state["modifier_error"] = error_prompt
        else:
            state.pop("modifier_error", None)
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "rule_modifier",
                "input_type": "int" if input_type == "int" else "float",
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_passive_effects(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    state = _admin_state(context)
    state["flow"] = "passive_effects"
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate

    if not params:
        state["stage"] = "list"
        state.pop("passive_effect_id", None)
        await _render_passive_effects_menu(context, state, config, db, query=query)
        return

    command = params[0]

    if command == "back":
        state["stage"] = "list"
        state.pop("passive_effect_id", None)
        await _render_passive_effects_menu(context, state, config, db, query=query)
        return

    if command == "detail":
        effect_id = state.get("passive_effect_id")
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "selection_expired",
                    default="Passive effect selection expired.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
        )
        return

    if command == "select" and len(params) > 1:
        token = params[1]
        effect_id = _resolve_keyboard_token(context, "admin:passive_effects", token)
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "effect_unavailable",
                    default="Passive effect not available.",
                ),
                show_alert=True,
            )
            return
        state["stage"] = "detail"
        state["passive_effect_id"] = effect_id
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
        )
        return

    if command == "toggle" and len(params) > 1:
        effect_id = params[1]

        def updater(entry: Dict[str, Any]) -> None:
            entry["enabled"] = not bool(entry.get("enabled", True))

        updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
        if updated_entry is None:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "effect_not_found",
                    default="Passive effect not found.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        state["stage"] = "detail"
        state["passive_effect_id"] = effect_id
        status_label = _passive_effect_status_label(
            bool(updated_entry.get("enabled", True)), translate
        ).lower()
        highlight = translate(
            "admin_passive_effects",
            "status_toggle_highlight",
            default="<i>Effect is now {status}.</i>",
            status=escape(status_label),
        )
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
            highlight=highlight,
        )
        return

    if command == "clear" and len(params) > 1 and params[1] == "end_move":
        effect_id = state.get("passive_effect_id")
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "selection_expired",
                    default="Passive effect selection expired.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return

        def updater(entry: Dict[str, Any]) -> None:
            entry.pop("end_move", None)

        updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
        if updated_entry is None:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "effect_not_found",
                    default="Passive effect not found.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        highlight = translate(
            "admin_passive_effects",
            "end_move_cleared",
            default="<i>End move cleared.</i>",
        )
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
            highlight=highlight,
        )
        return

    if command == "edit" and len(params) > 1:
        field = params[1]
        effect_id = state.get("passive_effect_id")
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "selection_expired",
                    default="Passive effect selection expired.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        if field == "scope":
            def updater(entry: Dict[str, Any]) -> None:
                scope = str(entry.get("scope", "country")).strip().lower()
                entry["scope"] = "global" if scope != "global" else "country"

            updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
            if updated_entry is None:
                await query.answer(
                    translate(
                        "admin_passive_effects",
                        "effect_not_found",
                        default="Passive effect not found.",
                    ),
                    show_alert=True,
                )
                await _render_passive_effects_menu(context, state, config, db, query=query)
                return
            new_scope = _passive_effect_scope_label(
                str(updated_entry.get("scope", "country")), translate
            ).lower()
            highlight = translate(
                "admin_passive_effects",
                "scope_updated_highlight",
                default="<i>Scope updated to {scope}.</i>",
                scope=escape(new_scope),
            )
            await _render_passive_effect_detail(
                context,
                state,
                config,
                db,
                effect_id,
                query=query,
                highlight=highlight,
            )
            return

        headers = {
            "interval": translate(
                "admin_passive_effects",
                "input_interval",
                default="Enter the interval (number of moves between applications).",
            ),
            "start_move": translate(
                "admin_passive_effects",
                "input_start_move",
                default="Enter the move number when this effect starts.",
            ),
            "end_move": translate(
                "admin_passive_effects",
                "input_end_move",
                default="Enter the move number when this effect ends.",
            ),
            "countries": translate(
                "admin_passive_effects",
                "input_countries",
                default="Enter country names separated by commas or new lines.",
            ),
            "resource_changes": translate(
                "admin_passive_effects",
                "input_resource_changes",
                default=(
                    "Enter resource changes as <code>resource: value</code> per line."
                ),
            ),
            "global_changes": translate(
                "admin_passive_effects",
                "input_global_changes",
                default=(
                    "Enter global changes as <code>variable: value</code> per line."
                ),
            ),
            "per_resource": translate(
                "admin_passive_effects",
                "input_per_resource",
                default=(
                    "Enter per-resource ratios as <code>resource: ratio</code> per line."
                ),
            ),
            "per_building": translate(
                "admin_passive_effects",
                "input_per_building",
                default=(
                    "Enter per-building ratios as <code>building: ratio</code> per line."
                ),
            ),
        }
        header = headers.get(field)
        if header is None:
            await query.answer()
            return
        state["stage"] = "edit"
        state["passive_effect_field"] = field
        state["input_header"] = header
        state["input_back_callback"] = "admin:passive_effects:detail"
        state["input_cancel_callback"] = "admin:passive_effects:back"
        state["passive_effect_id"] = effect_id
        input_type = "int" if field in {"interval", "start_move", "end_move"} else "string"
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "passive_effect_update",
                "input_type": input_type,
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()
