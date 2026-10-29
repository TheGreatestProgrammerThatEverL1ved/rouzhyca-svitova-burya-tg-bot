"""Player trade drafting, signatures, execution, and notification workflows."""
from __future__ import annotations

from ..campaign_localization import campaign_text

import logging
import time
from html import escape
from secrets import token_urlsafe
from collections import defaultdict
from copy import deepcopy
from datetime import datetime, timedelta
from math import isfinite
from typing import Any, Dict, List, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from ..application import TradeService
from ..config import BotConfig
from ..database import Database
from ..runtime_database import database_manager, serialized_database_update
from ..i18n import Translator
from ..keyboards import (
    signature_buttons,
    tradable_resource_keyboard,
    trade_creation_keyboard,
    trade_notification_keyboard,
    trades_menu,
)
from ..logging_utils import get_game_logger, log_game_event, system_actor
from ..models import Trade
from ..presentation import format_trade_summary, paginate_html
from ..utils import (
    format_resource_label,
    format_trade_offer,
    trade_to_record,
    trade_from_record,
)
from ..domain.ownership import player_countries, player_controls_country, is_registered_player
from ..domain.trades import participating_signature_sides, peace_offer_actions, valid_trade_offers
from ..domain.country_flags import trade_access
from ..domain.resources import regular_balance
from .common import get_translator as _get_translator
from .common import format_war_lines as _format_war_lines
from .common import format_war_status_lines as _format_war_status_lines
from .common import resource_emojis as _resource_emojis
from .common import (
    _all_player_ids,
    _broadcast_to_all_players,
    _collect_country_flags,
    _collect_player_names,
    _runtime_resource_caps,
    _tradable_resources,
)


logger = logging.getLogger(__name__)
game_logger = get_game_logger()


def _bounded_plain_text(text: str, limit: int) -> str:
    encoded = text.encode("utf-16-le")
    if len(encoded) <= limit * 2:
        return text
    return encoded[:(limit - 1) * 2].decode("utf-16-le", errors="ignore") + "…"


def _blocked_trade_notice(snapshot: Dict, trade: Trade, translate: Translator) -> str:
    blocked = [name for name in (trade.from_country, trade.to_country)
               if name in snapshot.get("countries", {})
               and not trade_access(snapshot["countries"][name])]
    if not blocked:
        return ""
    return "\n" + translate("trade", "blocked_pending", default=(
        "⛔ Pending: {countries} cannot trade. Signatures remain until expiry; "
        "an Admin can restore access."
    ), countries=", ".join(campaign_text(name, translate) for name in blocked))


def ensure_trade_draft(context, user_id: int, origin_country: Optional[str]) -> Optional[Dict]:
    draft = context.user_data.get("trade_draft")
    if not draft:
        if not origin_country:
            return None
        draft = {
            "actor": user_id,
            "id": token_urlsafe(8),
            "origin": origin_country,
            "target": None,
            "offer_from": defaultdict(int),
            "offer_to": defaultdict(int),
            "type": "silent",
        }
        context.user_data["trade_draft"] = draft
        db = context.application.bot_data.get("db")
        if db is not None:
            context.user_data["trade_binding"] = _trade_session(context, db)
    draft.setdefault("type", "silent")
    return draft


def _selector(context, query, countries: List[str], kind: str, translate, *, snapshot: Dict) -> InlineKeyboardMarkup:
    token = token_urlsafe(8)
    context.user_data["trade_selector"] = {
        "token": token, "kind": kind, "actor": query.from_user.id,
        "message": query.message.message_id, "chat": query.message.chat_id,
        "countries": tuple(countries),
        "draft_id": context.user_data.get("trade_draft", {}).get("id"),
        "binding": _trade_session(context, context.application.bot_data["db"]),
    }
    rows = [[InlineKeyboardButton(
        text=f"{'✅' if trade_access(snapshot['countries'][name]) else '❌'} {campaign_text(name, translate)}",
        callback_data=f"trade:{kind}:{token}:{index}")]
            for index, name in enumerate(countries)]
    rows.append([InlineKeyboardButton(text=translate("general", "back", default="⬅️ Back"), callback_data="menu:trades")])
    return InlineKeyboardMarkup(rows)


async def _blocked_selection(query, context, snapshot, country, kind, countries, translate):
    explanation = translate("trade_errors", "country_blocked", country=escape(campaign_text(country, translate)))
    prompt = translate("trade", "select_origin" if kind == "origin" else "select_country")
    await query.edit_message_text(
        f"{explanation}\n\n{prompt}", parse_mode=ParseMode.HTML,
        reply_markup=_selector(context, query, countries, kind, translate, snapshot=snapshot),
    )


def _resolve_selector(context, query, parts, kind: str) -> str | None:
    selector = context.user_data.get("trade_selector")
    if not isinstance(selector, dict) or len(parts) != 3:
        return None
    if (selector.get("kind"), selector.get("token"), selector.get("actor"),
        selector.get("message"), selector.get("chat")) != (
        kind, parts[1], query.from_user.id, query.message.message_id, query.message.chat_id
    ):
        return None
    db = context.application.bot_data["db"]
    if selector.get("binding") != _trade_session(context, db):
        return None
    draft = context.user_data.get("trade_draft")
    if kind == "target" and (not draft or selector.get("draft_id") != draft.get("id")):
        return None
    try:
        index = int(parts[2])
        if str(index) != parts[2] or index < 0:
            return None
        return selector["countries"][index]
    except (ValueError, IndexError, KeyError):
        return None


def _trade_session(context, db):
    manager = database_manager(context)
    return (id(db), getattr(manager, "generation", None), getattr(db, "database_mode", "normal"))


def _draft_current(context, db, draft, actor_id, *, require_access=True):
    snapshot = db.snapshot()
    binding = context.user_data.get("trade_binding")
    return bool(draft and draft.get("actor") == actor_id
                and (binding is None or binding == _trade_session(context, db))
                and is_registered_player(snapshot, actor_id)
                and player_controls_country(snapshot, actor_id, draft.get("origin"))
                and draft.get("target") in snapshot.get("countries", {})
                and (not require_access or all(trade_access(snapshot["countries"][name])
                        for name in (draft["origin"], draft["target"]))))


