"""Entrypoint for the Telegram strategy bot."""
from __future__ import annotations

import asyncio
import logging
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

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
from .models import BASE_RESOURCES, TRADABLE_RESOURCES, Trade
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

PURCHASE_OPTIONS: Dict[str, Tuple[str, str]] = {
    "factory": ("Factory", "factories"),
    "military_factory": ("Military Factory", "military_factories"),
    "shipyard": ("Shipyard", "shipyards"),
}


def _settings(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    return snapshot.get("settings", {})


def _merge_dict(base: Dict[str, Any], override: Dict[str, Any]) -> Dict[str, Any]:
    merged = dict(base)
    merged.update(override)
    return merged


def resource_emojis(snapshot: Dict[str, Any], config: BotConfig) -> Dict[str, str]:
    return _merge_dict(config.resource_emojis, _settings(snapshot).get("resource_emojis", {}))


def purchase_prices(snapshot: Dict[str, Any], config: BotConfig) -> Dict[str, int]:
    defaults = {"factory": 200, "military_factory": 250, "shipyard": 250}
    defaults.update(config.purchase_prices)
    override = _settings(snapshot).get("purchase_prices", {})
    defaults.update({k: int(v) for k, v in override.items()})
    return defaults


def purchase_modifiers(snapshot: Dict[str, Any], config: BotConfig) -> Dict[str, float]:
    defaults = {"factory": 1.0, "military_factory": 1.0, "shipyard": 1.0}
    defaults.update(config.purchase_modifiers)
    override = _settings(snapshot).get("purchase_modifiers", {})
    defaults.update({k: float(v) for k, v in override.items()})
    return defaults


def rules(snapshot: Dict[str, Any], config: BotConfig) -> Dict[str, bool]:
    return _merge_dict(config.rules, _settings(snapshot).get("rules", {}))


def resource_caps(snapshot: Dict[str, Any], config: BotConfig) -> Dict[str, float]:
    merged = dict(config.resource_caps)
    override = _settings(snapshot).get("resource_caps", {})
    merged.update({k: float(v) for k, v in override.items()})
    return merged


def registration_password(snapshot: Dict[str, Any], config: BotConfig) -> Optional[str]:
    return _settings(snapshot).get("registration_password") or config.registration_password


def pair_inline(buttons: Iterable[InlineKeyboardButton]) -> List[List[InlineKeyboardButton]]:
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


def players_lookup(snapshot: Dict[str, Any]) -> Dict[int, str]:
    lookup: Dict[int, str] = {}
    for pid, info in snapshot.get("players", {}).items():
        try:
            pid_int = int(pid)
        except (TypeError, ValueError):
            continue
        lookup[pid_int] = info.get("name") or info.get("username") or str(pid_int)
    return lookup


def country_flags(snapshot: Dict[str, Any]) -> Dict[str, str]:
    return {
        name: info.get("flag", "")
        for name, info in snapshot.get("countries", {}).items()
    }


def country_options(snapshot: Dict[str, Any], exclude: Optional[Iterable[str]] = None) -> List[Tuple[str, str]]:
    exclude = set(exclude or [])
    options: List[Tuple[str, str]] = []
    for name, info in snapshot.get("countries", {}).items():
        if name in exclude:
            continue
        label = f"{info.get('flag', '')} {name}".strip()
        options.append((name, label))
    return options


def player_options(snapshot: Dict[str, Any], require_country: bool = False) -> List[Tuple[str, str]]:
    options: List[Tuple[str, str]] = []
    for pid, info in snapshot.get("players", {}).items():
        country = info.get("country")
        if require_country and not country:
            continue
        name = info.get("name") or info.get("username") or pid
        label = f"{name} ({country or 'unassigned'})"
        options.append((pid, label))
    return options


def resource_list_for_country(
    snapshot: Dict[str, Any],
    country_name: str,
    include_extra: bool = True,
) -> List[str]:
    country = snapshot.get("countries", {}).get(country_name, {})
    disabled = set(country.get("disabled_resources", []))
    resources = [res for res in BASE_RESOURCES if res not in disabled]
    if include_extra:
        resources.extend(country.get("extra_resources", {}).keys())
    return resources


async def send_country_picker(
    query,
    snapshot: Dict[str, Any],
    prefix: str,
    prompt: str,
    back_callback: str = "menu:admin",
    exclude: Optional[Iterable[str]] = None,
    page: int = 0,
) -> None:
    options = country_options(snapshot, exclude)
    if not options:
        await query.edit_message_text("No countries available.", reply_markup=admin_panel_keyboard())
        return
    markup = countries_keyboard(options, prefix, back_callback, page=page)
    await query.edit_message_text(prompt, reply_markup=markup)


def resource_keyboard(
    resources: List[str],
    prefix: str,
    emojis: Dict[str, str],
    back_callback: str,
) -> InlineKeyboardMarkup:
    buttons = [
        InlineKeyboardButton(
            text=f"{emojis.get(res, '📦')} {res.replace('_', ' ').title()}",
            callback_data=f"{prefix}:{res}",
        )
        for res in resources
    ]
    rows = pair_inline(buttons)
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def country_view_keyboard(country: "Country", snapshot: Dict[str, Any], config: BotConfig) -> InlineKeyboardMarkup:
    emojis_map = resource_emojis(snapshot, config)
    money_icon = emojis_map.get("money", "💰")
    prices = purchase_prices(snapshot, config)
    modifiers = purchase_modifiers(snapshot, config)
    buttons: List[InlineKeyboardButton] = []
    for key, (label, resource_key) in PURCHASE_OPTIONS.items():
        if resource_key in country.disabled_resources:
            continue
        base_price = prices.get(key, 0)
        final_price = int(round(base_price * modifiers.get(key, 1.0)))
        buttons.append(
            InlineKeyboardButton(
                text=f"🛒 {label} ({money_icon}{final_price})",
                callback_data=f"menu:buy:{key}",
            )
        )
    rows = pair_inline(buttons)
    rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:main")])
    return InlineKeyboardMarkup(rows)


def build_application(config: BotConfig) -> Tuple[Database, "Application"]:  # type: ignore[name-defined]
    database = Database()
    database.ensure_defaults(config)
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
    application.add_handler(CommandHandler("password", password_command))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    return database, application


async def post_init(application) -> None:
    logger.info("Bot initialised with username %s", (await application.bot.get_me()).username)


def is_admin(user_id: int, config: BotConfig, db: Optional[Database] = None) -> bool:
    if user_id in config.admins:
        return True
    if db is None:
        return False
    snapshot = db.snapshot()
    extra = _settings(snapshot).get("extra_admins", [])
    return user_id in extra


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

    reply_markup = main_menu(is_admin(user.id, config, db))
    if update.message:
        await update.message.reply_text(WELCOME_TEXT, parse_mode=ParseMode.HTML, reply_markup=reply_markup)
    elif update.callback_query and update.callback_query.message:
        await update.callback_query.message.reply_text(
            WELCOME_TEXT, parse_mode=ParseMode.HTML, reply_markup=reply_markup
        )


async def password_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.message
    if not user or not message:
        return

    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    expected = registration_password(snapshot, config)
    if not expected:
        await message.reply_text("Password registration is currently disabled.")
        return

    if not context.args:
        await message.reply_text("Provide the registration password, e.g. /password 123456")
        return

    provided = context.args[0]
    if provided != expected:
        await message.reply_text("Incorrect password.")
        return

    db.register_player(user.id, name=user.full_name)
    await message.reply_text("Registration successful! Use /start to open the menu.")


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
            reply_markup=main_menu(is_admin(user_id, config, db)),
        )
        return

    if action == "my_country":
        await show_country_view(query, context, config, db)
        return

    if action.startswith("buy:"):
        await handle_purchase(query, context, config, db, action.split(":", 1)[1])
        return

    if action == "trades":
        await query.edit_message_text(
            "Trade hub", reply_markup=trades_menu(), parse_mode=ParseMode.HTML
        )
        return

    if action == "admin":
        if not is_admin(user_id, config, db):
            await query.edit_message_text("You are not an administrator.")
            return
        await query.edit_message_text(
            "Admin panel", reply_markup=admin_panel_keyboard(), parse_mode=ParseMode.HTML
        )
        return


