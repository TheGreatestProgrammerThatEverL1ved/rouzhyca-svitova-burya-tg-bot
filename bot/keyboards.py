"""Inline keyboards used across the bot."""
from __future__ import annotations

import html
from typing import Any, Dict, Iterable, List, Mapping, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .models import DEFAULT_TRADABLE_RESOURCES
from .utils import format_resource_label
from .i18n import Translator, edit_texts_category_label


def _resolve_text(
    translate: Optional[Translator], context: str, key: str, fallback: str
) -> str:
    if translate is None:
        return fallback
    value = translate(context, key)
    if not value or value == key:
        return fallback
    return value


def main_menu(
    is_admin: bool,
    translate: Optional[Translator] = None,
    *,
    is_sysadmin: bool = False,
) -> InlineKeyboardMarkup:
    buttons: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "menu", "my_country", "🏰 My Country"),
                callback_data="menu:my_country",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "menu", "trades", "🔁 Trades"),
                callback_data="menu:trades",
            ),
        ]
    ]
    buttons.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "menu", "language_settings", "🌐 Language"
                ),
                callback_data="menu:language",
            )
        ]
    )
    if is_admin:
        buttons.append(
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "menu", "admin_panel", "🛠️ Admin Panel"
                    ),
                    callback_data="menu:admin",
                )
            ]
        )
    if is_sysadmin:
        buttons.append(
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "menu", "sysadmin_panel", "🖥️ SysAdmin Panel"
                    ),
                    callback_data="menu:sysadmin",
                )
            ]
        )
    return InlineKeyboardMarkup(buttons)


def trades_menu(translate: Optional[Translator] = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_resolve_text(translate, "trade", "send_trade", "📨 Send Trade"),
                    callback_data="trade:start",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "trade", "current_trades", "📃 Current Trades"
                    ),
                    callback_data="trade:list",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                    callback_data="menu:main",
                )
            ],
        ]
    )



def countries_keyboard(
    countries: Iterable[str], prefix: str, translate: Optional[Translator] = None
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    current_row: List[InlineKeyboardButton] = []
    for name in countries:
        button_text = f"🤝 {name}"
        button = InlineKeyboardButton(text=button_text, callback_data=f"{prefix}:{name}")
        if len(button_text) > 16:
            if current_row:
                rows.append(current_row)
                current_row = []
            rows.append([button])
            continue
        current_row.append(button)
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data="menu:trades",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def trade_creation_keyboard(
    send_enabled: bool,
    translate: Optional[Translator] = None,
    *,
    trade_type: str = "silent",
) -> InlineKeyboardMarkup:
    trade_type = (trade_type or "silent").lower()
    if trade_type == "peace":
        type_label = _resolve_text(translate, "trade", "type_peace", "🕊️ Peace deal")
    elif trade_type == "silent":
        type_label = _resolve_text(translate, "trade", "type_silent", "🤫 Silent trade")
    else:
        type_label = _resolve_text(
            translate, "trade", "type_standard", "🤝 Standard trade"
        )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_resolve_text(translate, "trade", "add_side_one", "➕ Side 1"),
                    callback_data="trade:add:from",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(translate, "trade", "add_side_two", "➕ Side 2"),
                    callback_data="trade:add:to",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=type_label,
                    callback_data="trade:type",
                )
            ],
            [
                InlineKeyboardButton(
                    text=(
                        _resolve_text(translate, "trade", "send_trade", "📨 Send Trade")
                        if send_enabled
                        else _resolve_text(
                            translate,
                            "trade",
                            "send_trade_disabled",
                            "📨 Send Trade ✖",
                        )
                    ),
                    callback_data="trade:send",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(translate, "general", "cancel", "❌ Cancel"),
                    callback_data="trade:cancel",
                ),
            ],
        ]
    )