def _draft_markup(context, draft, markup, *, page=0):
    """Keep the existing picker/routes, issuing short view-bound action tokens."""
    token = token_urlsafe(8)
    ui = {"token": token, "draft": deepcopy(draft), "actions": {}, "page": page,
          "message": deepcopy(context.user_data.get("trade_message"))}
    rows = []
    for row in markup.inline_keyboard:
        buttons = []
        for button in row:
            index = str(len(ui["actions"]))
            ui["actions"][index] = button.callback_data.split(":", 3)[1:]
            buttons.append(InlineKeyboardButton(button.text[:100], callback_data=f"trade:draft:{token}:{index}"))
        rows.append(buttons)
    context.user_data["trade_ui"] = ui
    return InlineKeyboardMarkup(rows)


async def handle_trade_actions(query, parts: List[str], context, config: BotConfig, db: Database) -> None:
    action = parts[0]
    snapshot = db.snapshot()
    user_id = query.from_user.id
    owned = player_countries(snapshot, user_id) if is_registered_player(snapshot, user_id) else ()
    owned = tuple(country for country in owned if country in snapshot.get("countries", {}))
    draft = context.user_data.get("trade_draft")
    translate = _get_translator(context, user_id)

    if action == "draft":
        ui = context.user_data.get("trade_ui", {})
        if (len(parts) != 3 or parts[1] != ui.get("token")
                or parts[2] not in ui.get("actions", {}) or ui.get("draft") != draft
                or ui.get("message") != {"chat_id": query.message.chat_id, "message_id": query.message.message_id}
                or not draft or draft.get("actor") != user_id
                or context.user_data.get("trade_binding") not in (None, _trade_session(context, db))):
            await query.answer(_bounded_plain_text(translate("trade_errors", "stale_selection"), 200), show_alert=True)
            return
        parts = ui["actions"][parts[2]]
        action = parts[0]
    elif action in {"type", "remove", "send", "cancel", "page"} and context.user_data.get("trade_ui"):
        await query.answer(_bounded_plain_text(translate("trade_errors", "stale_selection"), 200), show_alert=True)
        return

    if action in {"type", "add", "resource", "remove", "send", "creation", "page"}:
        if not _draft_current(context, db, draft, user_id, require_access=action not in {"send", "creation", "page"}):
            context.user_data.pop("awaiting_amount", None)
            await query.answer(_bounded_plain_text(translate("trade_errors", "draft_invalid"), 200), show_alert=True)
            return
        context.user_data.pop("awaiting_amount", None)

    if action == "page":
        if len(parts) != 2 or not parts[1].isascii() or not parts[1].isdecimal():
            await query.answer(_bounded_plain_text(translate("trade_errors", "stale_selection"), 200), show_alert=True)
            return
        await show_trade_creation(query, context, draft, translate, page=int(parts[1]))
        return

    if action == "remove" and len(parts) == 3:
        side, resource = parts[1:]
        if side in {"from", "to"}:
            draft["offer_from" if side == "from" else "offer_to"].pop(resource, None)
        await show_trade_creation(query, context, draft, translate)
        return

    if action == "start":
        context.user_data.pop("trade_draft", None)
        context.user_data.pop("trade_ui", None)
        context.user_data.pop("trade_binding", None)
        context.user_data.pop("awaiting_amount", None)
        if not owned:
            await query.edit_message_text(
                translate(
                    "trade",
                    "must_have_country",
                    default="You must belong to a country to create trades.",
                ),
                reply_markup=trades_menu(translate),
            )
            return
        if len(owned) == 1 and not trade_access(snapshot["countries"][owned[0]]):
            await _blocked_selection(query, context, snapshot, owned[0], "origin", list(owned), translate)
            return
        if len(owned) > 1:
            await query.edit_message_text(
                translate("trade", "select_origin", default="From which country are you sending the trade?"),
                reply_markup=_selector(context, query, list(owned), "origin", translate, snapshot=snapshot),
            )
            return
        draft = ensure_trade_draft(context, user_id, owned[0])
        countries = [name for name in snapshot.get("countries", {}) if name != owned[0]]
        if not countries:
            await query.edit_message_text(
                translate(
                    "trade",
                    "no_countries",
                    default="📭 No other countries available for trading.",
                ),
                reply_markup=trades_menu(translate),
            )
            return
        await query.edit_message_text(
            translate(
                "trade",
                "select_country",
                default="🤝 Select a Country to Trade With:",
            ),
            reply_markup=_selector(context, query, countries, "target", translate, snapshot=snapshot),
        )
        return

    if action == "origin":
        country = _resolve_selector(context, query, parts, "origin")
        if country is None or not player_controls_country(snapshot, user_id, country):
            await query.answer(translate("trade_errors", "stale_selection", default="This selection has expired. Start again."), show_alert=True)
            return
        if not trade_access(snapshot["countries"][country]):
            await _blocked_selection(query, context, snapshot, country, "origin", list(owned), translate)
            return
        draft = ensure_trade_draft(context, user_id, country)
        countries = [name for name in snapshot.get("countries", {}) if name != country]
        if not countries:
            await query.edit_message_text(translate("trade", "no_countries", default="📭 No other countries available for trading."), reply_markup=trades_menu(translate))
            return
        await query.edit_message_text(
            translate("trade", "select_country", default="🤝 Select a Country to Trade With:"),
            reply_markup=_selector(context, query, countries, "target", translate, snapshot=snapshot),
        )
        return

    if action == "target" and len(parts) > 1:
        if not draft:
            await query.edit_message_text(
                translate(
                    "trade",
                    "unable_to_start",
                    default="Unable to start trade. Try again from the trades menu.",
                )
            )
            return
        target_country = _resolve_selector(context, query, parts, "target")
        if (target_country is None or target_country not in snapshot.get("countries", {})
                or target_country == draft.get("origin") or draft.get("actor") != user_id
                or draft.get("origin") not in owned):
            await query.answer(translate("trade_errors", "stale_selection", default="This selection has expired. Start again."), show_alert=True)
            return
        if not trade_access(snapshot["countries"][target_country]):
            countries = [name for name in snapshot["countries"] if name != draft["origin"]]
            await _blocked_selection(query, context, snapshot, target_country, "target", countries, translate)
            return
        draft["target"] = target_country
        draft["offer_from"] = defaultdict(int)
        draft["offer_to"] = defaultdict(int)
        await show_trade_creation(query, context, draft, translate)
        return

    if action == "creation":
        if not draft or not draft.get("target"):
            await query.edit_message_text(
                translate("trade", "no_trade", default="No trade in progress."),
                reply_markup=trades_menu(translate),
            )
            return
        await show_trade_creation(query, context, draft, translate)
        return

    if action == "type":
        if not draft:
            await query.answer(
                translate("trade", "no_trade", default="No trade in progress."),
                show_alert=True,
            )
            return
        trade_types = ["silent", "standard", "peace"]
        current_type = (draft.get("type") or "silent").lower()
        try:
            current_index = trade_types.index(current_type)
        except ValueError:
            current_index = 0
        draft["type"] = trade_types[(current_index + 1) % len(trade_types)]
        await show_trade_creation(query, context, draft, translate)
        return

    if action == "open" and len(parts) > 1:
        trade_id = parts[1]
        trade_record = snapshot.get("trades", {}).get(trade_id)
        if not trade_record:
            await query.answer(
                translate(
                    "trade_errors",
                    "trade_missing",
                    default="Trade no longer exists",
                ),
                show_alert=True,
            )
            return

        trade = trade_from_record(trade_record)
        sides = participating_signature_sides(snapshot, trade, user_id)
        terminal_actions = peace_offer_actions(snapshot, trade, user_id)
        if not sides and not terminal_actions:
            await query.answer(
                translate(
                    "trade_errors",
                    "not_part_of_trade",
                    default="You are not part of this trade.",
                ),
                show_alert=True,
            )
            return

        user_signature = bool(sides) and all(trade.signatures[country][user_id] for country in sides)

        players_lookup = _collect_player_names(snapshot)
        country_flags = _collect_country_flags(snapshot)
        emoji_map = _resource_emojis(context)
        player_buttons = signature_buttons(trade.signatures, players_lookup)

        summary_text = format_trade_summary(
            trade,
            country_flags=country_flags,
            player_names=players_lookup,
            resource_emojis=emoji_map,
            translator=translate,
        ) + _blocked_trade_notice(snapshot, trade, translate)
        chat_id = query.message.chat_id if query.message else query.from_user.id
        message = await context.bot.send_message(
            chat_id=chat_id,
            text=summary_text,
            reply_markup=trade_notification_keyboard(
                trade.trade_id,
                user_signature,
                player_buttons,
                translate,
                can_sign=bool(sides),
                peace_actions=terminal_actions,
            ),
        )

        notification_entry = {"chat_id": message.chat.id, "message_id": message.message_id}
        TradeService(db).add_notification(trade.trade_id, **notification_entry)

        await query.answer()
        return

    if action == "add" and len(parts) > 1:
        if len(parts) not in {2, 3} or (len(parts) == 3 and (not parts[2].isascii() or not parts[2].isdecimal())):
            await query.answer(_bounded_plain_text(translate("trade_errors", "stale_selection"), 200), show_alert=True)
            return
        side = parts[1]
        if side not in {"from", "to"}:
            await query.answer(translate("trade_errors", "invalid_resource", default="Invalid resource"), show_alert=True)
            return
        if not draft or not draft.get("target"):
            await query.edit_message_text(
                translate(
                    "trade",
                    "start_from_menu",
                    default="Start a trade first from the trades menu.",
                )
            )
            return
        context.user_data["trade_message"] = {
            "chat_id": query.message.chat_id,
            "message_id": query.message.message_id,
        }
        await query.edit_message_text(
            translate(
                "trade",
                "select_resource_side",
                default=f"📦 Select Resource for Side {'1' if side == 'from' else '2'}:",
                side=1 if side == "from" else 2,
            ),
            reply_markup=_draft_markup(context, draft, tradable_resource_keyboard(
                side,
                resource_emojis=_resource_emojis(context),
                resources=_tradable_resources(context),
                translate=translate,
                offers=draft.get("offer_from" if side == "from" else "offer_to"),
                page=int(parts[2]) if len(parts) > 2 else 0,
            )),
        )
        return

    if action == "resource" and len(parts) > 2:
        side, resource = parts[1], parts[2]
        allowed_resources = set(_tradable_resources(context))
        if side not in {"from", "to"} or not draft or not draft.get("target") or resource not in allowed_resources:
            await query.answer(
                translate(
                    "trade_errors",
                    "invalid_resource",
                    default="Invalid resource",
                )
            )
            return
        if draft.get("actor") != user_id or draft.get("origin") not in owned:
            context.user_data.pop("awaiting_amount", None)
            await query.answer(_bounded_plain_text(translate("trade_errors", "draft_invalid"), 200), show_alert=True)
            return
        country_name = draft["origin"] if side == "from" else draft["target"]
        resource_label = escape(format_resource_label(resource, _resource_emojis(context), translator=translate))
        prompt = translate(
            "trade", "input_amount_side", country=escape(campaign_text(country_name, translate)),
            side=1 if side == "from" else 2, resource=resource_label,
        )
        if side == "from":
            available = regular_balance(snapshot["countries"][country_name], resource)
            prompt += "\n" + translate(
                "trade", "input_amount_regular",
                country=escape(campaign_text(country_name, translate)), available=available, resource=resource_label,
            )
        prompt += "\n" + translate("trade", "edit_amount", amount=draft["offer_from" if side == "from" else "offer_to"].get(resource, 0))
        if side == "to":
            prompt += "\n" + translate("trade", "recipient_unverified")
        text = _trade_draft_description(context, draft, translate) + "\n\n━━━━━━━━━━\n" + prompt
        if len(text.encode("utf-16-le")) // 2 > 4096:
            context.user_data.pop("awaiting_amount", None)
            await query.answer(_bounded_plain_text(translate("trade_errors", "draft_invalid"), 200), show_alert=True)
            return
        context.user_data["awaiting_amount"] = {"side": side, "resource": resource, "draft_id": draft.get("id") if draft else None, "actor": user_id, "expected": deepcopy(draft), "binding": _trade_session(context, db)}
        context.user_data["trade_message"] = {
            "chat_id": query.message.chat_id,
            "message_id": query.message.message_id,
        }
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=_draft_markup(context, draft, InlineKeyboardMarkup([
                [InlineKeyboardButton(translate("trade", "remove_amount"), callback_data=f"trade:remove:{side}:{resource}")],
                [InlineKeyboardButton(translate("general", "back"), callback_data="trade:creation")],
                [InlineKeyboardButton(translate("general", "cancel"), callback_data="trade:cancel")],
            ])),
        )
        return

    if action == "send":
        await finalize_trade(query, context, config, db, draft, translate)
        return

    if action == "cancel":
        context.user_data.pop("trade_draft", None)
        context.user_data.pop("awaiting_amount", None)
        context.user_data.pop("trade_message", None)
        context.user_data.pop("trade_ui", None)
        context.user_data.pop("trade_binding", None)
        await query.edit_message_text(
            translate("trade", "cancelled", default="❌ Trade creation cancelled."),
            reply_markup=trades_menu(translate),
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "list":
        await show_current_trades(query, context, snapshot)
        return

    if action in {"sign", "revoke"} and len(parts) > 1:
        trade_id = parts[1]
        await set_trade_signature(query, context, config, db, trade_id, signed=action == "sign")
        return

    if action in {"reject", "withdraw"} and len(parts) == 2:
        await terminate_peace_offer(query, context, db, parts[1], action=action)
        return

    if action == "noop":
        await query.answer(
            translate(
                "trade_errors",
                "status_only",
                default="Status only",
            ),
            show_alert=False,
        )
        return


def _trade_send_enabled(draft: Optional[Dict]) -> bool:
    if not draft or not draft.get("target"):
        return False
    return valid_trade_offers(draft.get("offer_from"), draft.get("offer_to"), draft.get("type", "silent"))


def _trade_draft_description(
    context, draft: Dict, translate: Optional[Translator] = None
) -> str:
    translator = translate

    def _resolve(context_key: str, key: str, default: str) -> str:
        if translator:
            value = translator(context_key, key, default=default)
            if value:
                return value
        return default

    origin_key = draft.get("origin")
    target_key = draft.get("target")
    origin = origin_key or _resolve("trade_draft", "unknown_country", "Unknown")
    target = target_key or _resolve("trade_draft", "unknown_country", "Unknown")
    flags: Dict[str, str] = {}
    db: Optional[Database] = context.application.bot_data.get("db") if context.application else None
    if db:
        snapshot = db.snapshot()
        flags = _collect_country_flags(snapshot)
        blocked = [name for name in (origin_key, target_key)
                   if name in snapshot.get("countries", {})
                   and not trade_access(snapshot["countries"][name])]
    else:
        blocked = []
    header_title = _resolve("trade_draft", "heading", "🤝 Trade Draft")
    header_line_template = _resolve(
        "trade_draft",
        "countries_line",
        "{origin_flag} <b>{origin}</b> ⇄ {target_flag} <b>{target}</b>",
    )
    header_line = header_line_template.format(
        origin_flag=escape(flags.get(origin_key, "🏳️")),
        origin=escape(campaign_text(origin, translator)),
        target_flag=escape(flags.get(target_key, "🏳️")),
        target=escape(campaign_text(target, translator)),
    )
    header = f"{header_title}\n{header_line}"
    trade_type = (draft.get("type") or "silent").lower()
    if trade_type == "peace":
        type_label = _resolve("trade_draft", "type_peace", "🕊️ Peace deal")
    elif trade_type == "silent":
        type_label = _resolve("trade_draft", "type_silent", "🤫 Silent trade")
    else:
        type_label = _resolve("trade_draft", "type_standard", "🤝 Standard trade")
    header = f"{header}\n{type_label}"
    offer_text = format_trade_offer(
        draft.get("offer_from", {}),
        draft.get("offer_to", {}),
        from_country=origin,
        to_country=target,
        country_flags=flags,
        resource_emojis=_resource_emojis(context),
        translator=translator,
        html_escape=True,
    )
    notice = ("\n\n" + _resolve("trade_draft", "blocked_notice",
              "⛔ {countries} cannot trade. An Admin can restore access.").format(
                  countries=", ".join(escape(campaign_text(name, translator)) for name in blocked))) if blocked else ""
    return f"{header}{notice}\n\n{offer_text}"


async def show_trade_creation(
    query, context, draft: Dict, translate: Optional[Translator] = None, *, page=0
) -> None:
    translator = translate or _get_translator(
        context, query.from_user.id if query and query.from_user else None
    )
    context.user_data.pop("awaiting_amount", None)
    context.user_data["trade_message"] = {
        "chat_id": query.message.chat_id, "message_id": query.message.message_id,
    }
    description, markup = _creation_view(context, draft, translator, page=page)
    await query.edit_message_text(description, parse_mode=ParseMode.HTML, reply_markup=markup)


def _creation_view(context, draft, translate, *, page=0):
    pages = paginate_html(_trade_draft_description(context, draft, translate), limit=1800)
    page = max(0, min(page, len(pages) - 1))
    rows = list(trade_creation_keyboard(
        send_enabled=_trade_send_enabled(draft), translate=translate,
        trade_type=draft.get("type", "silent")).inline_keyboard)
    if len(pages) > 1:
        rows.append([InlineKeyboardButton(str(p + 1), callback_data=f"trade:page:{p}")
                     for p in range(max(0, page - 1), min(len(pages), page + 2))])
    return pages[page], _draft_markup(context, draft, InlineKeyboardMarkup(rows), page=page)



async def finalize_trade(
    query,
    context,
    config: BotConfig,
    db: Database,
    draft: Optional[Dict],
    translate: Optional[Translator] = None,
) -> None:
    translator = translate or _get_translator(context, query.from_user.id)
    if not draft or not draft.get("target"):
        await query.edit_message_text(
            translator("trade", "no_trade", default="No trade in progress."),
            reply_markup=trades_menu(translator),
        )
        return

    if not _trade_send_enabled(draft):
        await query.answer(
            translator(
                "trade_errors",
                "draft_incomplete",
                default="Add resources before sending the trade.",
            )
        )
        return

    user_id = query.from_user.id
    origin_country = draft.get("origin")
    target_country = draft.get("target")
    if not origin_country or not target_country:
        await query.edit_message_text(
            translator("trade", "incomplete", default="Incomplete trade information."),
            reply_markup=trades_menu(translator),
        )
        return

    try:
        if not _draft_current(context, db, draft, user_id, require_access=False):
            raise ValueError("invalid_actor")
        trade = TradeService(db).create(
            from_country=origin_country,
            to_country=target_country,
            offer_from=draft["offer_from"],
            offer_to=draft["offer_to"],
            trade_type=draft.get("type", "silent"),
            timeout_seconds=config.trade_timeout_seconds,
            actor_user_id=user_id,
        )
    except ValueError as exc:
        if str(exc) == "trade_blocked":
            message = translator("trade_errors", "trade_blocked", default="Trade access is blocked for one of these countries. An Admin can restore access.")
        elif str(exc) == "empty_electorate":
            message = translator(
                "trade_errors", "empty_electorate",
                default="Trade cannot be created: a country has no signing controllers.",
            )
        else:
            message = translator(
                "trade_errors", "draft_invalid",
                default="Trade draft is no longer valid. Start again.",
            )
        await query.answer(message, show_alert=True)
        if str(exc) == "trade_blocked":
            await show_trade_creation(query, context, draft, translator)
        return
    trade_id = trade.trade_id
    context.user_data.pop("trade_draft", None)
    context.user_data.pop("awaiting_amount", None)
    context.user_data.pop("trade_message", None)
    context.user_data.pop("trade_ui", None)
    context.user_data.pop("trade_binding", None)

    await query.edit_message_text(
        translator(
            "trade",
            "trade_sent",
            default=f"📨 Trade #{trade_id} sent to {target_country}.",
            trade_id=trade_id,
            target=target_country,
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=trades_menu(translator),
    )

    await broadcast_trade(context, trade, db.snapshot())
    schedule_trade_timeout(context, trade_id, max(0, trade.expires_at - time.time()))


async def broadcast_trade(context, trade: Trade, snapshot: Dict) -> None:
    db: Database = context.application.bot_data["db"]
    players_lookup = _collect_player_names(snapshot)
    country_flags = _collect_country_flags(snapshot)
    emoji_map = _resource_emojis(context)

    for player_id in sorted({pid for players in trade.signatures.values() for pid in players}):
        current_record = db.snapshot().get("trades", {}).get(trade.trade_id)
        if current_record is None:
            break
        current_trade = trade_from_record(current_record)
        try:
            translator = _get_translator(context, player_id)
            summary_text = format_trade_summary(
                current_trade,
                country_flags=country_flags,
                player_names=players_lookup,
                resource_emojis=emoji_map,
                translator=translator,
            ) + _blocked_trade_notice(db.snapshot(), current_trade, translator)
            message = await context.bot.send_message(
                chat_id=player_id,
                text=summary_text,
                reply_markup=trade_notification_keyboard(
                    trade.trade_id,
                    all(players[player_id] for players in current_trade.signatures.values() if player_id in players),
                    signature_buttons(current_trade.signatures, players_lookup),
                    translator,
                    peace_actions=peace_offer_actions(db.snapshot(), current_trade, player_id),
                ),
            )
            TradeService(db).add_notification(trade.trade_id, chat_id=message.chat.id, message_id=message.message_id)
        except Exception as exc:  # pragma: no cover - best effort notification
            logger.warning("Failed to notify player %s: %s", player_id, exc)



async def broadcast_standard_trades(context, db: Database, snapshot: Dict) -> None:
    players_lookup = _collect_player_names(snapshot)
    country_flags = _collect_country_flags(snapshot)
    emoji_map = _resource_emojis(context)
    trades = snapshot.get("trades", {}) if isinstance(snapshot, dict) else {}
    settings = snapshot.get("settings", {}) if isinstance(snapshot, dict) else {}
    pending_records = settings.get("pending_trade_broadcasts", [])
    if not isinstance(pending_records, list):
        pending_records = []
    trade_ids = set(trades.keys())
    pending_to_archive: List[Dict[str, Any]] = []
    pending_remove_ids: set[str] = set()
    for pending_record in pending_records:
        if not isinstance(pending_record, dict):
            continue
        trade_id = pending_record.get("trade_id")
        if not trade_id:
            continue
        if trade_id in trade_ids:
            pending_remove_ids.add(trade_id)
            continue
        trade = trade_from_record(pending_record)
        if trade.trade_type != "standard":
            pending_remove_ids.add(trade_id)
            continue
        if trade.broadcasted_at is not None:
            pending_remove_ids.add(trade_id)
            pending_to_archive.append(trade_to_record(trade))
            continue
        async def send_trade(player_id: int) -> None:
            translator = _get_translator(context, player_id)
            summary_text = format_trade_summary(
                trade,
                country_flags=country_flags,
                player_names=players_lookup,
                resource_emojis=emoji_map,
                translator=translator,
            )
            await context.bot.send_message(chat_id=player_id, text=summary_text)

        await _broadcast_to_all_players(
            context,
            db,
            send_trade,
            label=f"trade {trade.trade_id}",
        )
        trade.broadcasted_at = time.time()
        pending_remove_ids.add(trade_id)
        pending_to_archive.append(trade_to_record(trade))
    for trade_record in trades.values():
        trade = trade_from_record(trade_record)
        if trade.trade_type != "standard":
            continue
        if trade.broadcasted_at is not None:
            continue
        async def send_trade(player_id: int) -> None:
            translator = _get_translator(context, player_id)
            summary_text = format_trade_summary(
                trade,
                country_flags=country_flags,
                player_names=players_lookup,
                resource_emojis=emoji_map,
                translator=translator,
            )
            await context.bot.send_message(chat_id=player_id, text=summary_text)

        await _broadcast_to_all_players(
            context,
            db,
            send_trade,
            label=f"trade {trade.trade_id}",
        )
        trade.broadcasted_at = time.time()
        TradeService(db).mark_broadcasted(trade.trade_id, trade.broadcasted_at)
    if pending_remove_ids or pending_to_archive:
        def mutator(data: Dict[str, Dict]) -> None:
            settings_data = data.setdefault("settings", {})
            existing_pending = settings_data.get("pending_trade_broadcasts", [])
            if not isinstance(existing_pending, list):
                existing_pending = []
            remaining_pending = []
            for entry in existing_pending:
                if isinstance(entry, dict) and entry.get("trade_id") in pending_remove_ids:
                    continue
                remaining_pending.append(entry)
            settings_data["pending_trade_broadcasts"] = remaining_pending
            if pending_to_archive:
                history = data.setdefault("trade_history", [])
                if not isinstance(history, list):
                    history = []
                    data["trade_history"] = history
                archived_ids = {entry.get("trade_id") for entry in history if isinstance(entry, dict)}
                current_pending_ids = {
                    entry.get("trade_id") for entry in existing_pending if isinstance(entry, dict)
                }
                for entry in pending_to_archive:
                    trade_id = entry.get("trade_id")
                    if trade_id in current_pending_ids and trade_id not in archived_ids:
                        history.append(entry)
                        archived_ids.add(trade_id)

        db.update(mutator)


def schedule_trade_timeout(context, trade_id: str, timeout: float) -> None:
    data = {"trade_id": trade_id}
    manager = database_manager(context)
    if manager is not None:
        data["database_generation"] = manager.generation
    # PTB starts its updater before the queue; expiry must survive that delay.
    context.job_queue.run_once(
        trade_timeout_job, when=timeout, data=data,
        job_kwargs={"misfire_grace_time": None},
    )


def reschedule_trade_timeouts(context) -> None:
    manager = database_manager(context)
    if manager is None or context.job_queue is None:
        return
    for job in context.job_queue.jobs():
        if isinstance(job.data, dict) and "trade_id" in job.data:
            job.schedule_removal()
    for entry, (trade_id, record) in enumerate(
        manager.active.snapshot().get("trades", {}).items(), start=1
    ):
        now = time.time()
        queue_now = datetime.now(context.job_queue.scheduler.timezone)
        try:
            # The legacy parser accepts numeric strings but defaults missing expiry
            # to now. Restoring a timer must never invent a persisted deadline.
            if not isinstance(record, dict) or isinstance(record["expires_at"], bool):
                raise ValueError
            trade = trade_from_record(record)
            if not isfinite(trade.expires_at):
                raise ValueError
            timeout = max(0, trade.expires_at - now)
            # PTB converts relative seconds to a datetime before adding the job.
            # Even finite timestamps can exceed timedelta/datetime's range.
            queue_now + timedelta(seconds=timeout)
        except (KeyError, TypeError, ValueError, OverflowError):
            # IDs, values and parser exception text can contain private data.
            logger.warning(
                "Skipping timeout for persisted trade entry %d: malformed record or "
                "missing/invalid/unusable expiry deadline; record left unchanged", entry,
            )
            continue
        # Queue/infrastructure failures remain visible outside record validation.
        schedule_trade_timeout(context, trade_id, timeout)


@serialized_database_update
async def trade_timeout_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    manager = database_manager(context)
    if manager is not None and context.job.data.get("database_generation") != manager.generation:
        return
    trade_id = context.job.data["trade_id"]
    db: Database = context.application.bot_data["db"]
    trade = TradeService(db).expire(trade_id)
    if not trade:
        return
    await notify_trade_state(
        context,
        trade,
        "timeout_expired",
        default="Trade expired without all signatures.",
    )


async def notify_trade_state(
    context,
    trade: Trade,
    message_key: str,
    *,
    default: str,
    **kwargs,
) -> None:
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    players_lookup = _collect_player_names(snapshot)
    country_flags = _collect_country_flags(snapshot)
    emoji_map = _resource_emojis(context)
    for notification in trade.notifications:
        try:
            translator = _get_translator(context, notification["chat_id"])
            localized = translator(
                "trade_notifications",
                message_key,
                default=default,
                **kwargs,
            )
            message = localized or default
            summary_text = format_trade_summary(
                trade,
                country_flags=country_flags,
                player_names=players_lookup,
                resource_emojis=emoji_map,
                translator=translator,
            )
            text = f"{summary_text}\n\n{message}"
            if message_key in {"rejected", "withdrawn"} and len(text.encode("utf-16-le")) > 4096 * 2:
                # Keep the terminal outcome visible even if names or overrides
                # have grown since the original offer was delivered.
                text = _bounded_plain_text(f"{message}\n\n{summary_text}", 4096)
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=text,
                reply_markup=None,
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to edit message for trade %s: %s", trade.trade_id, exc)


async def show_current_trades(query, context, snapshot: Dict) -> None:
    translate = _get_translator(context, query.from_user.id)
    owned_countries = player_countries(snapshot, query.from_user.id) if is_registered_player(snapshot, query.from_user.id) else ()
    if not owned_countries:
        await query.edit_message_text(
            translate(
                "trade",
                "not_in_country",
                default="🚫 You are not part of any country.",
            ),
            reply_markup=trades_menu(translate),
        )
        return

    relevant: List[Tuple[Trade, str]] = []
    country_flags = _collect_country_flags(snapshot)
    player_names = _collect_player_names(snapshot)
    emoji_map = _resource_emojis(context)
    for trade_record in snapshot.get("trades", {}).values():
        trade = trade_from_record(trade_record)
        if (participating_signature_sides(snapshot, trade, query.from_user.id)
                or peace_offer_actions(snapshot, trade, query.from_user.id)):
            relevant.append(
                (
                    trade,
                    format_trade_summary(
                        trade,
                        country_flags=country_flags,
                        player_names=player_names,
                        resource_emojis=emoji_map,
                        translator=translate,
                    ) + _blocked_trade_notice(snapshot, trade, translate),
                )
            )
    if not relevant:
        text = translate(
            "trade",
            "no_active_trades",
            default="📭 No active trades for your country.",
        )
        reply_markup = trades_menu(translate)
    else:
        summaries = [summary for _, summary in relevant]
        text = "\n\n".join(summaries)
        trade_buttons = [
            [
                InlineKeyboardButton(
                    text=translate(
                        "trade",
                        "open_trade",
                        default=f"Open Trade #{trade.trade_id}",
                        trade_id=trade.trade_id,
                    ),
                    callback_data=f"trade:open:{trade.trade_id}",
                )
            ]
            for trade, _ in relevant
        ]
        trade_buttons.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "trade",
                        "send_trade",
                        default="📨 Send Trade",
                    ),
                    callback_data="trade:start",
                )
            ]
        )
        trade_buttons.append(
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="menu:trades",
                )
            ]
        )
        reply_markup = InlineKeyboardMarkup(trade_buttons)
    await query.edit_message_text(text, reply_markup=reply_markup)


