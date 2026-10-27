"""Admin view and controls for World Tension rules."""
from __future__ import annotations

from html import escape

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application.wt_rules import WtRuleService
from ..domain.wt_rules import building_base_increment, tension
from .admin_help import render_admin_help
from .common import get_translator


async def handle_admin_wt_rules(query, params, context, config, db) -> None:
    translate = get_translator(context, query.from_user.id)
    service = WtRuleService(db, config=config)
    if params == ["help"]:
        await render_admin_help(query, translate, "wt_rules", back_callback="admin:wt_rules", context=context)
        return
    if len(params) == 2 and params[0] == "world_war":
        try:
            expected = int(params[1])
        except ValueError:
            expected = -1
        if expected not in (0, 1):
            await query.answer(translate("wt_rules", "stale"), show_alert=True)
            return
        result = service.set_world_war(actor_user_id=query.from_user.id,
                                       expected=expected, value=1 - expected)
        if result != "updated":
            await query.answer(translate("wt_rules", "stale", default="Control expired. Reopen WT rules."), show_alert=True)
            return
    elif len(params) == 3 and params[0] == "fire":
        try:
            revision = int(params[2])
        except ValueError:
            revision = -1
        result = service.fire(actor_user_id=query.from_user.id,
                              threshold=params[1], expected_revision=revision)
        if result != "fired":
            await query.answer(translate("wt_rules", "stale", default="Threshold already fired or control expired."), show_alert=True)
            return
    snapshot = db.snapshot()
    wt = tension(snapshot)
    war = snapshot["world_war"]
    receipts = snapshot["wt_threshold_receipts"]
    definitions = snapshot["wt_thresholds"]
    lines = [translate("wt_rules", "heading", default="<b>World Tension rules</b>"),
             translate("wt_rules", "state", default="WT: {wt} · World War: {war}", wt=wt, war=war)]
    rows = []
    for key in sorted(definitions, key=int):
        definition = definitions[key]
        receipt = receipts.get(key)
        status = (translate("wt_rules", "receipt", move=receipt["move"],
                            wt=receipt["wt"], source=translate("wt_rules", receipt["source"]))
                  if receipt else translate("wt_rules", "unfired", default="unfired"))
        effects = ", ".join(f"{delta:+d} {escape(name)}" for name, delta in definition["effects"].items())
        lines.append(f"• WT {key}: {effects} — {status}")
        if key not in receipts and definition["effects"]:
            rows.append([InlineKeyboardButton(
                translate("wt_rules", "fire_button", default="Fire WT {threshold} once", threshold=key),
                callback_data=f"admin:wt_rules:fire:{key}:{definition['revision']}")])
    increment = building_base_increment(snapshot, "factories")
    lines.append(translate("wt_rules", "live_state", increment=increment,
                           status=translate("wt_rules", "active" if increment else "inactive")))
    for threshold in (25, 75, 100):
        active = translate("wt_rules", "active" if wt >= threshold else "inactive",
                           default="active" if wt >= threshold else "inactive")
        rule = translate("wt_rules", f"political_{threshold}")
        lines.append(f"• {active}: {rule}")
    rows.append([InlineKeyboardButton(
        translate("wt_rules", "war_button", default="Set World War to {value}", value=1-war),
        callback_data=f"admin:wt_rules:world_war:{war}")])
    rows.append([InlineKeyboardButton(translate("admin_help", "button", default="❓ Help"),
                                     callback_data="admin:wt_rules:help")])
    rows.append([InlineKeyboardButton(translate("general", "back", default="⬅️ Back"),
                                     callback_data="admin:panel:back")])
    await query.edit_message_text("\n".join(lines), parse_mode=ParseMode.HTML,
                                  reply_markup=InlineKeyboardMarkup(rows))
