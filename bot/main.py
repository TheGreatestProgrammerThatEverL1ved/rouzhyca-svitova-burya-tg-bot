"""Entrypoint for the Telegram strategy bot."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ParseMode
from telegram.ext import (
    AIORateLimiter,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .config import BotConfig, load_config
from .database import Database
from .keyboards import (
    admin_panel_keyboard,
    countries_keyboard,
    main_menu,
    signature_buttons,
    trade_creation_keyboard,
    trade_notification_keyboard,
    tradable_resource_keyboard,
    trades_menu,
)
from .models import TRADABLE_RESOURCES, Trade
from .utils import (
    build_country,
    calculate_production,
    enforce_caps,
    format_trade_offer,
    player_country,
    trade_from_record,
    trade_to_record,
)


WELCOME_TEXT = (
    "<b>Welcome to the Strategy Bot!</b>\n"
    "Coordinate with your allies, negotiate trades, and manage your nation."
)

logger = logging.getLogger(__name__)


def build_application(config: BotConfig) -> Tuple[Database, "Application"]:  # type: ignore[name-defined]
    database = Database()
    application = (
        ApplicationBuilder()
        .token(config.bot_token)
        .rate_limiter(AIORateLimiter())
        .post_init(post_init)
        .build()
    )
    application.bot_data["config"] = config
    application.bot_data["db"] = database
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    return database, application


async def post_init(application) -> None:
    logger.info("Bot initialised with username %s", (await application.bot.get_me()).username)


def is_admin(user_id: int, config: BotConfig) -> bool:
    return user_id in config.admins


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]

    # Persist player name for future reference
    snapshot = db.snapshot()
    player_entry = snapshot.get("players", {}).get(str(user.id))
    if player_entry and player_entry.get("country"):
        db.assign_player(user.id, player_entry["country"], name=user.full_name)

    reply_markup = main_menu(is_admin(user.id, config))
    if update.message:
        await update.message.reply_text(WELCOME_TEXT, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    elif update.callback_query and update.callback_query.message:
        await update.callback_query.message.reply_text(
            WELCOME_TEXT, parse_mode=ParseMode.HTML, reply_markup=reply_markup
        )


async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    data = query.data or ""
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    user_id = query.from_user.id

    if data.startswith("menu:"):
        await handle_menu_actions(query, data.split(":", 1)[1], context, config, db)
        return

    if data.startswith("trade:"):
        await handle_trade_actions(query, data.split(":")[1:], context, config, db)
        return

    if data.startswith("admin:"):
        await handle_admin_actions(query, data.split(":", 1)[1], context, config, db)
        return


async def handle_menu_actions(query, action: str, context, config: BotConfig, db: Database) -> None:
    user_id = query.from_user.id
    if action in {"main", ""}:
        await query.edit_message_text(
            WELCOME_TEXT,
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu(is_admin(user_id, config)),
        )
        return

    if action == "my_country":
        await show_country_view(query, context, config, db)
        return

    if action == "trades":
        await query.edit_message_text(
            "🔁 Trade Hub", reply_markup=trades_menu(), parse_mode=ParseMode.HTML
        )
        return

    if action == "admin":
        if not is_admin(user_id, config):
            await query.edit_message_text("You are not an administrator.")
            return
        await query.edit_message_text(
            "🛠️ Admin Panel", reply_markup=admin_panel_keyboard(), parse_mode=ParseMode.HTML
        )
        return


async def show_country_view(query, context, config: BotConfig, db: Database) -> None:
    snapshot = db.snapshot()
    user_id = query.from_user.id
    country_name = player_country(snapshot, user_id)
    if not country_name:
        await query.edit_message_text(
            "You are not assigned to any country yet.",
            reply_markup=main_menu(is_admin(user_id, config)),
        )
        return

    country_record = snapshot["countries"][country_name]
    country = build_country(country_record)
    text = country.describe(snapshot.get("global_variables", {}))
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu(is_admin(user_id, config)),
    )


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
        }
        context.user_data["trade_draft"] = draft
    return draft


async def handle_trade_actions(query, parts: List[str], context, config: BotConfig, db: Database) -> None:
    action = parts[0]
    snapshot = db.snapshot()
    user_id = query.from_user.id
    origin_country = player_country(snapshot, user_id)
    draft = ensure_trade_draft(context, user_id, origin_country)

    if action == "start":
        if not origin_country:
            await query.edit_message_text(
                "You must belong to a country to create trades.",
                reply_markup=trades_menu(),
            )
            return
        countries = [name for name in snapshot.get("countries", {}).keys() if name != origin_country]
        if not countries:
            await query.edit_message_text(
                "📭 No other countries available for trading.", reply_markup=trades_menu()
            )
            return
        await query.edit_message_text(
            "🤝 Select a Country to Trade With:",
            reply_markup=countries_keyboard(countries, "trade:target"),
        )
        return

    if action == "target" and len(parts) > 1:
        if not draft:
            await query.edit_message_text("Unable to start trade. Try again from the trades menu.")
            return
        target_country = parts[1]
        draft["target"] = target_country
        draft["offer_from"] = defaultdict(int)
        draft["offer_to"] = defaultdict(int)
        await show_trade_creation(query, context, draft)
        return

    if action == "creation":
        if not draft or not draft.get("target"):
            await query.edit_message_text("No trade in progress.", reply_markup=trades_menu())
            return
        await show_trade_creation(query, context, draft)
        return

    if action == "add" and len(parts) > 1:
        side = parts[1]
        if not draft or not draft.get("target"):
            await query.edit_message_text("Start a trade first from the trades menu.")
            return
        context.user_data["trade_message"] = {
            "chat_id": query.message.chat_id,
            "message_id": query.message.message_id,
        }
        await query.edit_message_text(
            f"📦 Select Resource for Side {'1' if side == 'from' else '2'}:",
            reply_markup=tradable_resource_keyboard(side),
        )
        return

    if action == "resource" and len(parts) > 2:
        side, resource = parts[1], parts[2]
        if resource not in TRADABLE_RESOURCES:
            await query.answer("Invalid resource")
            return
        context.user_data["awaiting_amount"] = {"side": side, "resource": resource}
        context.user_data["trade_message"] = {
            "chat_id": query.message.chat_id,
            "message_id": query.message.message_id,
        }
        await query.answer("Send the amount as a message.", show_alert=True)
        return

    if action == "send":
        await finalize_trade(query, context, config, db, draft)
        return

    if action == "cancel":
        context.user_data.pop("trade_draft", None)
        context.user_data.pop("awaiting_amount", None)
        context.user_data.pop("trade_message", None)
        await query.edit_message_text(
            "❌ Trade creation cancelled.", reply_markup=trades_menu(), parse_mode=ParseMode.HTML
        )
        return

    if action == "list":
        await show_current_trades(query, snapshot, origin_country)
        return

    if action == "sign" and len(parts) > 1:
        trade_id = parts[1]
        await toggle_trade_signature(query, context, config, db, trade_id)
        return

    if action == "noop":
        await query.answer("Status only", show_alert=False)
        return


def _trade_send_enabled(draft: Optional[Dict]) -> bool:
    if not draft or not draft.get("target"):
        return False
    return bool(draft.get("offer_from")) or bool(draft.get("offer_to"))


async def show_trade_creation(query, context, draft: Dict) -> None:
    target = draft.get("target")
    origin = draft.get("origin")
    offer_from = draft.get("offer_from", {})
    offer_to = draft.get("offer_to", {})
    description = (
        f"Trade between <b>{origin}</b> and <b>{target}</b>\n\n"
        f"{format_trade_offer(offer_from, offer_to)}"
    )
    await query.edit_message_text(
        description,
        parse_mode=ParseMode.HTML,
        reply_markup=trade_creation_keyboard(send_enabled=_trade_send_enabled(draft)),
    )
    context.user_data["trade_message"] = {
        "chat_id": query.message.chat_id,
        "message_id": query.message.message_id,
    }


async def finalize_trade(query, context, config: BotConfig, db: Database, draft: Optional[Dict]) -> None:
    if not draft or not draft.get("target"):
        await query.edit_message_text("No trade in progress.", reply_markup=trades_menu())
        return

    if not _trade_send_enabled(draft):
        await query.answer("Add resources before sending the trade.")
        return

    snapshot = db.snapshot()
    user_id = query.from_user.id
    origin_country = draft.get("origin")
    target_country = draft.get("target")
    if not origin_country or not target_country:
        await query.edit_message_text("Incomplete trade information.", reply_markup=trades_menu())
        return

    trade_id = db.next_trade_id()
    offer_from = {k: int(v) for k, v in draft.get("offer_from", {}).items() if int(v) > 0}
    offer_to = {k: int(v) for k, v in draft.get("offer_to", {}).items() if int(v) > 0}
    players_from = db.list_players_for_country(origin_country)
    players_to = db.list_players_for_country(target_country)

    signatures = {
        origin_country: {pid: False for pid in players_from},
        target_country: {pid: False for pid in players_to},
    }

    now = time.time()
    trade = Trade(
        trade_id=trade_id,
        from_country=origin_country,
        to_country=target_country,
        offer_from=offer_from,
        offer_to=offer_to,
        signatures=signatures,
        created_at=now,
        expires_at=now + config.trade_timeout_seconds,
    )

    record = trade_to_record(trade)
    db.upsert_trade(trade_id, record)
    context.user_data.pop("trade_draft", None)
    context.user_data.pop("awaiting_amount", None)
    context.user_data.pop("trade_message", None)

    await query.edit_message_text(
        f"📨 Trade #{trade_id} sent to {target_country}.",
        parse_mode=ParseMode.HTML,
        reply_markup=trades_menu(),
    )

    await broadcast_trade(context, trade, snapshot)
    schedule_trade_timeout(context, trade_id, config.trade_timeout_seconds)


async def broadcast_trade(context, trade: Trade, snapshot: Dict) -> None:
    db: Database = context.application.bot_data["db"]
    players_lookup: Dict[int, str] = {}
    for pid, info in snapshot.get("players", {}).items():
        pid_int = int(pid)
        players_lookup[pid_int] = info.get("name") or info.get("username") or pid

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
                message = await context.bot.send_message(
                    chat_id=player_id,
                    text=trade.summary(),
                    reply_markup=trade_notification_keyboard(
                        trade.trade_id,
                        players[player_id],
                        player_buttons,
                    ),
                )
                trade.notifications.append({"chat_id": message.chat.id, "message_id": message.message_id})
            except Exception as exc:  # pragma: no cover - best effort notification
                logger.warning("Failed to notify player %s: %s", player_id, exc)

    db.upsert_trade(trade.trade_id, trade_to_record(trade))


def schedule_trade_timeout(context, trade_id: str, timeout: int) -> None:
    context.job_queue.run_once(trade_timeout_job, when=timeout, data={"trade_id": trade_id})


async def trade_timeout_job(context: ContextTypes.DEFAULT_TYPE) -> None:
    trade_id = context.job.data["trade_id"]
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    trade_record = snapshot.get("trades", {}).get(trade_id)
    if not trade_record:
        return
    trade = trade_from_record(trade_record)
    if trade.is_fully_signed():
        return

    db.delete_trade(trade_id)
    await notify_trade_state(context, trade, "Trade expired without all signatures.")


async def notify_trade_state(context, trade: Trade, message: str) -> None:
    for notification in trade.notifications:
        try:
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=f"{trade.summary()}\n\n{message}",
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to edit message for trade %s: %s", trade.trade_id, exc)


async def show_current_trades(query, snapshot: Dict, origin_country: Optional[str]) -> None:
    if not origin_country:
        await query.edit_message_text(
            "🚫 You are not part of any country.", reply_markup=trades_menu()
        )
        return

    relevant = []
    for trade_record in snapshot.get("trades", {}).values():
        if origin_country in trade_record.get("signatures", {}):
            trade = trade_from_record(trade_record)
            relevant.append(trade.summary())
    if not relevant:
        text = "📭 No active trades for your country."
    else:
        text = "\n\n".join(relevant)
    await query.edit_message_text(text, reply_markup=trades_menu())


async def toggle_trade_signature(query, context, config: BotConfig, db: Database, trade_id: str) -> None:
    snapshot = db.snapshot()
    trade_record = snapshot.get("trades", {}).get(trade_id)
    if not trade_record:
        await query.answer("Trade no longer exists", show_alert=True)
        return

    trade = trade_from_record(trade_record)
    user_id = query.from_user.id
    country = player_country(snapshot, user_id)
    if not country or country not in trade.signatures:
        await query.answer("You are not part of this trade.", show_alert=True)
        return

    current_state = trade.signatures[country].get(user_id, False)
    trade.mark_signature(user_id, country, not current_state)
    db.upsert_trade(trade.trade_id, trade_to_record(trade))

    await update_trade_notifications(context, trade)

    if trade.is_fully_signed():
        await execute_trade(context, config, db, trade)
    else:
        await query.answer("Signature updated")


async def update_trade_notifications(context, trade: Trade) -> None:
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    players_lookup: Dict[int, str] = {}
    for pid, info in snapshot.get("players", {}).items():
        pid_int = int(pid)
        players_lookup[pid_int] = info.get("name") or info.get("username") or pid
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
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=trade.summary(),
                reply_markup=trade_notification_keyboard(trade.trade_id, has_signed, player_buttons),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to refresh trade message %s: %s", trade.trade_id, exc)


async def execute_trade(context, config: BotConfig, db: Database, trade: Trade) -> None:
    snapshot = db.snapshot()
    from_country = snapshot["countries"].get(trade.from_country)
    to_country = snapshot["countries"].get(trade.to_country)
    if not from_country or not to_country:
        await notify_trade_state(context, trade, "Trade failed due to missing country.")
        db.delete_trade(trade.trade_id)
        return

    if not trade.offer_from and not trade.offer_to:
        await notify_trade_state(context, trade, "Trade executed (no resources exchanged).")
        db.delete_trade(trade.trade_id)
        return

    def has_enough(country: Dict[str, Dict[str, int]], offer: Dict[str, int]) -> bool:
        for resource, amount in offer.items():
            if country["resources"].get(resource, 0) < amount:
                return False
        return True

    if not has_enough(from_country, trade.offer_from) or not has_enough(to_country, trade.offer_to):
        await notify_trade_state(context, trade, "Trade failed because a country lacks offered resources.")
        db.delete_trade(trade.trade_id)
        return

    def mutator(data: Dict[str, Dict]) -> None:
        fc = data["countries"][trade.from_country]
        tc = data["countries"][trade.to_country]
        for resource, amount in trade.offer_from.items():
            fc["resources"][resource] = fc["resources"].get(resource, 0) - amount
            tc["resources"][resource] = tc["resources"].get(resource, 0) + amount
        for resource, amount in trade.offer_to.items():
            tc["resources"][resource] = tc["resources"].get(resource, 0) - amount
            fc["resources"][resource] = fc["resources"].get(resource, 0) + amount

    db.update(mutator)

    # Enforce caps
    snapshot = db.snapshot()
    for country_name in (trade.from_country, trade.to_country):
        country_record = snapshot["countries"].get(country_name)
        if not country_record:
            continue
        country_obj = build_country(country_record)
        enforce_caps(country_obj, config.resource_caps)
        db.update(
            lambda data, country=country_name, resources=country_obj.resources: data["countries"][country]["resources"].update(
                resources
            )
        )

    db.delete_trade(trade.trade_id)
    await notify_trade_state(context, trade, "Trade executed successfully!")


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None:
        return

    if "awaiting_amount" in context.user_data:
        await handle_trade_amount_input(update, context)
        return

    if "admin_action" in context.user_data:
        await handle_admin_text(update, context)
        return

    await update.message.reply_text("Use the menu buttons to interact with the bot.")


async def handle_trade_amount_input(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    awaiting = context.user_data.get("awaiting_amount")
    draft = context.user_data.get("trade_draft")
    if not awaiting or not draft:
        context.user_data.pop("awaiting_amount", None)
        return

    try:
        amount = int(update.message.text.strip())
    except (TypeError, ValueError):
        await update.message.reply_text("Please provide a valid integer amount.")
        return

    if amount <= 0:
        await update.message.reply_text("Amount must be positive.")
        return

    side = awaiting["side"]
    resource = awaiting["resource"]
    offer_key = "offer_from" if side == "from" else "offer_to"
    draft[offer_key][resource] = amount
    context.user_data.pop("awaiting_amount", None)
    await update.message.reply_text(f"Added {amount} {resource} to side {'1' if side == 'from' else '2'}.")

    message_info = context.user_data.get("trade_message")
    if message_info:
        description = (
            f"Trade between <b>{draft.get('origin')}</b> and <b>{draft.get('target')}</b>\n\n"
            f"{format_trade_offer(draft.get('offer_from', {}), draft.get('offer_to', {}))}"
        )
        try:
            await context.bot.edit_message_text(
                chat_id=message_info["chat_id"],
                message_id=message_info["message_id"],
                text=description,
                parse_mode=ParseMode.HTML,
                reply_markup=trade_creation_keyboard(send_enabled=_trade_send_enabled(draft)),
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to refresh trade draft message: %s", exc)


async def handle_admin_actions(query, action: str, context, config: BotConfig, db: Database) -> None:
    user_id = query.from_user.id
    if not is_admin(user_id, config):
        await query.edit_message_text("You are not an administrator.")
        return

    if action == "create_country":
        context.user_data["admin_action"] = {"type": "create_country", "step": "name"}
        await query.edit_message_text(
            "Send the new country in the format <code>Name|Flag</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "remove_country":
        countries = list(db.snapshot().get("countries", {}).keys())
        keyboard = [
            [InlineKeyboardButton(text=name, callback_data=f"admin:remove_confirm:{name}")]
            for name in countries
        ]
        keyboard.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:admin")])
        await query.edit_message_text(
            "Select a country to remove:",
            reply_markup=InlineKeyboardMarkup(keyboard),
        )
        return

    if action.startswith("remove_confirm"):
        _, country_name = action.split(":", 1)
        db.delete_country(country_name)
        await query.edit_message_text(
            f"Country {country_name} removed.", reply_markup=admin_panel_keyboard()
        )
        return

    if action == "add_player":
        context.user_data["admin_action"] = {"type": "add_player"}
        await query.edit_message_text(
            "Send player assignment in the format <code>user_id|Country</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "remove_player":
        context.user_data["admin_action"] = {"type": "remove_player"}
        await query.edit_message_text(
            "Send the player id to remove.",
        )
        return

    if action in {"give_resources", "take_resources"}:
        context.user_data["admin_action"] = {"type": action}
        await query.edit_message_text(
            "Send resource modification as <code>Country|Resource|Amount</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "next_move":
        await perform_next_move(context, config, db)
        await query.edit_message_text(
            "Next move executed for all countries.", reply_markup=admin_panel_keyboard()
        )
        return

    if action == "modifiers":
        context.user_data["admin_action"] = {"type": "modifiers"}
        await query.edit_message_text(
            "Send modifier update as <code>Country|Modifier|Value</code>.",
            parse_mode=ParseMode.HTML,
        )
        return


async def handle_admin_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    action = context.user_data.get("admin_action", {})
    db: Database = context.application.bot_data["db"]
    config: BotConfig = context.application.bot_data["config"]
    text = update.message.text.strip()

    if action.get("type") == "create_country":
        try:
            name, flag = [part.strip() for part in text.split("|", 1)]
        except ValueError:
            await update.message.reply_text("Use the format Name|Flag")
            return
        default_resources = dict(config.default_country)
        db.create_country(
            name,
            {
                "name": name,
                "flag": flag,
                "resources": default_resources,
                "extra_resources": {},
                "modifiers": config.default_modifiers.dict(),
                "players": [],
            },
        )
        await update.message.reply_text(f"Country {name} created with default resources.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") == "add_player":
        try:
            user_id_str, country = [part.strip() for part in text.split("|", 1)]
            user_id = int(user_id_str)
        except ValueError:
            await update.message.reply_text("Use the format user_id|Country")
            return
        snapshot = db.snapshot()
        if country not in snapshot.get("countries", {}):
            await update.message.reply_text("Country does not exist.")
            return
        try:
            chat = await context.bot.get_chat(user_id)
            name = chat.full_name
        except Exception:
            name = str(user_id)
        db.assign_player(user_id, country, name=name)
        await update.message.reply_text(f"Player {user_id} assigned to {country}.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") == "remove_player":
        try:
            user_id = int(text)
        except ValueError:
            await update.message.reply_text("Provide a numeric user id")
            return
        db.unassign_player(user_id)
        await update.message.reply_text(f"Player {user_id} removed from their country.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") in {"give_resources", "take_resources"}:
        try:
            country, resource, amount_str = [part.strip() for part in text.split("|", 2)]
            amount = int(amount_str)
        except ValueError:
            await update.message.reply_text("Use the format Country|Resource|Amount")
            return
        if action.get("type") == "take_resources":
            amount = -amount
        snapshot = db.snapshot()
        if country not in snapshot.get("countries", {}):
            await update.message.reply_text("Country does not exist.")
            return

        def mutator(data: Dict[str, Dict], country=country, resource=resource, amount=amount) -> None:
            resources = data["countries"][country].setdefault("resources", {})
            resources[resource] = resources.get(resource, 0) + amount

        db.update(mutator)
        await update.message.reply_text("Resources updated.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") == "modifiers":
        try:
            country, modifier, value_str = [part.strip() for part in text.split("|", 2)]
            value = float(value_str)
        except ValueError:
            await update.message.reply_text("Use the format Country|Modifier|Value")
            return
        snapshot = db.snapshot()
        if country not in snapshot.get("countries", {}):
            await update.message.reply_text("Country does not exist.")
            return

        def mutator(data: Dict[str, Dict], country=country, modifier=modifier, value=value) -> None:
            modifiers = data["countries"][country].setdefault("modifiers", {})
            modifiers[modifier] = value

        db.update(mutator)
        await update.message.reply_text("Modifier updated.")
        context.user_data.pop("admin_action", None)
        return

    await update.message.reply_text("Unknown admin action.")


async def perform_next_move(context, config: BotConfig, db: Database) -> None:
    def mutator(data: Dict[str, Dict]) -> None:
        for name, info in data["countries"].items():
            country = build_country(info)
            money_income, divisions_gain, ships_gain = calculate_production(country, config.rules)
            info.setdefault("resources", {})
            info["resources"]["money"] = info["resources"].get("money", 0) + money_income
            info["resources"]["divisions"] = info["resources"].get("divisions", 0) + divisions_gain
            info["resources"]["ships"] = info["resources"].get("ships", 0) + ships_gain

    db.update(mutator)

    # Enforce caps after production
    snapshot = db.snapshot()
    for name, info in snapshot.get("countries", {}).items():
        country = build_country(info)
        enforce_caps(country, config.resource_caps)
        db.update(
            lambda data, country_name=name, resources=country.resources: data["countries"][country_name]["resources"].update(
                resources
            )
        )


def main(config_path: Optional[Path] = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config(config_path)
    _, application = build_application(config)
    application.run_polling()


if __name__ == "__main__":
    main()
