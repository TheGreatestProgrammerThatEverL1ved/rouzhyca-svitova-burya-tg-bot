"""Stateless, paginated selectors with stable keys in short callbacks."""
from __future__ import annotations

from hashlib import blake2s
from typing import Iterable

from telegram import InlineKeyboardButton, InlineKeyboardMarkup


def token(key: str) -> str:
    return blake2s(key.encode("utf-8"), digest_size=5).hexdigest()


def resolve(keys: Iterable[str], selected_token: str) -> str | None:
    matches = [key for key in keys if token(key) == selected_token]
    return matches[0] if len(matches) == 1 else None


def keyboard(keys: list[str], *, page: int, prefix: str, back: str,
             selected: Iterable[str] = (), labels: dict[str, str] | None = None,
             back_label: str = "⬅️ Back") -> InlineKeyboardMarkup:
    keys = sorted(keys)
    pages = max(1, (len(keys) + 7) // 8)
    page = min(max(page, 0), pages - 1)
    chosen = set(selected)
    labels = labels or {}
    rows = [[InlineKeyboardButton(
        text=("✅ " if key in chosen else "") + labels.get(key, key)[:50],
        callback_data=f"{prefix}:s:{token(key)}")]
        for key in keys[page * 8:(page + 1) * 8]]
    navigation = []
    if page:
        navigation.append(InlineKeyboardButton("⬅️", callback_data=f"{prefix}:p:{page - 1}"))
    if page + 1 < pages:
        navigation.append(InlineKeyboardButton("➡️", callback_data=f"{prefix}:p:{page + 1}"))
    if navigation:
        rows.append(navigation)
    rows.append([InlineKeyboardButton(back_label, callback_data=back)])
    if any(len(button.callback_data.encode("utf-8")) > 64 for row in rows for button in row):
        raise ValueError("selector callback exceeds Telegram's 64-byte limit")
    return InlineKeyboardMarkup(rows)
