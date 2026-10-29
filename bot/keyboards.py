"""Inline keyboards used across the bot."""
from __future__ import annotations

from .campaign_localization import campaign_text

import html
from typing import Any, Dict, Iterable, List, Mapping, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .player_presentation import manual_marker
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
    buttons.append([InlineKeyboardButton(
        text=_resolve_text(translate, "menu", "world_overview", "🌍 World Overview"),
        callback_data="menu:world",
    )])
    buttons.append([InlineKeyboardButton(
        text=_resolve_text(translate, "menu", "view_countries", "🌍 View Countries"),
        callback_data="menu:view_countries",
    )])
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
        button_text = f"🤝 {campaign_text(name, translate)}"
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
    offers: Optional[Dict[str, int]] = None,
    page: int = 0,
) -> InlineKeyboardMarkup:
    emoji_map = dict(resource_emojis or {})
    resource_list = list(resources) if resources is not None else list(DEFAULT_TRADABLE_RESOURCES)
    rows: List[List[InlineKeyboardButton]] = []
    current_row: List[InlineKeyboardButton] = []
    page = max(0, min(page, max(0, (len(resource_list) - 1) // 10)))
    for resource in resource_list[page * 10:(page + 1) * 10]:
        text = format_resource_label(resource, emoji_map, translator=translate)
        if offers and resource in offers:
            text += f": {offers[resource]}"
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
    if len(resource_list) > 10:
        rows.append([
            InlineKeyboardButton(text="‹", callback_data=f"trade:add:{side}:{max(0, page - 1)}"),
            InlineKeyboardButton(text="›", callback_data=f"trade:add:{side}:{page + 1}"),
        ])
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
    *,
    can_sign: bool = True,
    peace_actions: tuple[str, ...] = (),
) -> InlineKeyboardMarkup:
    action_label = (
        _resolve_text(translate, "trade", "retract_signature", "↩️ Retract Signature")
        if has_signed
        else _resolve_text(translate, "trade", "sign_trade", "✍️ Sign Trade")
    )
    keyboard_rows = [player_buttons]
    action = "revoke" if has_signed else "sign"
    if can_sign:
        keyboard_rows.append([InlineKeyboardButton(text=action_label, callback_data=f"trade:{action}:{trade_id}")])
    for terminal_action in peace_actions:
        label = (
            _resolve_text(translate, "trade", "reject_peace", "❌ Reject Peace Offer")
            if terminal_action == "reject" else
            _resolve_text(translate, "trade", "withdraw_peace", "↩️ Withdraw Peace Offer")
        )
        keyboard_rows.append([InlineKeyboardButton(
            text=label, callback_data=f"trade:{terminal_action}:{trade_id}",
        )])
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


ADMIN_GROUPS = {
    "countries": (
        ("create_country", "create_country"), ("remove_country", "remove_country"),
        ("add_player", "add_player"), ("remove_player", "remove_player"),
        ("country_hub", "country_hub"),
        ("countries_table", "countries_table"), ("check_country", "check_country"),
        ("national_goal", "national_goal"), ("country_description", "country_description"),
    ),
    "economy": (
        ("give_resources", "give_resources"), ("take_resources", "take_resources"),
        ("give_all", "give_all"), ("take_all", "take_all"),
        ("extra_resources", "extra_resources"), ("disable_resources", "disabled_resources"),
        ("country_modifiers", "modifiers"), ("resource_caps", "resource_caps"),
        ("country_deals", "deals"), ("tradable_resources", "tradable_resources"),
        ("trade_access", "trade_access"),
    ),
    "mechanics": (
        ("control_decisions", "control_decisions"), ("spirits", "spirits"),
        ("triggers", "triggers"), ("campaign_effects", "campaign_effects"),
        ("campaign_modifiers", "campaign_modifiers"),
    ),
    "world": (("wars", "wars"), ("global_variables", "globals"), ("wt_rules", "wt_rules")),
    "communication": (("announcement", "announcement"), ("edit_texts", "edit_texts")),
}
ADMIN_GROUP_LABELS = {
    "countries": "🏳 Country handling", "economy": "💰 Resources & economy",
    "mechanics": "🎮 Game mechanics", "world": "🌍 World & campaign",
    "communication": "📣 Communication & texts",
}


def admin_panel_keyboard(translate: Optional[Translator] = None, *, move_number: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(
        text=_resolve_text(translate, "admin_panel", f"group_{group}", ADMIN_GROUP_LABELS[group]),
        callback_data=f"admin:group:{group}",
    )] for group in ADMIN_GROUPS]
    rows.append([InlineKeyboardButton(
        text=_resolve_text(translate, "admin_panel", "next_move", "⏭️ Next move"),
        callback_data=f"admin:next_move:{move_number}",
    )])
    rows.append([InlineKeyboardButton(
        text=_resolve_text(translate, "general", "back", "⬅️ Back"), callback_data="menu:main",
    )])
    return InlineKeyboardMarkup(rows)


def admin_group_keyboard(group: str, translate: Translator) -> InlineKeyboardMarkup:
    buttons = [InlineKeyboardButton(
        text=translate("admin_panel", key), callback_data=f"admin:{route}",
    ) for key, route in ADMIN_GROUPS[group]]
    rows = [buttons[index:index + 2] for index in range(0, len(buttons), 2)]
    rows.append([InlineKeyboardButton(
        text=translate("admin_panel", "back_to_panel"), callback_data="admin:panel",
    )])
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


SYSADMIN_GROUPS = {
    "access": ("change_password", "password_required:toggle", "assign_roles"),
    "communication": ("announcement", "i18n"),
    "database": ("database", "database_upload", "database_delete", "env"),
    "diagnostics": ("test_mode", "showcase_mode", "self_test", "logs", "app_logs"),
}
SYSADMIN_GROUP_LABELS = {
    "access": "🔐 Access and roles", "communication": "📢 Communication and language",
    "database": "🗄️ Database and configuration", "diagnostics": "🧪 Modes and diagnostics",
}


def sysadmin_panel_keyboard(
    translate: Optional[Translator] = None, *, registration_password_required: bool = True,
    test_mode: bool = False, showcase_mode: bool = False,
) -> InlineKeyboardMarkup:
    actions = _sysadmin_action_keyboard(translate,
        registration_password_required=registration_password_required,
        test_mode=test_mode, showcase_mode=showcase_mode).inline_keyboard
    rows = [list(actions[0])]
    rows.extend([InlineKeyboardButton(
        _resolve_text(translate, "sysadmin_panel", "group_" + group, label),
        callback_data=f"sysadmin:group:{group}",
    )] for group, label in SYSADMIN_GROUP_LABELS.items())
    rows.append(list(actions[-1]))
    return InlineKeyboardMarkup(rows)


def sysadmin_group_keyboard(group, translate=None, **options) -> InlineKeyboardMarkup:
    actions = {button.callback_data: button
               for row in _sysadmin_action_keyboard(translate, **options).inline_keyboard
               for button in row}
    rows = [[actions["sysadmin:" + action]] for action in SYSADMIN_GROUPS[group]]
    rows.append([InlineKeyboardButton(
        _resolve_text(translate, "general", "back", "⬅️ Back"), callback_data="sysadmin:panel")])
    return InlineKeyboardMarkup(rows)


def _sysadmin_action_keyboard(
    translate: Optional[Translator] = None,
    *,
    registration_password_required: bool = True,
    test_mode: bool = False,
    showcase_mode: bool = False,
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
            [InlineKeyboardButton(
                text=_resolve_text(translate, "sysadmin_panel", "awaiting_decisions", "⏳ Awaiting Decisions"),
                callback_data="r:i",
            )],
            [InlineKeyboardButton(
                text=_resolve_text(translate, "test_mode", "status_on" if test_mode else "status_off",
                                   "🧪 Test mode: ON" if test_mode else "🧪 Test mode: OFF"),
                callback_data="sysadmin:test_mode",
            ), InlineKeyboardButton(
                text=_resolve_text(translate, "showcase_mode", "status_on" if showcase_mode else "status_off",
                                   "✨ Showcase mode: ON" if showcase_mode else "✨ Showcase mode: OFF"),
                callback_data="sysadmin:showcase_mode",
            )],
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
                        "🧪 Test Performance",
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
        name = campaign_text(str(entry.get("name") or number), translate)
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
        name = campaign_text(str(entry.get("name") or number), translate)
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
                    text=option_label + manual_marker(entry),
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
