"""Inline keyboard builders used across the bot."""
from __future__ import annotations

from typing import Iterable, List, Optional, Sequence, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from .models import TRADABLE_RESOURCES


def _pair_buttons(buttons: Sequence[InlineKeyboardButton]) -> List[List[InlineKeyboardButton]]:
    rows: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []
    for button in buttons:
        row.append(button)
        if len(row) == 2:
            rows.append(row)
            row = []
    if row:
        rows.append(row)
    return rows


def _back_row(callback_data: str, label: str = "⬅️ Back") -> List[InlineKeyboardButton]:
    return [InlineKeyboardButton(text=label, callback_data=callback_data)]


def main_menu(is_admin: bool) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="🏰 My Country", callback_data="menu:my_country"),
        InlineKeyboardButton(text="🤝 Trades", callback_data="menu:trades"),
    ]
    rows = _pair_buttons(buttons)
    if is_admin:
        rows.append([InlineKeyboardButton(text="🛠️ Admin Panel", callback_data="menu:admin")])
    return InlineKeyboardMarkup(rows)


def trades_menu(include_back: bool = True) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="📦 Send Trade", callback_data="trade:start"),
        InlineKeyboardButton(text="📃 Current Trades", callback_data="trade:list"),
    ]
    rows = _pair_buttons(buttons)
    if include_back:
        rows.append(_back_row("menu:main"))
    return InlineKeyboardMarkup(rows)


def countries_keyboard(
    countries: Iterable[Tuple[str, str]],
    prefix: str,
    back_callback: str,
    page: int = 0,
    page_size: int = 10,
) -> InlineKeyboardMarkup:
    countries = list(countries)
    start = page * page_size
    end = start + page_size
    page_items = countries[start:end]
    buttons = [
        InlineKeyboardButton(text=label, callback_data=f"{prefix}:{value}") for value, label in page_items
    ]
    rows = _pair_buttons(buttons)

    total_pages = max(1, (len(countries) + page_size - 1) // page_size)
    if total_pages > 1:
        nav: List[InlineKeyboardButton] = []
        prev_page = (page - 1) % total_pages
        next_page = (page + 1) % total_pages
        nav.append(
            InlineKeyboardButton(text="⬅️", callback_data=f"{prefix}:page:{prev_page}")
        )
        nav.append(
            InlineKeyboardButton(text="➡️", callback_data=f"{prefix}:page:{next_page}")
        )
        rows.append(nav)

    rows.append(_back_row(back_callback))
    return InlineKeyboardMarkup(rows)


def trade_creation_keyboard(send_enabled: bool) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="➕ Add to Side 1", callback_data="trade:add:from"),
        InlineKeyboardButton(text="➕ Add to Side 2", callback_data="trade:add:to"),
        InlineKeyboardButton(text="📨 Send Trade", callback_data="trade:send"),
        InlineKeyboardButton(text="❌ Cancel", callback_data="trade:cancel"),
    ]
    rows = _pair_buttons(buttons[:2])
    send_button = InlineKeyboardButton(
        text="📨 Send Trade" if send_enabled else "📨 Send Trade ✖",
        callback_data="trade:send",
    )
    rows.append([send_button, InlineKeyboardButton(text="❌ Cancel", callback_data="trade:cancel")])
    rows.append(_back_row("menu:trades"))
    return InlineKeyboardMarkup(rows)


def tradable_resource_keyboard(side: str, emojis: Optional[dict] = None) -> InlineKeyboardMarkup:
    emojis = emojis or {}
    buttons = [
        InlineKeyboardButton(
            text=f"{emojis.get(resource, '📦')} {resource.replace('_', ' ').title()}",
            callback_data=f"trade:resource:{side}:{resource}",
        )
        for resource in TRADABLE_RESOURCES
    ]
    rows = _pair_buttons(buttons)
    rows.append(_back_row("trade:creation"))
    return InlineKeyboardMarkup(rows)


def trade_notification_keyboard(
    trade_id: str,
    has_signed: bool,
    player_rows: List[List[InlineKeyboardButton]],
) -> InlineKeyboardMarkup:
    action_label = "✍️ Cancel" if has_signed else "✍️ Sign"
    keyboard_rows: List[List[InlineKeyboardButton]] = []
    keyboard_rows.extend(player_rows)
    keyboard_rows.append([InlineKeyboardButton(text=action_label, callback_data=f"trade:sign:{trade_id}")])
    keyboard_rows.append(_back_row("menu:trades", "⬅️ Back to trades"))
    return InlineKeyboardMarkup(keyboard_rows)


def signature_buttons(signatures: dict, players_lookup: dict) -> List[List[InlineKeyboardButton]]:
    buttons: List[InlineKeyboardButton] = []
    for player_id, signed in signatures.items():
        name = players_lookup.get(player_id, str(player_id))
        emoji = "✅" if signed else "❌"
        buttons.append(InlineKeyboardButton(text=f"{emoji} {name}", callback_data="trade:noop"))
    return _pair_buttons(buttons)


def admin_panel_keyboard() -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(text="🆕 New Country", callback_data="admin:create_country"),
        InlineKeyboardButton(text="🗑️ Remove Country", callback_data="admin:remove_country"),
        InlineKeyboardButton(text="➕ Add Player", callback_data="admin:add_player"),
        InlineKeyboardButton(text="➖ Remove Player", callback_data="admin:remove_player"),
        InlineKeyboardButton(text="🎁 Give Resources", callback_data="admin:give_resources"),
        InlineKeyboardButton(text="🧮 Take Resources", callback_data="admin:take_resources"),
        InlineKeyboardButton(text="🎁 Give to All", callback_data="admin:give_all"),
        InlineKeyboardButton(text="🧮 Take from All", callback_data="admin:take_all"),
        InlineKeyboardButton(text="🧾 Countries Table", callback_data="admin:countries_table"),
        InlineKeyboardButton(text="🔍 Check Country", callback_data="admin:check_country"),
        InlineKeyboardButton(text="⚙️ Country Modifiers", callback_data="admin:modifiers"),
        InlineKeyboardButton(text="➕ Extra Resources", callback_data="admin:extra_resource"),
        InlineKeyboardButton(text="🚫 Disable Resources", callback_data="admin:disable_resource"),
        InlineKeyboardButton(text="👑 Add Admin", callback_data="admin:add_admin"),
        InlineKeyboardButton(text="🌐 Global Variables", callback_data="admin:globals"),
        InlineKeyboardButton(text="⏭️ Next Move", callback_data="admin:next_move"),
    ]
    rows = _pair_buttons(buttons)
    rows.append(_back_row("menu:main"))
    return InlineKeyboardMarkup(rows)


__all__ = [
    "admin_panel_keyboard",
    "countries_keyboard",
    "main_menu",
    "signature_buttons",
    "trade_creation_keyboard",
    "trade_notification_keyboard",
    "tradable_resource_keyboard",
    "trades_menu",
]