def tradable_resource_keyboard(
    side: str,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    resources: Optional[Iterable[str]] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    emoji_map = dict(resource_emojis or {})
    resource_list = list(resources) if resources is not None else list(DEFAULT_TRADABLE_RESOURCES)
    rows: List[List[InlineKeyboardButton]] = []
    current_row: List[InlineKeyboardButton] = []
    for resource in resource_list:
        text = format_resource_label(resource, emoji_map, translator=translate)
        button = InlineKeyboardButton(text=text, callback_data=f"trade:resource:{side}:{resource}")
        if len(text) > 16:
            if current_row:
                rows.append(current_row)
                current_row = []
            rows.append([button])
            continue
        current_row.append(button)
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data="trade:creation",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def trade_notification_keyboard(
    trade_id: str,
    has_signed: bool,
    player_buttons: List[InlineKeyboardButton],
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    action_label = (
        _resolve_text(translate, "trade", "retract_signature", "↩️ Retract Signature")
        if has_signed
        else _resolve_text(translate, "trade", "sign_trade", "✍️ Sign Trade")
    )
    keyboard_rows = [player_buttons]
    action = "revoke" if has_signed else "sign"
    keyboard_rows.append([InlineKeyboardButton(text=action_label, callback_data=f"trade:{action}:{trade_id}")])
    return InlineKeyboardMarkup(keyboard_rows)


def build_language_keyboard(
    languages: Mapping[str, Any],
    current_language: str,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    """Build the language selection keyboard."""

    rows: List[List[InlineKeyboardButton]] = []
    if translate is None:
        current_suffix = " (current)"
    else:
        current_suffix = translate("language", "current_suffix")
        if not current_suffix or current_suffix == "current_suffix":
            current_suffix = " (current)"

    for code, meta in languages.items():
        flag = getattr(meta, "flag", "")
        name = getattr(meta, "name", code.upper())
        label = f"{flag} {name}".strip()
        if code == current_language:
            label = f"✅ {label}{current_suffix}"
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"language:set:{code}",
                )
            ]
        )

    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data="menu:main",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def signature_buttons(signatures: dict, players_lookup: dict) -> List[InlineKeyboardButton]:
    if any(isinstance(value, dict) for value in signatures.values()):
        by_player: dict[int, list[bool]] = {}
        for players in signatures.values():
            for player_id, signed in players.items():
                by_player.setdefault(player_id, []).append(signed)
        signatures = {player_id: all(values) for player_id, values in by_player.items()}
    buttons: List[InlineKeyboardButton] = []
    for player_id, signed in signatures.items():
        name = players_lookup.get(player_id, str(player_id))
        emoji = "✅" if signed else "❌"
        buttons.append(InlineKeyboardButton(text=f"{emoji} {name}", callback_data="trade:noop"))
    return buttons


