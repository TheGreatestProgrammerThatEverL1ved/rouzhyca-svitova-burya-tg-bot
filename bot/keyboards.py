"""Inline keyboards used across the bot."""
from __future__ import annotations

from typing import Iterable, List

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .models import TRADABLE_RESOURCES


def main_menu(is_admin: bool) -> InlineKeyboardMarkup:
    buttons: List[List[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(text="My country", callback_data="menu:my_country"),
            InlineKeyboardButton(text="Trades", callback_data="menu:trades"),
        ]
    ]
    if is_admin:
        buttons.append([InlineKeyboardButton(text="Admin panel", callback_data="menu:admin")])
    return InlineKeyboardMarkup(buttons)


def trades_menu() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(text="Send trade", callback_data="trade:start"),
                InlineKeyboardButton(text="Current trades", callback_data="trade:list"),
            ]
        ]
    )


def countries_keyboard(countries: Iterable[str], prefix: str) -> InlineKeyboardMarkup:
    rows = []
    for name in countries:
        rows.append([InlineKeyboardButton(text=name, callback_data=f"{prefix}:{name}")])
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:trades")])
    return InlineKeyboardMarkup(rows)


def trade_creation_keyboard(send_enabled: bool) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(text="Add to side 1", callback_data="trade:add:from"),
                InlineKeyboardButton(text="Add to side 2", callback_data="trade:add:to"),
            ],
            [
                InlineKeyboardButton(text="Send trade" if send_enabled else "Send trade ✖", callback_data="trade:send"),
                InlineKeyboardButton(text="Cancel", callback_data="trade:cancel"),
            ],
        ]
    )


def tradable_resource_keyboard(side: str) -> InlineKeyboardMarkup:
    rows = []
    for resource in TRADABLE_RESOURCES:
        rows.append([InlineKeyboardButton(text=resource.title(), callback_data=f"trade:resource:{side}:{resource}")])
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="trade:creation")])
    return InlineKeyboardMarkup(rows)


def trade_notification_keyboard(trade_id: str, has_signed: bool, player_buttons: List[InlineKeyboardButton]) -> InlineKeyboardMarkup:
    action_label = "Cancel" if has_signed else "Sign"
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
                InlineKeyboardButton(text="🏳️ Create country", callback_data="admin:create_country"),
                InlineKeyboardButton(text="🏴 Remove country", callback_data="admin:remove_country"),
            ],
            [
                InlineKeyboardButton(text="➕ Add player", callback_data="admin:add_player"),
                InlineKeyboardButton(text="➖ Remove player", callback_data="admin:remove_player"),
            ],
            [
                InlineKeyboardButton(text="🎁 Give resources", callback_data="admin:give_resources"),
                InlineKeyboardButton(text="🛑 Take resources", callback_data="admin:take_resources"),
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
                InlineKeyboardButton(text="⏭️ Next move", callback_data="admin:next_move"),
                InlineKeyboardButton(text="⬅️ Back", callback_data="menu:main"),
            ],
        ]
    )