async def terminate_peace_offer(query, context, db: Database, trade_id: str, *, action: str) -> None:
    translate = _get_translator(context, query.from_user.id)
    result = TradeService(db).terminate_peace_offer(
        trade_id=trade_id, user_id=query.from_user.id, action=action,
    )
    if result.status in {"rejected", "withdrawn"}:
        await notify_trade_state(
            context, result.trade, result.status,
            default=("Peace offer rejected." if result.status == "rejected" else "Peace offer withdrawn."),
        )
        await query.answer(_bounded_plain_text(translate("trade_notifications", result.status), 200))
        return
    if result.status == "expired":
        await notify_trade_state(
            context, result.trade, "timeout_expired", default="Trade expired without all signatures.",
        )
    key = {
        "missing": "trade_missing", "expired": "trade_expired",
        "missing_country": "missing_country", "not_authorized": "peace_action_not_authorized",
        "not_peace": "not_peace", "invalid_action": "peace_action_not_authorized",
        "invalid_trade": "draft_invalid",
    }[result.status]
    await query.answer(_bounded_plain_text(translate("trade_errors", key), 200), show_alert=True)


async def set_trade_signature(query, context, config: BotConfig, db: Database, trade_id: str, *, signed: bool) -> None:
    translate = _get_translator(context, query.from_user.id)
    result = TradeService(db).set_signature(
        trade_id=trade_id, user_id=query.from_user.id, signed=signed,
        caps=_runtime_resource_caps(context, config, db),
    )
    if result.status == "expired" and result.trade is not None:
        await notify_trade_state(
            context, result.trade, "timeout_expired",
            default="Trade expired without all signatures.",
        )
    if result.status in {"missing", "expired"}:
        await query.answer(
            translate(
                "trade_errors",
                "trade_missing" if result.status == "missing" else "trade_expired",
                default="Trade no longer exists" if result.status == "missing" else "Trade expired",
            ),
            show_alert=True,
        )
        return

    if result.status in {"not_participant", "missing_country", "stale_electorate", "trade_blocked"}:
        key = {
            "not_participant": "not_part_of_trade",
            "missing_country": "missing_country",
            "stale_electorate": "stale_electorate",
            "trade_blocked": "trade_blocked_pending",
        }[result.status]
        default = {
            "not_participant": "You are not a current required signer for this trade.",
            "missing_country": "A trade country is missing.",
            "stale_electorate": "This trade has no valid signer list and cannot be completed.",
            "trade_blocked": "Trade is pending because a country cannot trade. Signatures remain; an Admin can restore access.",
        }[result.status]
        await query.answer(
            translate("trade_errors", key, default=default),
            show_alert=True,
        )
        if result.status == "trade_blocked":
            await show_current_trades(query, context, db.snapshot())
        return

    if result.execution is not None:
        await _report_execution(context, db, result.execution)
        await query.answer()
    else:
        await update_trade_notifications(context, result.trade)
        await query.answer(
            translate(
                "trade_notifications",
                "signature_updated",
                default="Signature updated",
            )
        )