def admin_panel_keyboard(translate: Optional[Translator] = None, *, move_number: int) -> InlineKeyboardMarkup:
    rows = [
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "create_country", "🆕 Create Country"),
                callback_data="admin:create_country",
            ),
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "admin_panel", "remove_country", "🗑️ Remove Country"
                ),
                callback_data="admin:remove_country",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "add_player", "👥 Add Player"),
                callback_data="admin:add_player",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "remove_player", "🚫 Remove Player"),
                callback_data="admin:remove_player",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "give_resources", "🎁 Give Resources"),
                callback_data="admin:give_resources",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "take_resources", "📉 Take Resources"),
                callback_data="admin:take_resources",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "give_all", "🌍 Give to all"),
                callback_data="admin:give_all",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "take_all", "🧮 Take from all"),
                callback_data="admin:take_all",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "admin_panel", "extra_resources", "➕ Extra resources"
                ),
                callback_data="admin:extra_resources",
            ),
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "disable_resources",
                    "🚫 Disable resources",
                ),
                callback_data="admin:disabled_resources",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "admin_panel", "countries_table", "📊 Countries Table"
                ),
                callback_data="admin:countries_table",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "check_country", "🔍 Check country"),
                callback_data="admin:check_country",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "country_modifiers",
                    "🛠️ Base country modifiers",
                ),
                callback_data="admin:modifiers",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "resource_caps", "📏 Resource caps"),
                callback_data="admin:resource_caps",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "national_goal", "🎯 National goal"),
                callback_data="admin:national_goal",
            ),
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "country_description",
                    "📝 Country description",
                ),
                callback_data="admin:country_description",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "country_deals", "💰 Country deals"),
                callback_data="admin:deals",
            ),
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "tradable_resources",
                    "💱 Tradable resources",
                ),
                callback_data="admin:tradable_resources",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "trade_access", "🚦 Country trade access"),
                callback_data="admin:trade_access",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "control_decisions",
                    "🎛️ Control decisions",
                ),
                callback_data="admin:control_decisions",
            ),
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "campaign_effects",
                    "⏱️ Scheduled effects",
                ),
                callback_data="admin:campaign_effects",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "campaign_modifiers",
                    "✳️ Conditional modifiers",
                ),
                callback_data="admin:campaign_modifiers",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "wars", "⚔️ Wars"),
                callback_data="admin:wars",
            ),
        ],
        [InlineKeyboardButton(
            text=_resolve_text(translate, "admin_panel", "triggers", "⏳ Triggers"),
            callback_data="admin:triggers",
        )],
        [InlineKeyboardButton(
            text=_resolve_text(translate, "admin_panel", "spirits", "✨ National Spirits"),
            callback_data="admin:spirits",
        )],
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "admin_panel",
                    "global_variables",
                    "🌐 Global variables",
                ),
                callback_data="admin:globals",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "wt_rules", "🌍 WT rules"),
                callback_data="admin:wt_rules",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "next_move", "⏭️ Next move"),
                callback_data=f"admin:next_move:{move_number}",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "announcement", "📢 Announcement"),
                callback_data="admin:announcement",
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_panel", "edit_texts", "📝 Edit texts"),
                callback_data="admin:edit_texts",
            ),
        ],
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data="menu:main",
            ),
        ],
    ]
    return InlineKeyboardMarkup(rows)


def admin_edit_texts_category_rows(
    categories: Iterable[str],
    *,
    page: int,
    translate: Optional[Translator] = None,
) -> List[List[InlineKeyboardButton]]:
    rows: List[List[InlineKeyboardButton]] = []
    current_row: List[InlineKeyboardButton] = []
    for category in list(categories)[:8]:
        label = html.escape(edit_texts_category_label(category, translate))
        current_row.append(
            InlineKeyboardButton(
                text=label,
                callback_data=f"admin:edit_texts:category:{category}:page:{page}",
            )
        )
        if len(current_row) == 2:
            rows.append(current_row)
            current_row = []
    if current_row:
        rows.append(current_row)
    return rows


def admin_edit_texts_preview_rows(
    entries: Iterable[Mapping[str, Any]],
    *,
    fallback_callback_prefix: str = "admin:edit_texts:text",
) -> List[List[InlineKeyboardButton]]:
    rows: List[List[InlineKeyboardButton]] = []
    for entry in list(entries)[:8]:
        nickname = html.escape(str(entry.get("nickname", "")))
        key = html.escape(str(entry.get("key", "")))
        value = html.escape(str(entry.get("current_value", "")))
        label = f"{nickname} ({key}): {value}"
        callback_data = entry.get("callback_data")
        if not callback_data:
            callback_data = f"{fallback_callback_prefix}:{entry.get('key', '')}"
        rows.append([InlineKeyboardButton(text=label, callback_data=str(callback_data))])
    return rows


def admin_edit_texts_paging_row(
    page: int,
    *,
    has_prev: bool = True,
    has_next: bool = True,
    translate: Optional[Translator] = None,
) -> List[List[InlineKeyboardButton]]:
    buttons: List[InlineKeyboardButton] = []
    if has_prev and page > 1:
        buttons.append(
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "edit_texts", "prev_page", "⬅️ Prev"
                ),
                callback_data=f"admin:edit_texts:page:{page - 1}",
            )
        )
    if has_next:
        buttons.append(
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "edit_texts", "next_page", "Next ➡️"
                ),
                callback_data=f"admin:edit_texts:page:{page + 1}",
            )
        )
    return [buttons] if buttons else []