async def show_country_view(query, context, config: BotConfig, db: Database) -> None:
    snapshot = db.snapshot()
    user_id = query.from_user.id
    country_name = player_country(snapshot, user_id)
    if not country_name:
        await query.edit_message_text(
            "You are not assigned to any country yet.",
            reply_markup=main_menu(is_admin(user_id, config, db)),
        )
        return

    country_record = snapshot["countries"][country_name]
    country = build_country(country_record)
    text = country.describe(
        snapshot.get("global_variables", {}),
        resource_emojis(snapshot, config),
    )
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=country_view_keyboard(country, snapshot, config),
    )


async def handle_purchase(query, context, config: BotConfig, db: Database, item: str) -> None:
    user_id = query.from_user.id
    snapshot = db.snapshot()
    country_name = player_country(snapshot, user_id)
    if not country_name:
        await query.answer("You do not belong to a country.", show_alert=True)
        return

    if item not in PURCHASE_OPTIONS:
        await query.answer("Unknown purchase option.", show_alert=True)
        return

    country_record = snapshot["countries"].get(country_name)
    if not country_record:
        await query.answer("Country not found.", show_alert=True)
        return

    country = build_country(country_record)
    label, resource_key = PURCHASE_OPTIONS[item]
    if resource_key in country.disabled_resources:
        await query.answer("This resource is disabled for your country.", show_alert=True)
        return

    prices = purchase_prices(snapshot, config)
    modifiers = purchase_modifiers(snapshot, config)
    cost = int(round(prices.get(item, 0) * modifiers.get(item, 1.0)))
    if country.resources.get("money", 0) < cost:
        await query.answer("Not enough money.", show_alert=True)
        return

    db.update_country_resources(country_name, {"money": -cost, resource_key: 1})
    await query.answer(f"Purchased {label} for {cost}.")
    await show_country_view(query, context, config, db)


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
        country_options = [
            (
                name,
                f"{info.get('flag', '')} {name}".strip(),
            )
            for name, info in snapshot.get("countries", {}).items()
            if name != origin_country
        ]
        if not country_options:
            await query.edit_message_text(
                "No other countries available for trading.", reply_markup=trades_menu()
            )
            return
        await query.edit_message_text(
            "Select a country to trade with:",
            reply_markup=countries_keyboard(
                country_options, "trade:target", "menu:trades"
            ),
        )
        return

    if action == "target":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            try:
                page = int(parts[2])
            except ValueError:
                page = 0
            country_options = [
                (
                    name,
                    f"{info.get('flag', '')} {name}".strip(),
                )
                for name, info in snapshot.get("countries", {}).items()
                if name != origin_country
            ]
            await query.edit_message_text(
                "Select a country to trade with:",
                reply_markup=countries_keyboard(
                    country_options, "trade:target", "menu:trades", page=page
                ),
            )
            return

        if not draft or len(parts) <= 1:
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
            f"Select resource for side {'1' if side == 'from' else '2'}:",
            reply_markup=tradable_resource_keyboard(
                side, emojis=resource_emojis(snapshot, config)
            ),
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
        await query.edit_message_text(
            "Input the amount:",
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "send":
        await finalize_trade(query, context, config, db, draft)
        return

    if action == "cancel":
        context.user_data.pop("trade_draft", None)
        context.user_data.pop("awaiting_amount", None)
        context.user_data.pop("trade_message", None)
        await query.edit_message_text(
            "Trade creation cancelled.", reply_markup=trades_menu(), parse_mode=ParseMode.HTML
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
        await query.answer("Status only", show_alert=False)
        return


def _trade_send_enabled(draft: Optional[Dict]) -> bool:
    if not draft or not draft.get("target"):
        return False
    return bool(draft.get("offer_from")) or bool(draft.get("offer_to"))


async def show_trade_creation(query, context, draft: Dict) -> None:
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    target = draft.get("target")
    origin = draft.get("origin")
    offer_from = dict(draft.get("offer_from", {}))
    offer_to = dict(draft.get("offer_to", {}))
    flags = country_flags(snapshot)
    emojis = resource_emojis(snapshot, config)
    header = (
        f"<b>Trade draft</b>\n"
        f"{flags.get(origin, '')} {origin} ⇄ {flags.get(target, '')} {target}\n"
    )
    description = header + format_trade_offer(
        offer_from,
        offer_to,
        emojis=emojis,
        country_flags=(flags.get(origin, ""), flags.get(target, "")),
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
        f"Trade #{trade_id} sent to {target_country}.",
        parse_mode=ParseMode.HTML,
        reply_markup=trades_menu(),
    )

    await broadcast_trade(context, trade, snapshot)
    schedule_trade_timeout(context, trade_id, config.trade_timeout_seconds)


async def broadcast_trade(context, trade: Trade, snapshot: Dict) -> None:
    db: Database = context.application.bot_data["db"]
    lookup = players_lookup(snapshot)
    emojis = resource_emojis(snapshot, context.application.bot_data["config"])
    flags = country_flags(snapshot)
    all_signatures = {
        pid: signed
        for entries in trade.signatures.values()
        for pid, signed in entries.items()
    }
    player_rows = signature_buttons(all_signatures, lookup)
    summary_text = trade.summary(lookup, emojis, flags)

    for country, players in trade.signatures.items():
        for player_id, has_signed in players.items():
            try:
                message = await context.bot.send_message(
                    chat_id=player_id,
                    text=summary_text,
                    reply_markup=trade_notification_keyboard(
                        trade.trade_id,
                        has_signed,
                        [list(row) for row in player_rows],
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
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    lookup = players_lookup(snapshot)
    emojis = resource_emojis(snapshot, context.application.bot_data["config"])
    flags = country_flags(snapshot)
    summary_text = trade.summary(lookup, emojis, flags)
    for notification in trade.notifications:
        try:
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=f"{summary_text}\n\n{message}",
            )
        except Exception as exc:  # pragma: no cover
            logger.warning("Failed to edit message for trade %s: %s", trade.trade_id, exc)


async def show_current_trades(query, context, snapshot: Dict, origin_country: Optional[str]) -> None:
    if not origin_country:
        await query.edit_message_text(
            "You are not part of any country.", reply_markup=trades_menu()
        )
        return

    lookup = players_lookup(snapshot)
    emojis = resource_emojis(snapshot, context.application.bot_data["config"])
    flags = country_flags(snapshot)
    relevant = []
    for trade_record in snapshot.get("trades", {}).values():
        if origin_country in trade_record.get("signatures", {}):
            trade = trade_from_record(trade_record)
            relevant.append(trade.summary(lookup, emojis, flags))
    if not relevant:
        text = "No active trades for your country."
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
    lookup = players_lookup(snapshot)
    emojis = resource_emojis(snapshot, context.application.bot_data["config"])
    flags = country_flags(snapshot)
    all_signatures = {
        pid: signed
        for entries in trade.signatures.values()
        for pid, signed in entries.items()
    }
    player_rows = signature_buttons(all_signatures, lookup)
    summary_text = trade.summary(lookup, emojis, flags)
    for notification in trade.notifications:
        try:
            has_signed = False
            for country_players in trade.signatures.values():
                if notification["chat_id"] in country_players:
                    has_signed = country_players[notification["chat_id"]]
                    break
            await context.bot.edit_message_text(
                chat_id=notification["chat_id"],
                message_id=notification["message_id"],
                text=summary_text,
                reply_markup=trade_notification_keyboard(
                    trade.trade_id, has_signed, [list(row) for row in player_rows]
                ),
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
    message_info = context.user_data.get("trade_message")
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    snapshot = db.snapshot()
    flags = country_flags(snapshot)
    emojis = resource_emojis(snapshot, config)
    description = (
        f"<b>Trade draft</b>\n"
        f"{flags.get(draft.get('origin'), '')} {draft.get('origin')} ⇄ "
        f"{flags.get(draft.get('target'), '')} {draft.get('target')}\n"
        + format_trade_offer(
            dict(draft.get("offer_from", {})),
            dict(draft.get("offer_to", {})),
            emojis=emojis,
            country_flags=(
                flags.get(draft.get("origin"), ""),
                flags.get(draft.get("target"), ""),
            ),
        )
    )
    if message_info:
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
    if not is_admin(user_id, config, db):
        await query.edit_message_text("You are not an administrator.")
        return

    snapshot = db.snapshot()
    parts = action.split(":")
    command = parts[0]

    if command == "create_country":
        context.user_data["admin_action"] = {"type": "create_country"}
        await query.edit_message_text(
            "Send the new country in the format <code>Name|Flag</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if command == "remove_country":
        page = int(parts[1]) if len(parts) > 1 else 0
        await send_country_picker(
            query,
            snapshot,
            "admin:remove_country_select",
            "Select a country to remove:",
            page=page,
        )
        return

    if command == "remove_country_select":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            await send_country_picker(
                query,
                snapshot,
                "admin:remove_country_select",
                "Select a country to remove:",
                page=int(parts[2]),
            )
            return
        country_name = parts[1]
        db.delete_country(country_name)
        await query.edit_message_text(
            f"Country {country_name} removed.", reply_markup=admin_panel_keyboard()
        )
        return

    if command == "add_player":
        page = int(parts[1]) if len(parts) > 1 else 0
        await send_country_picker(
            query,
            snapshot,
            "admin:add_player_country",
            "Choose a country to assign a player:",
            page=page,
        )
        return

    if command == "add_player_country":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            await send_country_picker(
                query,
                snapshot,
                "admin:add_player_country",
                "Choose a country to assign a player:",
                page=int(parts[2]),
            )
            return
        country_name = parts[1]
        context.user_data["admin_action"] = {
            "type": "add_player",
            "country": country_name,
        }
        await query.edit_message_text(
            f"Send the user id to assign to {country_name}.",
        )
        return

    if command == "remove_player":
        page = int(parts[1]) if len(parts) > 1 else 0
        players = player_options(snapshot, require_country=True)
        if not players:
            await query.edit_message_text("No assigned players.", reply_markup=admin_panel_keyboard())
            return
        markup = countries_keyboard(players, "admin:remove_player_select", "menu:admin", page=page)
        await query.edit_message_text("Select a player to unassign:", reply_markup=markup)
        return

    if command == "remove_player_select":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            players = player_options(snapshot, require_country=True)
            markup = countries_keyboard(
                players,
                "admin:remove_player_select",
                "menu:admin",
                page=int(parts[2]),
            )
            await query.edit_message_text("Select a player to unassign:", reply_markup=markup)
            return
        player_id = int(parts[1])
        db.unassign_player(player_id)
        await query.edit_message_text(
            f"Player {player_id} is now unassigned.", reply_markup=admin_panel_keyboard()
        )
        return

    if command in {"give_resources", "take_resources"}:
        page = int(parts[1]) if len(parts) > 1 else 0
        await send_country_picker(
            query,
            snapshot,
            f"admin:{command}_country",
            "Select a country:",
            page=page,
        )
        return

    if command in {"give_resources_country", "take_resources_country"}:
        mode = "give" if command.startswith("give") else "take"
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            await send_country_picker(
                query,
                snapshot,
                f"admin:{command}",
                "Select a country:",
                page=int(parts[2]),
            )
            return
        country_name = parts[1]
        resources = resource_list_for_country(snapshot, country_name)
        emojis = resource_emojis(snapshot, config)
        markup = resource_keyboard(
            resources,
            f"admin:{mode}_resource:{country_name}",
            emojis,
            back_callback=f"admin:{'give_resources' if mode == 'give' else 'take_resources'}",
        )
        await query.edit_message_text(
            f"Select a resource for {country_name}:", reply_markup=markup
        )
        return

    if command in {"give_resource", "take_resource"}:
        mode = "give" if command == "give_resource" else "take"
        country_name = parts[1]
        if len(parts) > 2 and parts[2] == "page":
            resources = resource_list_for_country(snapshot, country_name)
            emojis = resource_emojis(snapshot, config)
            markup = resource_keyboard(
                resources,
                f"admin:{mode}_resource:{country_name}",
                emojis,
                back_callback=f"admin:{'give_resources' if mode == 'give' else 'take_resources'}",
            )
            await query.edit_message_text(
                f"Select a resource for {country_name}:", reply_markup=markup
            )
            return
        resource = parts[2]
        context.user_data["admin_action"] = {
            "type": f"{mode}_resource",
            "country": country_name,
            "resource": resource,
        }
        await query.edit_message_text(
            f"Send the amount to {mode} for {country_name} ({resource}).",
        )
        return

    if command in {"give_all", "take_all"}:
        emojis = resource_emojis(snapshot, config)
        resources = [res for res in BASE_RESOURCES]
        prefix = f"admin:{command}_resource"
        markup = resource_keyboard(
            resources,
            prefix,
            emojis,
            back_callback="menu:admin",
        )
        await query.edit_message_text(
            "Select a common resource:", reply_markup=markup
        )
        return

    if command in {"give_all_resource", "take_all_resource"}:
        mode = "give" if command.startswith("give") else "take"
        resource = parts[1]
        context.user_data["admin_action"] = {
            "type": f"{mode}_all",
            "resource": resource,
        }
        await query.edit_message_text(
            f"Send the amount to {mode} for all countries ({resource}).",
        )
        return

    if command == "countries_table":
        lines = []
        emojis = resource_emojis(snapshot, config)
        for name, info in snapshot.get("countries", {}).items():
            country = build_country(info)
            resources = country.all_resources()
            resource_text = ", ".join(
                f"{emojis.get(key, '📦')}{key[:3]}:{value}"
                for key, value in resources.items()
            )
            lines.append(f"{info.get('flag', '')} {name}: {resource_text}")
        text = "\n".join(lines) or "No countries registered."
        await query.edit_message_text(text, reply_markup=admin_panel_keyboard())
        return

    if command == "check_country":
        page = int(parts[1]) if len(parts) > 1 else 0
        await send_country_picker(
            query,
            snapshot,
            "admin:check_country_select",
            "Select a country to inspect:",
            page=page,
        )
        return

    if command == "check_country_select":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            await send_country_picker(
                query,
                snapshot,
                "admin:check_country_select",
                "Select a country to inspect:",
                page=int(parts[2]),
            )
            return
        country_name = parts[1]
        country = build_country(snapshot["countries"][country_name])
        text = country.describe(snapshot.get("global_variables", {}), resource_emojis(snapshot, config))
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=admin_panel_keyboard())
        return

    if command == "extra_resource":
        page = int(parts[1]) if len(parts) > 1 else 0
        await send_country_picker(
            query,
            snapshot,
            "admin:extra_resource_country",
            "Select a country to add an extra resource:",
            page=page,
        )
        return

    if command == "extra_resource_country":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            await send_country_picker(
                query,
                snapshot,
                "admin:extra_resource_country",
                "Select a country to add an extra resource:",
                page=int(parts[2]),
            )
            return
        country_name = parts[1]
        context.user_data["admin_action"] = {
            "type": "extra_resource",
            "country": country_name,
        }
        await query.edit_message_text(
            "Send the new resource as <code>Name|Amount</code>.",
            parse_mode=ParseMode.HTML,
        )
        return

    if command == "disable_resource":
        page = int(parts[1]) if len(parts) > 1 else 0
        await send_country_picker(
            query,
            snapshot,
            "admin:disable_resource_country",
            "Select a country to toggle resources:",
            page=page,
        )
        return

    if command == "disable_resource_country":
        if len(parts) > 1 and parts[1] == "page" and len(parts) > 2:
            await send_country_picker(
                query,
                snapshot,
                "admin:disable_resource_country",
                "Select a country to toggle resources:",
                page=int(parts[2]),
            )
            return
        country_name = parts[1]
        resources = resource_list_for_country(snapshot, country_name, include_extra=True)
        emojis = resource_emojis(snapshot, config)
        markup = resource_keyboard(
            resources,
            f"admin:disable_resource_toggle:{country_name}",
            emojis,
            back_callback="admin:disable_resource",
        )
        await query.edit_message_text(
            f"Toggle resource availability for {country_name}:",
            reply_markup=markup,
        )
        return

    if command == "disable_resource_toggle":
        country_name = parts[1]
        resource = parts[2]
        disabled = set(snapshot["countries"][country_name].get("disabled_resources", []))
        if resource in disabled:
            disabled.remove(resource)
        else:
            disabled.add(resource)
        db.set_country_disabled_resources(country_name, disabled)
        await query.edit_message_text(
            f"Resource {resource} updated for {country_name}.", reply_markup=admin_panel_keyboard()
        )
        return

    if command == "add_admin":
        players = player_options(snapshot)
        buttons = [
            InlineKeyboardButton(text=label, callback_data=f"admin:add_admin_select:{value}")
            for value, label in players
        ]
        rows = pair_inline(buttons)
        rows.append([InlineKeyboardButton(text="🔢 Input ID", callback_data="admin:add_admin_manual")])
        rows.append([InlineKeyboardButton(text="⬅️ Back", callback_data="menu:admin")])
        await query.edit_message_text(
            "Choose a player to promote or input an ID:",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return

    if command == "add_admin_select":
        player_id = int(parts[1])
        extras = set(_settings(snapshot).get("extra_admins", []))
        extras.add(player_id)
        db.update_settings("extra_admins", list(extras))
        await query.edit_message_text(
            f"Player {player_id} added as admin.", reply_markup=admin_panel_keyboard()
        )
        return

    if command == "add_admin_manual":
        context.user_data["admin_action"] = {"type": "add_admin_manual"}
        await query.edit_message_text("Send the user id to promote to admin.")
        return

    if command == "globals":
        context.user_data["admin_action"] = {"type": "globals"}
        await query.edit_message_text(
            "Send global update as <code>Name|Value</code>.", parse_mode=ParseMode.HTML
        )
        return

    if command == "next_move":
        try:
            await query.message.delete()
        except Exception:
            pass
        await perform_next_move(context, config, db)
        await context.bot.send_message(chat_id=query.message.chat_id, text="Next move executed")
        await context.bot.send_message(
            chat_id=query.message.chat_id,
            text=WELCOME_TEXT,
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu(True),
        )
        return

    if command == "modifiers":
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
                "disabled_resources": [],
                "players": [],
            },
        )
        await update.message.reply_text(f"Country {name} created with default resources.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") == "add_player":
        country = action.get("country")
        if not country:
            await update.message.reply_text("Select a country first from the admin panel.")
            return
        try:
            user_id = int(text)
        except ValueError:
            await update.message.reply_text("Provide a numeric user id")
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

    if action.get("type") in {"give_resource", "take_resource"}:
        country = action.get("country")
        resource = action.get("resource")
        if not country or not resource:
            await update.message.reply_text("Select a country and resource first.")
            return
        try:
            amount = int(text)
        except ValueError:
            await update.message.reply_text("Provide an integer amount")
            return
        if action.get("type") == "take_resource":
            amount = -amount

        def mutator(data: Dict[str, Dict], country=country, resource=resource, amount=amount) -> None:
            bucket = data["countries"][country]
            store = bucket.setdefault("resources", {})
            if resource in bucket.get("extra_resources", {}):
                store = bucket.setdefault("extra_resources", {})
            store[resource] = store.get(resource, 0) + amount

        db.update(mutator)
        await update.message.reply_text("Resource updated.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") in {"give_all", "take_all"}:
        resource = action.get("resource")
        if not resource:
            await update.message.reply_text("Select a resource first.")
            return
        try:
            amount = int(text)
        except ValueError:
            await update.message.reply_text("Provide an integer amount")
            return
        if action.get("type") == "take_all":
            amount = -amount

        def mutator(data: Dict[str, Dict], resource=resource, amount=amount) -> None:
            for country, info in data.get("countries", {}).items():
                if resource in info.get("disabled_resources", []):
                    continue
                store = info.setdefault("resources", {})
                store[resource] = store.get(resource, 0) + amount

        db.update(mutator)
        await update.message.reply_text("All countries updated.")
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

    if action.get("type") == "extra_resource":
        country = action.get("country")
        if not country:
            await update.message.reply_text("Select a country first.")
            return
        try:
            name, amount_str = [part.strip() for part in text.split("|", 1)]
            amount = int(amount_str)
        except ValueError:
            await update.message.reply_text("Use the format Name|Amount")
            return
        db.add_country_extra_resource(country, name, amount)
        await update.message.reply_text("Extra resource added.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") == "add_admin_manual":
        try:
            user_id = int(text)
        except ValueError:
            await update.message.reply_text("Provide a numeric user id")
            return
        snapshot = db.snapshot()
        extras = set(_settings(snapshot).get("extra_admins", []))
        extras.add(user_id)
        db.update_settings("extra_admins", list(extras))
        await update.message.reply_text("Admin list updated.")
        context.user_data.pop("admin_action", None)
        return

    if action.get("type") == "globals":
        try:
            name, value_str = [part.strip() for part in text.split("|", 1)]
            value = int(value_str)
        except ValueError:
            await update.message.reply_text("Use the format Name|Value")
            return
        db.update_global({name: value})
        await update.message.reply_text("Global variable updated.")
        context.user_data.pop("admin_action", None)
        return

    await update.message.reply_text("Unknown admin action.")


async def perform_next_move(context, config: BotConfig, db: Database) -> None:
    snapshot = db.snapshot()
    current_rules = rules(snapshot, config)

    def mutator(data: Dict[str, Dict]) -> None:
        for name, info in data["countries"].items():
            country = build_country(info)
            money_income, divisions_gain, ships_gain = calculate_production(country, current_rules)
            store = info.setdefault("resources", {})
            store["money"] = store.get("money", 0) + money_income
            store["divisions"] = store.get("divisions", 0) + divisions_gain
            store["ships"] = store.get("ships", 0) + ships_gain

    db.update(mutator)

    # Enforce caps after production
    snapshot = db.snapshot()
    caps = resource_caps(snapshot, config)
    for name, info in snapshot.get("countries", {}).items():
        country = build_country(info)
        enforce_caps(country, caps)

        def cap_mutator(data: Dict[str, Dict], country_name=name, resources=country.resources) -> None:
            data["countries"][country_name]["resources"].update(resources)

        db.update(cap_mutator)


def main(config_path: Optional[Path] = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    config = load_config(config_path)
    _, application = build_application(config)
    application.run_polling()


if __name__ == "__main__":
    main()