async def update_trade_notifications(context, trade: Trade) -> None:
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    current_record = snapshot.get("trades", {}).get(trade.trade_id)
    if current_record is None:
        return
    trade = trade_from_record(current_record)
    players_lookup = _collect_player_names(snapshot)
    country_flags = _collect_country_flags(snapshot)
    emoji_map = _resource_emojis(context)
    for notification in trade.notifications:
        try:
            player_buttons = signature_buttons(trade.signatures, players_lookup)
            participant_sides = participating_signature_sides(snapshot, trade, notification["chat_id"])
            has_signed = bool(participant_sides) and all(
                trade.signatures[side][notification["chat_id"]] for side in participant_sides
            )
            translator = _get_translator(context, notification["chat_id"])
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=format_trade_summary(
                    trade,
                    country_flags=country_flags,
                    player_names=players_lookup,
                    resource_emojis=emoji_map,
                    translator=translator,
                ) + _blocked_trade_notice(snapshot, trade, translator),
                reply_markup=trade_notification_keyboard(
                    trade.trade_id, has_signed, player_buttons, translator,
                    can_sign=bool(participant_sides),
                    peace_actions=peace_offer_actions(snapshot, trade, notification["chat_id"]),
                ),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to refresh trade message %s: %s", trade.trade_id, exc)