def admin_edit_texts_keyboard(
    categories: Iterable[str],
    entries: Iterable[Mapping[str, Any]],
    *,
    page: int,
    has_next: bool,
    translate: Optional[Translator] = None,
    back_callback: str = "admin:panel:back",
) -> InlineKeyboardMarkup:
    rows = admin_edit_texts_category_rows(categories, page=page, translate=translate)
    rows.extend(admin_edit_texts_preview_rows(entries))
    rows.extend(admin_edit_texts_paging_row(page, has_next=has_next, translate=translate))
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "edit_texts", "add_key", "➕ Add key"),
                callback_data="admin:edit_texts:add",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "edit_texts", "back", "⬅️ Back"),
                callback_data=back_callback,
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def wars_admin_keyboard(translate: Optional[Translator] = None) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "wars", "start", "⚔️ Start war"
                    ),
                    callback_data="admin:wars:start",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "wars", "end", "🕊️ End war"
                    ),
                    callback_data="admin:wars:end",
                ),
            ],
            [InlineKeyboardButton(
                text=_resolve_text(translate, "wars", "help", "❔ War rules"),
                callback_data="admin:wars:help",
            )],
            [
                InlineKeyboardButton(
                    text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                    callback_data="admin:panel:back",
                )
            ],
        ]
    )


def sysadmin_panel_keyboard(
    translate: Optional[Translator] = None,
    *,
    registration_password_required: bool = True,
) -> InlineKeyboardMarkup:
    status_key = (
        "password_required_status_on"
        if registration_password_required
        else "password_required_status_off"
    )
    status_label = _resolve_text(
        translate,
        "sysadmin_panel",
        status_key,
        "On" if registration_password_required else "Off",
    )
    toggle_label_template = _resolve_text(
        translate,
        "sysadmin_panel",
        "password_required_label",
        "🔓 Password required: {status}",
    )
    toggle_label = toggle_label_template.format(status=status_label)
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "sysadmin_panel", "change_password", "🔐 Change password"
                    ),
                    callback_data="sysadmin:change_password",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "sysadmin_panel",
                        "language_selection",
                        "🌐 Language selection",
                    ),
                    callback_data="sysadmin:i18n",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=toggle_label,
                    callback_data="sysadmin:password_required:toggle",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "sysadmin_panel",
                        "self_test",
                        "🧪 Run self-test",
                    ),
                    callback_data="sysadmin:self_test",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "sysadmin_panel", "announcement", "📢 Announcement"
                    ),
                    callback_data="sysadmin:announcement",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "sysadmin_panel", "database", "🗄️ Download database"
                    ),
                    callback_data="sysadmin:database",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "sysadmin_panel",
                        "database_delete",
                        "🗑️ Delete database",
                    ),
                    callback_data="sysadmin:database_delete",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "sysadmin_panel",
                        "database_upload",
                        "⬆️ Upload database",
                    ),
                    callback_data="sysadmin:database_upload",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "sysadmin_panel",
                        "assign_roles",
                        "🧑\u200d💼 Assign roles",
                    ),
                    callback_data="sysadmin:assign_roles",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "sysadmin_panel", "env", "📦 Export env vars"
                    ),
                    callback_data="sysadmin:env",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "sysadmin_panel", "logs", "📜 Audit logs"
                    ),
                    callback_data="sysadmin:logs",
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "sysadmin_panel",
                        "app_logs",
                        "🪵 Application logs",
                    ),
                    callback_data="sysadmin:app_logs",
                ),
            ],
            [InlineKeyboardButton(
                text=_resolve_text(translate, "resolution", "fallback_button", "🔀 Pending player choices"),
                callback_data="r:i",
            )],
            [
                InlineKeyboardButton(
                    text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                    callback_data="menu:main",
                ),
            ],
        ]
    )


