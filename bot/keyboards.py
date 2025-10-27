"""Inline keyboards used across the bot."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .models import DEFAULT_RESOURCE_EMOJIS, DEFAULT_TRADABLE_RESOURCES
from .utils import format_resource_label


def main_menu(is_admin: bool) -> InlineKeyboardMarkup:
    buttons: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="🏰 My Country", callback_data="menu:my_country"),
            InlineKeyboardButton(text="🔁 Trades", callback_data="menu:trades"),
        ]
    ]
    if is_admin:
        buttons.append([InlineKeyboardButton(text="🛠️ Admin Panel", callback_data="menu:admin")])
    return InlineKeyboardMarkup(buttons)


def trades_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(text="📨 Send Trade", callback_data="trade:start"),
                InlineKeyboardButton(text="📃 Current Trades", callback_data="trade:list"),
            ],
            [InlineKeyboardButton(text="⬅️ Back", callback_data="menu:main")],
        ]
    )



def countries_keyboard(countries: Iterable[str], prefix: str) -> InlineKeyboardMarkup:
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
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:trades")])
    return InlineKeyboardMarkup(rows)


def trade_creation_keyboard(send_enabled: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(text="➕ Side 1", callback_data="trade:add:from"),
                InlineKeyboardButton(text="➕ Side 2", callback_data="trade:add:to"),
            ],
            [
                InlineKeyboardButton(
                    text="📨 Send Trade" if send_enabled else "📨 Send Trade ✖",
                    callback_data="trade:send",
                ),
                InlineKeyboardButton(text="❌ Cancel", callback_data="trade:cancel"),
            ],
        ]
    )


def tradable_resource_keyboard(
    side: str,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    resources: Optional[Iterable[str]] = None,
) -> InlineKeyboardMarkup:
    emoji_map = (
        DEFAULT_RESOURCE_EMOJIS
        if not resource_emojis
        else {**DEFAULT_RESOURCE_EMOJIS, **resource_emojis}
    )
    resource_list = list(resources) if resources is not None else list(DEFAULT_TRADABLE_RESOURCES)
    rows: List[List[InlineKeyboardButton]] = []
    current_row: List[InlineKeyboardButton] = []
    for resource in resource_list:
        text = format_resource_label(resource, emoji_map)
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
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="trade:creation")])
    return InlineKeyboardMarkup(rows)


def trade_notification_keyboard(trade_id: str, has_signed: bool, player_buttons: List[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    action_label = "↩️ Retract Signature" if has_signed else "✍️ Sign Trade"
    keyboard_rows = [player_buttons]
    keyboard_rows.append([InlineKeyboardButton(text=action_label, callback_data=f"trade:sign:{trade_id}")])
    return InlineKeyboardMarkup(keyboard_rows)


def signature_buttons(signatures: dict, players_lookup: dict) -> List[InlineKeyboardButton]:
    buttons: List[InlineKeyboardButton] = []
    for player_id, signed in signatures.items():
        name = players_lookup.get(player_id, str(player_id))
        emoji = "✅" if signed else "❌"
        buttons.append(InlineKeyboardButton(text=f"{emoji} {name}", callback_data="trade:noop"))
    return buttons


def admin_panel_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(text="🆕 Create Country", callback_data="admin:create_country"),
                InlineKeyboardButton(text="🗑️ Remove Country", callback_data="admin:remove_country"),
            ],
            [
                InlineKeyboardButton(text="👥 Add Player", callback_data="admin:add_player"),
                InlineKeyboardButton(text="🚫 Remove Player", callback_data="admin:remove_player"),
            ],
            [
                InlineKeyboardButton(text="🎁 Give Resources", callback_data="admin:give_resources"),
                InlineKeyboardButton(text="📉 Take Resources", callback_data="admin:take_resources"),
            ],
            [
                InlineKeyboardButton(text="➕ Extra resources", callback_data="admin:extra_resources"),
                InlineKeyboardButton(text="🚫 Disable resources", callback_data="admin:disabled_resources"),
            ],
            [
                InlineKeyboardButton(
                    text="💱 Tradable resources", callback_data="admin:tradable_resources"
                ),
            ],
            [
                InlineKeyboardButton(text="🌍 Give to all", callback_data="admin:give_all"),
                InlineKeyboardButton(text="🧮 Take from all", callback_data="admin:take_all"),
            ],
            [
                InlineKeyboardButton(text="📊 Countries Table", callback_data="admin:countries_table"),
                InlineKeyboardButton(text="🔍 Check country", callback_data="admin:check_country"),
            ],
            [
                InlineKeyboardButton(text="🛠️ Country modifiers", callback_data="admin:modifiers"),
                InlineKeyboardButton(text="🛡️ Add admin", callback_data="admin:add_admin"),
            ],
            [
                InlineKeyboardButton(text="🌐 Global variables", callback_data="admin:globals"),
                InlineKeyboardButton(text="⏭️ Next move", callback_data="admin:next_move"),
            ],
            [
                InlineKeyboardButton(text="📏 Resource caps", callback_data="admin:resource_caps"),
            ],
            [
                InlineKeyboardButton(text="⚖️ Global rules", callback_data="admin:rules"),
            ],
            [
                InlineKeyboardButton(text="🔐 Change password", callback_data="admin:change_password"),
            ],
            [
                InlineKeyboardButton(text="⬅️ Back", callback_data="menu:main"),
            ]
        ]
    )
