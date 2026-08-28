"""Composition root and top-level Telegram routing for the strategy bot."""
from __future__ import annotations

import logging
import os
from pathlib import Path
import signal
from typing import List, Optional, Tuple

from telegram import Update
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

from .config import BotConfig, load_config, resource_caps_to_dict
from .database import Database, initialise_from_config
from .i18n import I18nManager
from .keyboards import admin_panel_keyboard, main_menu, trades_menu
from .logging_utils import configure_game_logger
from .telegram import country as country_workflow
from .telegram import registration as registration_workflow
from .telegram import trades as trade_workflow
from .telegram.admin_router import handle_admin_actions
from .telegram.auth import (
    bootstrap_roles as _bootstrap_roles_from_env,
    is_admin,
    is_sysadmin,
)
from .telegram.common import (
    _menu_history,
    _record_menu_action,
    get_translator as _get_translator,
    welcome_intro_text as _welcome_intro_text,
)
from .telegram.error_alerts import handle_application_error
from .telegram.runtime_cache import (
    _initialise_tradable_resources,
    _sync_i18n_settings,
)
from .telegram.sysadmin_database import handle_document_message, _sysadmin_panel_markup
from .telegram.sysadmin_logs import _ensure_app_log_handler
from .telegram.sysadmin_router import handle_sysadmin_actions
from .telegram.text_router import handle_text_message

logger = logging.getLogger(__name__)


def build_application(
    config: BotConfig,
) -> Tuple[Database, "Application"]:  # type: ignore[name-defined]
    _ensure_app_log_handler()
    configure_game_logger()
    i18n_manager = I18nManager(config)
    database = Database(default_language=config.default_language)
    _sync_i18n_settings(config, database)
    initialise_from_config(config, database)
    _bootstrap_roles_from_env(config, database)
    tradable_resources = _initialise_tradable_resources(database, config)
    snapshot = database.snapshot()
    application = (
        ApplicationBuilder()
        .token(config.bot_token)
        .rate_limiter(AIORateLimiter())
        .post_init(post_init)
        .build()
    )
    application.bot_data["config"] = config
    application.bot_data["db"] = database
    application.bot_data["i18n"] = i18n_manager
    application.bot_data["tradable_resources"] = list(tradable_resources)
    application.bot_data["rules"] = dict(snapshot.get("rules", {}))
    application.bot_data["registration_password"] = database.get_registration_password()
    default_language = i18n_manager.resolve_language(config.default_language)
    translations = i18n_manager.available_translations().get(default_language, {})
    emoji_map = dict(translations.get("resource_emojis", {}))
    if config.resource_emojis:
        emoji_map.update(config.resource_emojis)
    application.bot_data["resource_emojis"] = emoji_map
    caps_snapshot = database.get_resource_caps()
    if not caps_snapshot and config.resource_caps:
        caps_snapshot = resource_caps_to_dict(config.resource_caps)
    application.bot_data["resource_caps"] = caps_snapshot
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("language", language))
    application.add_handler(CommandHandler("password", password))
    application.add_handler(CallbackQueryHandler(handle_callback))
    application.add_handler(
        MessageHandler(filters.Document.ALL, handle_document_message)
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message)
    )
    application.add_error_handler(handle_application_error)
    return database, application


async def post_init(application) -> None:
    logger.info("Bot initialised with username %s", (await application.bot.get_me()).username)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await registration_workflow.start(update, context)


async def language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await registration_workflow.language_command(update, context)


async def password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await registration_workflow.password(update, context)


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

    if data.startswith("country:"):
        await country_workflow.handle_country_actions(
            query,
            data.split(":")[1:],
            context,
            config,
            db,
            menu_handler=handle_menu_actions,
        )
        return

    if data.startswith("language:"):
        await handle_language_actions(query, data.split(":"), context, config, db)
        return

    if data.startswith("trade:"):
        await trade_workflow.handle_trade_actions(
            query, data.split(":")[1:], context, config, db
        )
        return

    if data.startswith("sysadmin:"):
        await handle_sysadmin_actions(
            query, data.split(":", 1)[1], context, config, db
        )
        return

    if data.startswith("admin:"):
        await handle_admin_actions(query, data.split(":", 1)[1], context, config, db)
        return