def control_decision_admin_keyboard(
    decisions: Iterable[Mapping[str, Any]],
    *,
    back_callback: str,
    country_callback: str,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    for entry in decisions:
        number = entry.get("number")
        name = str(entry.get("name") or number)
        edit_label = f"✏️ #{number} {name}"
        if translate:
            translated = translate(
                "control_decisions", "edit_button", number=number, name=name
            )
            if translated != "edit_button":
                edit_label = translated
        enabled = entry.get("enabled", True)
        toggle_label = (
            _resolve_text(translate, "control_decisions", "disable_button", "🚫 Disable")
            if enabled
            else _resolve_text(translate, "control_decisions", "enable_button", "✅ Enable")
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=edit_label,
                    callback_data=f"admin:control_decisions:edit:{number}",
                ),
                InlineKeyboardButton(
                    text=toggle_label,
                    callback_data=f"admin:control_decisions:toggle:{number}",
                ),
            ]
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate,
                        "control_decisions",
                        "delete_button",
                        "🗑️ Remove",
                    ),
                    callback_data=f"admin:control_decisions:delete:{number}",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "control_decisions", "add_button", "➕ Add decision"
                ),
                callback_data="admin:control_decisions:add",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "control_decisions", "countries_button", "🌍 Countries"
                ),
                callback_data=country_callback,
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_help", "button", "❓ Help"),
                callback_data="admin:control_decisions:help:list",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data=back_callback,
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def control_decision_player_keyboard(
    decisions: Iterable[Mapping[str, Any]],
    selected_number: Optional[int],
    *,
    translate: Optional[Translator] = None,
    page: int = 0,
    total_pages: int = 1,
    flow_token: str | None = None,
) -> InlineKeyboardMarkup:
    prefix = f"country:{flow_token}" if flow_token else "country"
    def status_icon(value: Optional[str]) -> str:
        defaults = {
            "available": "⚪️",
            "selected": "🟢",
            "unavailable": "🔴",
        }
        normalized = value or "available"
        return _resolve_text(
            translate,
            "control_decisions",
            f"status_{normalized}",
            defaults.get(normalized, "⚪️"),
        )

    rows: List[List[InlineKeyboardButton]] = []
    for entry in decisions:
        number = entry.get("number")
        name = str(entry.get("name") or number)
        status = entry.get("_player_status")
        uses_label = entry.get("_player_uses_label")
        if status == "selected" or selected_number == number:
            status = "selected"
        else:
            status = status or "available"
        icon = status_icon(status if status == "unavailable" else status)
        option_label = f"{icon} #{number} {name}"
        if translate and uses_label:
            translated = translate(
                "control_decisions",
                "player_option_with_uses",
                prefix=icon,
                status=icon,
                number=number,
                name=name,
                uses=uses_label,
            )
            if translated != "player_option_with_uses":
                option_label = translated
            else:
                base_translated = translate(
                    "control_decisions",
                    "player_option",
                    prefix=icon,
                    status=icon,
                    number=number,
                    name=name,
                )
                if base_translated != "player_option":
                    option_label = f"{base_translated} ({uses_label})"
                else:
                    option_label = f"{option_label} ({uses_label})"
        elif translate:
            translated = translate(
                "control_decisions",
                "player_option",
                prefix=icon,
                status=icon,
                number=number,
                name=name,
            )
            if translated != "player_option":
                option_label = translated
        elif uses_label:
            option_label = f"{option_label} ({uses_label})"
        rows.append(
            [
                InlineKeyboardButton(
                    text=option_label,
                    callback_data=f"{prefix}:decision_select:{number}:page:{page}",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_player_pagination_row(
                f"{prefix}:decisions", page, total_pages, translate=translate
            )
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data=f"{prefix}:decisions_back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _build_player_pagination_row(
    prefix: str,
    current_page: int,
    total_pages: int,
    *,
    translate: Optional[Translator] = None,
) -> List[InlineKeyboardButton]:
    row: List[InlineKeyboardButton] = []
    prev_text = _resolve_text(translate, "admin_list_navigation", "prev", "⬅️ Prev")
    next_text = _resolve_text(translate, "admin_list_navigation", "next", "Next ➡️")
    if translate:
        indicator_text = translate(
            "admin_list_navigation",
            "page_indicator",
            default="{current}/{total}",
            current=current_page + 1,
            total=total_pages,
        )
    else:
        indicator_text = f"{current_page + 1}/{total_pages}"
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


def control_decision_changes_editor_keyboard(
    *,
    has_selection: bool,
    translate: Optional[Translator] = None,
    allow_text_input: bool = True,
    show_configuration: bool = True,
    resource_callback: str = "admin:control_decisions:changes:resource",
    global_callback: str = "admin:control_decisions:changes:global",
    country_callback: str = "admin:control_decisions:changes:country",
    adjust_callback_prefix: str = "admin:control_decisions:changes:adjust",
    set_callback: str = "admin:control_decisions:changes:set",
    remove_callback: str = "admin:control_decisions:changes:remove",
    done_callback: str = "admin:control_decisions:changes:done",
    text_callback: str = "admin:control_decisions:changes:text",
    conditions_callback: str = "admin:control_decisions:changes:conditions",
    back_callback: str = "admin:control_decisions:country:back",
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "control_decisions", "select_resource", "🧾 Resources"
                ),
                callback_data=resource_callback,
            ),
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "control_decisions", "select_global", "🌐 Globals"
                ),
                callback_data=global_callback,
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate,
                    "control_decisions",
                    "select_country_resource",
                    "🏳️ Country resources",
                ),
                callback_data=country_callback,
            )
        ]
    )
    if has_selection:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "control_decisions", "set_value", "✏️ Set value"
                    ),
                    callback_data=set_callback,
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "control_decisions", "clear_value", "🗑️ Clear"
                    ),
                    callback_data=remove_callback,
                ),
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(
                    translate, "control_decisions", "conditions_button", "🧩 Conditions"
                ),
                callback_data=conditions_callback,
            ),
            InlineKeyboardButton(
                text=_resolve_text(translate, "admin_help", "button", "❓ Help"),
                callback_data="admin:control_decisions:help:editor",
            ),
        ]
    )
    rows.append(
        [InlineKeyboardButton(
            text=_resolve_text(
                translate, "control_decisions", "exact_button", "🎯 Exact assignments"
            ),
            callback_data="admin:control_decisions:changes:exact",
        )]
    )
    if show_configuration:
        rows.append([InlineKeyboardButton(
            text=_resolve_text(translate, "control_decisions", "branch_button", "🔀 Next-move player choice"),
            callback_data="admin:control_decisions:branch:list",
        )])
        rows.append([InlineKeyboardButton(
            text=_resolve_text(translate, "resolution", "approval_editor_button", "✅ Approval stages"),
            callback_data="admin:control_decisions:approval:list",
        )])
        rows.append([InlineKeyboardButton(
            text=_resolve_text(translate, "resolution", "slots_editor_button", "🏳️ Next-move targets"),
            callback_data="admin:control_decisions:slots:list",
        )])
    if allow_text_input:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "control_decisions", "done_button", "✅ Done"
                    ),
                    callback_data=done_callback,
                ),
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "control_decisions", "text_input", "⌨️ Text input"
                    ),
                    callback_data=text_callback,
                ),
            ]
        )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text=_resolve_text(
                        translate, "control_decisions", "done_button", "✅ Done"
                    ),
                    callback_data=done_callback,
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data=back_callback,
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def control_decision_change_options_keyboard(
    options: Iterable[tuple[str, str]],
    *,
    back_callback: str,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    for label, callback_data in options:
        rows.append([InlineKeyboardButton(text=label, callback_data=callback_data)])
    rows.append(
        [
            InlineKeyboardButton(
                text=_resolve_text(translate, "general", "back", "⬅️ Back"),
                callback_data=back_callback,
            )
        ]
    )
    return InlineKeyboardMarkup(rows)
