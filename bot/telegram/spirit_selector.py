"""Bounded Spirit ID selection shared by Admin authoring workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from telegram.constants import ParseMode

from ..domain.spirits import SpiritError, spirit_from_state
from .admin_common import _build_list_keyboard, _resolve_keyboard_token


def available(snapshot):
    records = snapshot.get("spirits", {})
    if not isinstance(records, dict):
        return []
    found = []
    for spirit_id in records:
        if not isinstance(spirit_id, str):
            continue
        try:
            found.append(spirit_from_state(snapshot, spirit_id))
        except SpiritError:
            continue
    return sorted(found, key=lambda item: (item["country"].casefold(),
                                           item["name"].casefold(), item["id"]))


async def show(query, context, db, *, prefix, back, page=0):
    translate = context.user_data["admin_state"]["translator"]
    items = available(db.snapshot())
    keyboard = _build_list_keyboard(
        context, items, page, prefix, back,
        lambda spirit: (
            f"{campaign_text(spirit['country'], translate)[:22]} · {campaign_text(spirit['name'], translate)[:30]} "
            f"({'●' if spirit['active'] else '○'})", spirit["id"]),
        translate("spirits", "empty", default="No Spirits"),
        translate=translate)
    await query.edit_message_text(
        translate("spirits", "selector_heading", default="Choose a Spirit:"),
        parse_mode=ParseMode.HTML, reply_markup=keyboard)


def resolve(context, db, *, prefix, token):
    spirit_id = _resolve_keyboard_token(context, prefix, token)
    if spirit_id is None:
        return None
    try:
        return spirit_from_state(db.snapshot(), spirit_id)
    except SpiritError:
        return None