async def execute_trade(context, config: BotConfig, db: Database, trade: Trade) -> None:
    execution = TradeService(db).execute(
        trade, caps=_runtime_resource_caps(context, config, db)
    )
    await _report_execution(context, db, execution)


async def _report_execution(context, db: Database, execution) -> None:
    trade = execution.trade
    if trade is None:
        return
    timestamp = time.time()
    actor = system_actor("trade_execution")
    trade_error = execution.status if execution.status != "success" else None
    if trade_error == "expired":
        await notify_trade_state(
            context, trade, "timeout_expired", default="Trade expired without all signatures.",
        )
        return
    if trade_error == "missing_country":
        log_game_event(
            "trade_execution_failed",
            actor=actor,
            metadata={
                "trade_id": trade.trade_id,
                "reason": "missing_country",
                "handler": "execute_trade",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        await notify_trade_state(
            context,
            trade,
            "missing_country",
            default="Trade failed due to missing country.",
        )
        return

    if trade_error == "no_resources_exchanged":
        log_game_event(
            "trade_execution_noop",
            actor=actor,
            metadata={
                "trade_id": trade.trade_id,
                "handler": "execute_trade",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        await notify_trade_state(
            context,
            trade,
            "no_resources_exchanged",
            default="Trade executed (no resources exchanged).",
        )
        return

    if trade_error == "insufficient_resources":
        log_game_event(
            "trade_execution_failed",
            actor=actor,
            metadata={
                "trade_id": trade.trade_id,
                "reason": "insufficient_resources",
                "handler": "execute_trade",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        await notify_trade_state(
            context,
            trade,
            "insufficient_resources",
            default="Trade failed because a country lacks offered resources.",
        )
        return
    if trade_error == "trade_blocked":
        await notify_trade_state(
            context, trade, "blocked_pending",
            default="Trade is pending because a country cannot trade. An Admin can restore access before expiry.",
        )
        return
    if trade_error:
        return
    before_states = execution.before
    after_states = execution.after
    war_end_info = execution.war_ended

    for country_name, role in (
        (trade.from_country, "from_country"),
        (trade.to_country, "to_country"),
    ):
        log_game_event(
            "trade_execution",
            actor=actor,
            target_country=country_name,
            resources_before=before_states.get(country_name, {}),
            resources_after=after_states.get(country_name, {}),
            metadata={
                "trade_id": trade.trade_id,
                "counterparty": trade.to_country if country_name == trade.from_country else trade.from_country,
                "offer_from": trade.offer_from,
                "offer_to": trade.offer_to,
                "role": role,
                "handler": "execute_trade",
            },
            timestamp=timestamp,
            logger=game_logger,
        )

    if war_end_info:
        log_game_event(
            "war_ended",
            actor=actor,
            metadata={
                "countries": war_end_info.get("countries", []),
                "reason": war_end_info.get("end_reason"),
                "trade_id": trade.trade_id,
            },
            timestamp=time.time(),
            logger=game_logger,
        )
        snapshot = db.snapshot()
        countries = snapshot.get("countries", {}) if isinstance(snapshot, dict) else {}

        async def send_war_end(player_id: int) -> None:
            translator = _get_translator(context, player_id)
            war_lines = _format_war_status_lines(
                [war_end_info], countries, translator
            )
            if not war_lines:
                return
            war_heading = translator(
                "country_view", "wars_heading", default="⚔️ War status"
            )
            await context.bot.send_message(
                chat_id=player_id,
                text="\n".join([war_heading, *war_lines]),
            )

        await _broadcast_to_all_players(
            context,
            db,
            send_war_end,
            label="war end",
        )
    if trade.trade_type == "peace":
        message_key = "executed_peace_war_ended" if war_end_info else "executed_peace"
        default_message = (
            "Peace deal executed; war concluded."
            if war_end_info
            else "Peace deal executed."
        )
        await notify_trade_state(
            context,
            trade,
            message_key,
            default=default_message,
        )
        return
    await notify_trade_state(
        context,
        trade,
        "executed_success",
        default="Trade executed successfully!",
    )


async def handle_trade_amount_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    awaiting = context.user_data.get("awaiting_amount")
    draft = context.user_data.get("trade_draft")
    if not awaiting or not draft:
        context.user_data.pop("awaiting_amount", None)
        return

    user_id = update.effective_user.id if update.effective_user else None
    if awaiting.get("draft_id") != draft.get("id") or draft.get("actor") != user_id or awaiting.get("actor") != user_id:
        context.user_data.pop("awaiting_amount", None)
        return
    translate = _get_translator(context, user_id)
    db = context.application.bot_data["db"]
    if (not _draft_current(context, db, draft, user_id)
            or (awaiting.get("expected") is not None and awaiting["expected"] != draft)
            or (awaiting.get("binding") is not None and awaiting["binding"] != _trade_session(context, db))
            or awaiting.get("side") not in {"from", "to"}
            or (getattr(update.message, "chat_id", None) is not None
                and context.user_data.get("trade_message", {}).get("chat_id") != update.message.chat_id)
            or awaiting.get("resource") not in set(_tradable_resources(context))):
        context.user_data.pop("awaiting_amount", None)
        await update.message.reply_text(translate("trade_errors", "draft_invalid"))
        return
    try:
        amount = int(update.message.text.strip())
    except (TypeError, ValueError):
        await update.message.reply_text(
            translate(
                "validation",
                "invalid_trade_amount",
                default="Please provide a valid integer amount.",
            )
        )
        return

    if amount <= 0:
        await update.message.reply_text(
            translate(
                "validation",
                "amount_positive",
                default="Amount must be positive.",
            )
        )
        return

    side = awaiting["side"]
    resource = awaiting["resource"]
    offer_key = "offer_from" if side == "from" else "offer_to"
    draft[offer_key][resource] = amount
    context.user_data.pop("awaiting_amount", None)
    context.user_data.pop("trade_ui", None)
    side_label = "1" if side == "from" else "2"
    resource_label = format_resource_label(
        resource,
        _resource_emojis(context),
        translator=translate,
    )
    await update.message.reply_text(
        _bounded_plain_text(translate(
            "trade_flow",
            "resource_added",
            default=f"Added {amount} {resource_label} to side {side_label}.",
            amount=amount,
            resource=resource,
            resource_label=resource_label,
            side=side_label,
        ), 3500)
    )

    message_info = context.user_data.get("trade_message")
    if message_info:
        description, markup = _creation_view(context, draft, translate)
        try:
            await context.bot.edit_message_text(
                chat_id=message_info["chat_id"],
                message_id=message_info["message_id"],
                text=description,
                parse_mode=ParseMode.HTML,
                reply_markup=markup,
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to refresh trade draft message: %s", exc)
