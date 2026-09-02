"""Player trade drafting, signatures, execution, and notification workflows."""
from __future__ import annotations

import logging
import time
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import ContextTypes

from ..application import TradeService
from ..config import BotConfig
from ..database import Database
from ..i18n import Translator
from ..keyboards import (
    countries_keyboard,
    signature_buttons,
    tradable_resource_keyboard,
    trade_creation_keyboard,
    trade_notification_keyboard,
    trades_menu,
)
from ..logging_utils import get_game_logger, log_game_event, system_actor
from ..models import Trade
from ..presentation import format_trade_summary
from ..utils import (
    format_resource_label,
    format_trade_offer,
    player_country,
    trade_from_record,
    trade_to_record,
)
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


def ensure_trade_draft(context, user_id: int, origin_country: Optional[str]) -> Optional[Dict]:
    draft = context.user_data.get("trade_draft")
    if not draft:
        if not origin_country:
            return None
        draft = {
            "origin": origin_country,
            "target": None,
            "offer_from": defaultdict(int),
            "offer_to": defaultdict(int),
            "type": "silent",
        }
        context.user_data["trade_draft"] = draft
    draft.setdefault("type", "silent")
    return draft


async def handle_trade_actions(query, parts: List[str], context, config: BotConfig, db: Database) -> None:
    action = parts[0]
    snapshot = db.snapshot()
    user_id = query.from_user.id
    origin_country = player_country(snapshot, user_id)
    draft = ensure_trade_draft(context, user_id, origin_country)
    translate = _get_translator(context, user_id)

    if action == "start":
        if not origin_country:
            await query.edit_message_text(
                translate(
                    "trade",
                    "must_have_country",
                    default="You must belong to a country to create trades.",
                ),
                reply_markup=trades_menu(translate),
            )
            return
        countries = [name for name in snapshot.get("countries", {}).keys() if name != origin_country]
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
            reply_markup=countries_keyboard(countries, "trade:target", translate),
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
        target_country = parts[1]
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
        if not origin_country or origin_country not in trade.signatures:
            await query.answer(
                translate(
                    "trade_errors",
                    "not_part_of_trade",
                    default="You are not part of this trade.",
                ),
                show_alert=True,
            )
            return

        user_signature: Optional[bool] = None
        for players in trade.signatures.values():
            if user_id in players:
                user_signature = players[user_id]
                break

        if user_signature is None:
            await query.answer(
                translate(
                    "trade_errors",
                    "not_part_of_trade",
                    default="You are not part of this trade.",
                ),
                show_alert=True,
            )
            return

        players_lookup = _collect_player_names(snapshot)
        country_flags = _collect_country_flags(snapshot)
        emoji_map = _resource_emojis(context)
        player_buttons = signature_buttons(
            {
                pid: signed
                for entries in trade.signatures.values()
                for pid, signed in entries.items()
            },
            players_lookup,
        )

        summary_text = format_trade_summary(
            trade,
            country_flags=country_flags,
            player_names=players_lookup,
            resource_emojis=emoji_map,
            translator=translate,
        )
        chat_id = query.message.chat_id if query.message else query.from_user.id
        message = await context.bot.send_message(
            chat_id=chat_id,
            text=summary_text,
            reply_markup=trade_notification_keyboard(
                trade.trade_id,
                user_signature,
                player_buttons,
                translate,
            ),
        )

        notification_entry = {"chat_id": message.chat.id, "message_id": message.message_id}
        if notification_entry not in trade.notifications:
            trade.notifications.append(notification_entry)
            db.upsert_trade(trade.trade_id, trade_to_record(trade))

        await query.answer()
        return

    if action == "add" and len(parts) > 1:
        side = parts[1]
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
            reply_markup=tradable_resource_keyboard(
                side,
                resource_emojis=_resource_emojis(context),
                resources=_tradable_resources(context),
                translate=translate,
            ),
        )
        return

    if action == "resource" and len(parts) > 2:
        side, resource = parts[1], parts[2]
        allowed_resources = set(_tradable_resources(context))
        if resource not in allowed_resources:
            await query.answer(
                translate(
                    "trade_errors",
                    "invalid_resource",
                    default="Invalid resource",
                )
            )
            return
        context.user_data["awaiting_amount"] = {"side": side, "resource": resource}
        context.user_data["trade_message"] = {
            "chat_id": query.message.chat_id,
            "message_id": query.message.message_id,
        }
        await query.edit_message_text(
            translate("trade", "input_amount", default="Input the amount"),
            parse_mode=ParseMode.HTML,
            reply_markup=None,
        )
        return

    if action == "send":
        await finalize_trade(query, context, config, db, draft, translate)
        return

    if action == "cancel":
        context.user_data.pop("trade_draft", None)
        context.user_data.pop("awaiting_amount", None)
        context.user_data.pop("trade_message", None)
        await query.edit_message_text(
            translate("trade", "cancelled", default="❌ Trade creation cancelled."),
            reply_markup=trades_menu(translate),
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "list":
        await show_current_trades(query, context, snapshot, origin_country)
        return

    if action == "sign" and len(parts) > 1:
        trade_id = parts[1]
        await toggle_trade_signature(query, context, config, db, trade_id)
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
    return bool(draft.get("offer_from")) or bool(draft.get("offer_to"))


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
    header_title = _resolve("trade_draft", "heading", "🤝 Trade Draft")
    header_line_template = _resolve(
        "trade_draft",
        "countries_line",
        "{origin_flag} <b>{origin}</b> ⇄ {target_flag} <b>{target}</b>",
    )
    header_line = header_line_template.format(
        origin_flag=flags.get(origin_key, "🏳️"),
        origin=origin,
        target_flag=flags.get(target_key, "🏳️"),
        target=target,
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
    )
    return f"{header}\n\n{offer_text}"


async def show_trade_creation(
    query, context, draft: Dict, translate: Optional[Translator] = None
) -> None:
    translator = translate or _get_translator(
        context, query.from_user.id if query and query.from_user else None
    )
    description = _trade_draft_description(context, draft, translator)
    await query.edit_message_text(
        description,
        parse_mode=ParseMode.HTML,
        reply_markup=trade_creation_keyboard(
            send_enabled=_trade_send_enabled(draft),
            translate=translator,
            trade_type=draft.get("type", "standard"),
        ),
    )
    context.user_data["trade_message"] = {
        "chat_id": query.message.chat_id,
        "message_id": query.message.message_id,
    }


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

    snapshot = db.snapshot()
    user_id = query.from_user.id
    origin_country = draft.get("origin")
    target_country = draft.get("target")
    if not origin_country or not target_country:
        await query.edit_message_text(
            translator("trade", "incomplete", default="Incomplete trade information."),
            reply_markup=trades_menu(translator),
        )
        return

    offer_from = {k: int(v) for k, v in draft.get("offer_from", {}).items() if int(v) > 0}
    offer_to = {k: int(v) for k, v in draft.get("offer_to", {}).items() if int(v) > 0}
    trade = TradeService(db).create(
        from_country=origin_country,
        to_country=target_country,
        offer_from=offer_from,
        offer_to=offer_to,
        trade_type=(draft.get("type") or "silent").lower(),
        timeout_seconds=config.trade_timeout_seconds,
    )
    trade_id = trade.trade_id
    context.user_data.pop("trade_draft", None)
    context.user_data.pop("awaiting_amount", None)
    context.user_data.pop("trade_message", None)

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

    await broadcast_trade(context, trade, snapshot)
    schedule_trade_timeout(context, trade_id, config.trade_timeout_seconds)


async def broadcast_trade(context, trade: Trade, snapshot: Dict) -> None:
    db: Database = context.application.bot_data["db"]
    players_lookup = _collect_player_names(snapshot)
    country_flags = _collect_country_flags(snapshot)
    emoji_map = _resource_emojis(context)

    for country, players in trade.signatures.items():
        player_buttons = signature_buttons(
            {
                pid: signed
                for entries in trade.signatures.values()
                for pid, signed in entries.items()
            },
            players_lookup,
        )
        for player_id in players.keys():
            try:
                translator = _get_translator(context, player_id)
                summary_text = format_trade_summary(
                    trade,
                    country_flags=country_flags,
                    player_names=players_lookup,
                    resource_emojis=emoji_map,
                    translator=translator,
                )
                message = await context.bot.send_message(
                    chat_id=player_id,
                    text=summary_text,
                    reply_markup=trade_notification_keyboard(
                        trade.trade_id,
                        players[player_id],
                        player_buttons,
                        translator,
                    ),
                )
                trade.notifications.append({"chat_id": message.chat.id, "message_id": message.message_id})
            except Exception as exc:  # pragma: no cover - best effort notification
                logger.warning("Failed to notify player %s: %s", player_id, exc)

    db.upsert_trade(trade.trade_id, trade_to_record(trade))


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
        db.upsert_trade(trade.trade_id, trade_to_record(trade))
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
                history.extend(pending_to_archive)

        db.update(mutator)


def schedule_trade_timeout(context, trade_id: str, timeout: int) -> None:
    context.job_queue.run_once(trade_timeout_job, when=timeout, data={"trade_id": trade_id})


async def trade_timeout_job(context: ContextTypes.DEFAULT_TYPE) -> None:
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
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=f"{summary_text}\n\n{message}",
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to edit message for trade %s: %s", trade.trade_id, exc)


async def show_current_trades(query, context, snapshot: Dict, origin_country: Optional[str]) -> None:
    translate = _get_translator(context, query.from_user.id)
    if not origin_country:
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
        if origin_country in trade_record.get("signatures", {}):
            trade = trade_from_record(trade_record)
            relevant.append(
                (
                    trade,
                    format_trade_summary(
                        trade,
                        country_flags=country_flags,
                        player_names=player_names,
                        resource_emojis=emoji_map,
                        translator=translate,
                    ),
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


async def toggle_trade_signature(query, context, config: BotConfig, db: Database, trade_id: str) -> None:
    snapshot = db.snapshot()
    trade_record = snapshot.get("trades", {}).get(trade_id)
    translate = _get_translator(context, query.from_user.id)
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
    user_id = query.from_user.id
    country = player_country(snapshot, user_id)
    if not country or country not in trade.signatures:
        await query.answer(
            translate(
                "trade_errors",
                "not_part_of_trade",
                default="You are not part of this trade.",
            ),
            show_alert=True,
        )
        return

    status, trade = TradeService(db).toggle_signature(
        trade_id=trade_id, user_id=user_id, country=country
    )
    if status != "signed" or trade is None:
        await query.answer(
            translate("trade_errors", "trade_missing", default="Trade no longer exists"),
            show_alert=True,
        )
        return

    await update_trade_notifications(context, trade)

    if trade.is_fully_signed():
        await execute_trade(context, config, db, trade)
    else:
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
    players_lookup = _collect_player_names(snapshot)
    country_flags = _collect_country_flags(snapshot)
    emoji_map = _resource_emojis(context)
    for notification in trade.notifications:
        try:
            player_buttons = signature_buttons(
                {
                    pid: signed
                    for entries in trade.signatures.values()
                    for pid, signed in entries.items()
                },
                players_lookup,
            )
            has_signed = False
            for country_players in trade.signatures.values():
                if notification["chat_id"] in country_players:
                    has_signed = country_players[notification["chat_id"]]
                    break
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
                ),
                reply_markup=trade_notification_keyboard(
                    trade.trade_id, has_signed, player_buttons, translator
                ),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to refresh trade message %s: %s", trade.trade_id, exc)


async def execute_trade(context, config: BotConfig, db: Database, trade: Trade) -> None:
    timestamp = time.time()
    actor = system_actor("trade_execution")
    execution = TradeService(db).execute(
        trade, caps=_runtime_resource_caps(context, config, db)
    )
    trade_error = execution.status if execution.status != "success" else None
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
    translate = _get_translator(context, user_id)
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
    side_label = "1" if side == "from" else "2"
    resource_label = format_resource_label(
        resource,
        _resource_emojis(context),
        translator=translate,
    )
    await update.message.reply_text(
        translate(
            "trade_flow",
            "resource_added",
            default=f"Added {amount} {resource_label} to side {side_label}.",
            amount=amount,
            resource=resource,
            resource_label=resource_label,
            side=side_label,
        )
    )

    message_info = context.user_data.get("trade_message")
    if message_info:
        description = _trade_draft_description(context, draft, translate)
        try:
            await context.bot.edit_message_text(
                chat_id=message_info["chat_id"],
                message_id=message_info["message_id"],
                text=description,
                parse_mode=ParseMode.HTML,
                reply_markup=trade_creation_keyboard(
                    send_enabled=_trade_send_enabled(draft),
                    translate=translate,
                    trade_type=draft.get("type", "standard"),
                ),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to refresh trade draft message: %s", exc)