async def handle_menu_actions(
    query,
    action: str,
    context,
    config: BotConfig,
    db: Database,
    *,
    record_history: bool = True,
) -> None:
    user_id = query.from_user.id
    translate = _get_translator(context, user_id)
    admin_user = is_admin(user_id, config, db)
    sysadmin_user = is_sysadmin(user_id, config, db)
    if action in {"main", ""}:
        context.user_data["menu_history"] = ["main"]
        await query.edit_message_text(
            _welcome_intro_text(translate),
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu(
                admin_user, translate, is_sysadmin=sysadmin_user
            ),
        )
        return

    if record_history:
        history = _menu_history(context)
        if not history:
            history.append("main")
        _record_menu_action(context, action)

    if action == "my_country":
        await country_workflow.show_country_view(query, context, config, db)
        return

    if action == "trades":
        await query.edit_message_text(
            translate("menu", "trade_hub_title", default="🔁 Trade Hub"),
            reply_markup=trades_menu(translate),
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "admin":
        if not admin_user:
            await query.edit_message_text(
                translate(
                    "errors",
                    "not_admin",
                    default="You are not an administrator.",
                )
            )
            return
        await query.edit_message_text(
            translate("menu", "admin_panel", default="🛠️ Admin Panel"),
            reply_markup=admin_panel_keyboard(translate),
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "sysadmin":
        if not sysadmin_user:
            await query.edit_message_text(
                translate(
                    "errors",
                    "not_admin",
                    default="You are not an administrator.",
                )
            )
            return
        await query.edit_message_text(
            translate("menu", "sysadmin_panel", default="🖥️ SysAdmin Panel"),
            reply_markup=_sysadmin_panel_markup(db, translate),
            parse_mode=ParseMode.HTML,
        )
        return

    if action == "language":
        await registration_workflow.show_language_menu(
            query,
            context,
            config,
            db,
        )
        return

async def handle_language_actions(
    query,
    parts: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    await registration_workflow.handle_language_callback(
        query,
        parts,
        context,
        config,
        db,
    )

def main(config_path: Optional[Path] = None) -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    config = load_config(config_path)
    _, application = build_application(config)

    def _truthy_env(value: Optional[str]) -> bool:
        if value is None:
            return False
        return value.strip().lower() in {"1", "true", "yes", "on"}

    pc_mode = _truthy_env(os.getenv("PC_MODE"))
    webhook_url = os.getenv("WEBHOOK_URL")
    use_webhook = (not pc_mode) and (
        _truthy_env(os.getenv("USE_WEBHOOK")) or bool(webhook_url)
    )

    if use_webhook:
        if not webhook_url:
            raise RuntimeError(
                "WEBHOOK_URL environment variable is required for webhook mode"
            )

        port = int(os.getenv("PORT", "8443"))
        webhook_url = webhook_url.rstrip("/")
        webhook_path = config.bot_token
        full_webhook_url = f"{webhook_url}/{webhook_path}"

        logger.info("Starting webhook listener on port %s", port)
        application.run_webhook(
            listen="0.0.0.0",
            port=port,
            url_path=webhook_path,
            webhook_url=full_webhook_url,
            stop_signals=(signal.SIGINT, signal.SIGTERM),
            drop_pending_updates=True,
        )
    else:
        mode_message = "Starting bot in polling mode"
        if pc_mode:
            mode_message += " (PC_MODE enabled; webhook settings ignored)"
        logger.info(mode_message)
        application.run_polling(
            stop_signals=(signal.SIGINT, signal.SIGTERM),
            drop_pending_updates=True,
        )


if __name__ == "__main__":
    main()
