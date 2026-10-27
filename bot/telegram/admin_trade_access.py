"""Admin control of country trade access."""
from __future__ import annotations

from ..campaign_localization import campaign_text

from html import escape
from secrets import token_urlsafe

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..application import CountryService
from ..domain.country_flags import trade_access
from .admin_common import _admin_state, _resolve_keyboard_token
from .admin_entities import _show_country_list
from .common import get_translator
from .admin_help import render_admin_help


async def handle_admin_trade_access(query, params, context, config, db) -> None:
    translate = get_translator(context, query.from_user.id)
    state = _admin_state(context)
    state["translator"] = translate
    if params == ["help"]:
        coverage = db.snapshot().get("completed_trade_coverage", {})
        if coverage.get("status") == "complete_from_start":
            coverage_text = translate("admin_help", "trade_coverage_complete", default=(
                "Completed-trade history is complete from campaign start."
            ))
        else:
            coverage_text = translate("admin_help", "trade_coverage_incomplete", default=(
                "Completed-trade history before this ledger's cutover is incomplete; "
                "only proven standard trades were imported. Silent and peace history may be missing."
            ))
        await render_admin_help(query, translate, "trade_access",
                                back_callback="admin:trade_access",
                                extra_text=coverage_text, context=context)
        return
    if len(params) >= 2 and params[0] == "set":
        token = params[1]
        selection = state.get("trade_access_selection")
        if not isinstance(selection, dict) or token != selection.get("token"):
            await query.answer(translate("admin_trade_access", "stale", default="This control has expired. Open the country again."), show_alert=True)
            return
        country = selection["country"]
        expected = selection["enabled"]
        result = CountryService(db).set_trade_access(
            country=country, expected=expected, enabled=not expected)
        state.pop("trade_access_selection", None)
        if result != "updated":
            await query.answer(translate("admin_trade_access", "stale", default="This control has expired. Open the country again."), show_alert=True)
            return
        await query.answer(translate("admin_trade_access", "updated", default="Trade access updated."))
        await _show_detail(query, context, db, country, translate)
        return
    if len(params) >= 2 and params[0] == "country" and params[1] == "select" and len(params) == 3:
        country = _resolve_keyboard_token(context, "admin:trade_access:country", params[2])
        if country is None or country not in db.snapshot().get("countries", {}):
            await query.answer(translate("admin_trade_access", "stale", default="This control has expired. Open the country again."), show_alert=True)
            return
        await _show_detail(query, context, db, country, translate)
        return
    page = 0
    if len(params) == 3 and params[:2] == ["country", "page"]:
        try:
            page = max(0, int(params[2]))
        except ValueError:
            pass
    state.pop("trade_access_selection", None)
    await _show_country_list(
        query, context, db, page=page, prefix="admin:trade_access:country",
        back_callback="admin:panel:back",
        prompt=translate("admin_trade_access", "select_country", default="Select a country to manage trade access:"),
    )


async def _show_detail(query, context, db, country, translate) -> None:
    record = db.snapshot().get("countries", {}).get(country)
    if record is None:
        await query.answer(translate("admin_trade_access", "stale", default="This control has expired. Open the country again."), show_alert=True)
        return
    enabled = trade_access(record)
    token = token_urlsafe(8)
    _admin_state(context)["trade_access_selection"] = {
        "country": country, "enabled": enabled, "token": token,
    }
    status = translate("admin_trade_access", "allowed" if enabled else "blocked",
                       default="Allowed" if enabled else "Blocked")
    action = translate("admin_trade_access", "block" if enabled else "restore",
                       default="Block trades" if enabled else "Restore trades")
    text = translate("admin_trade_access", "detail", default=(
        "<b>{country}</b> — trade access: {status}\n"
        "Both countries must have access to send, sign, and complete a trade. "
        "Blocked pending trades keep their signatures until expiry. Restore access to let a live trade continue."
    ), country=escape(campaign_text(country, translate)), status=status)
    await query.edit_message_text(text, parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(action, callback_data=f"admin:trade_access:set:{token}")],
            [InlineKeyboardButton(translate("admin_help", "button", default="❓ Help"),
                                  callback_data="admin:trade_access:help")],
            [InlineKeyboardButton(translate("general", "back", default="⬅️ Back"),
                                  callback_data="admin:trade_access")],
        ]))
