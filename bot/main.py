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
    Application,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    TypeHandler,
    filters,
)

from .config import BotConfig, load_config
from .database import Database, initialise_from_config
from .i18n import I18nManager
from .keyboards import admin_panel_keyboard, main_menu, trades_menu
from .logging_utils import configure_game_logger, shutdown_game_logger
from .persistence import DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS
from .runtime_config import RuntimeConfig
from .application.notification_worker import NotificationWorker
from .telegram.private_wt_notifications import PrivateWtTelegramAdapter
from .runtime_database import (
    RuntimeDatabaseManager, database_manager, serialized_database_update,
)
from .telegram import country as country_workflow
from .telegram import resolutions as resolution_workflow
from .telegram import registration as registration_workflow
from .telegram import trades as trade_workflow
from .telegram import public_countries, world_overview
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
from .telegram.chat_scope import require_private_user_chat
from .telegram.sysadmin_database import handle_document_message, _sysadmin_panel_markup
from .telegram.sysadmin_logs import _ensure_app_log_handler
from .telegram.sysadmin_router import handle_sysadmin_actions
from .telegram.text_router import handle_text_message

logger = logging.getLogger(__name__)

def build_application(
    config: BotConfig,
) -> Tuple[Database, Application]:
    i18n_manager = I18nManager(config)
    bootstrap_config = config.copy(deep=True)
    database = Database(default_language=config.default_language, enable_i18n=config.enable_i18n,
                        process_owned=True)
    try:
        _ensure_app_log_handler()
        game_logger = configure_game_logger()
        runtime = RuntimeConfig(config, database, i18n_manager)
        if database.recovered_from_local:
            # A verified local recovery source must not be rewritten by bootstrap.
            runtime.refresh_i18n()
        else:
            runtime.initialise()
            initialise_from_config(config, database)
            _bootstrap_roles_from_env(config, database)
        application = (
            ApplicationBuilder()
            .token(config.bot_token)
            .rate_limiter(AIORateLimiter())
            .post_init(post_init)
            .post_stop(post_stop)
            .post_shutdown(post_shutdown)
            .build()
        )
        application.bot_data["config"] = config
        application.bot_data["db"] = database
        application.bot_data["i18n"] = i18n_manager
        application.bot_data["runtime_config"] = runtime
        application.bot_data["database_manager"] = RuntimeDatabaseManager(database, bootstrap_config, runtime)
        application.bot_data["game_logger"] = game_logger
        application.add_handler(TypeHandler(Update, require_private_user_chat), group=-1)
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
    except BaseException:
        if database._process_ownership is not None:
            database._process_ownership.close()
        raise

async def post_init(application) -> None:
    logger.info("Bot initialised with username %s", (await application.bot.get_me()).username)
    # Both PTB runners invoke this hook before starting the JobQueue.
    trade_workflow.reschedule_trade_timeouts(application.context_types.context(application))
    manager = application.bot_data.get("database_manager")
    if isinstance(manager, RuntimeDatabaseManager) and manager.notifications.worker is None:
        adapter = PrivateWtTelegramAdapter(application, manager.bootstrap_config)
        worker = NotificationWorker(manager, send=adapter.send, render=adapter.render)
        worker.start()

async def post_stop(application) -> None:
    manager = application.bot_data.get("database_manager")
    if isinstance(manager, RuntimeDatabaseManager) and manager.notifications.worker is not None:
        await manager.notifications.worker.stop()

async def post_shutdown(application) -> None:
    await post_stop(application)
    database = application.bot_data.get("db")
    game_logger = application.bot_data.get("game_logger")
    drains = []
    manager = application.bot_data.get("database_manager")
    databases = [manager.normal, manager.testing, manager.showcase] if isinstance(manager, RuntimeDatabaseManager) else [database]
    for item in databases:
        if item is not None:
            drains.append(item.shutdown_remote(DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS))
    if isinstance(game_logger, logging.Logger):
        drains.append(
            shutdown_game_logger(
                game_logger,
                timeout=DEFAULT_REMOTE_DRAIN_TIMEOUT_SECONDS,
            )
        )
    if drains and not all(drains):
        logger.error(
            "Normal shutdown completed before all remote mirrors were fully drained"
        )
    if isinstance(manager, RuntimeDatabaseManager) and manager.notifications.ownership is not None:
        manager.notifications.ownership.close()

@serialized_database_update
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await registration_workflow.start(update, context)

@serialized_database_update
async def language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await registration_workflow.language_command(update, context)

@serialized_database_update
async def password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await registration_workflow.password(update, context)

@serialized_database_update
async def handle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    if not query:
        return
    await query.answer()
    data = query.data or ""
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    user_id = query.from_user.id
    manager = database_manager(context)
    navigation = data.startswith("menu:") or data in {"admin:panel", "admin:panel:back", "sysadmin:panel"}
    if manager is not None:
        if not navigation and not manager.message_is_current(query.message):
            translate = _get_translator(context, user_id)
            await query.answer(translate("test_mode", "stale_message"), show_alert=True)
            await handle_menu_actions(query, "main", context, config, db)
            return

    if data.startswith("menu:"):
        await handle_menu_actions(query, data.split(":", 1)[1], context, config, db)
        return

    if data.startswith("world:"):
        await world_overview.handle(query, data.split(":")[1:], context, config, db)
        return

    if data.startswith("countries:"):
        await public_countries.handle(query, data.split(":")[1:], context, db)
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

    if data.startswith("r:"):
        await resolution_workflow.handle_actions(
            query, data.split(":")[1:], context, config, db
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

    if action == "world":
        await world_overview.show(query, context, db)
        return

    if action == "view_countries":
        await public_countries.show(query, context, db)
        return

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
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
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

    try:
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
    finally:
        manager = getattr(application, "bot_data", {}).get("database_manager")
        if isinstance(manager, RuntimeDatabaseManager) and not manager.notifications.tasks:
            worker = manager.notifications.worker
            stopped = worker is None or worker.runner is None or worker.runner.done()
            if stopped and manager.notifications.ownership is not None:
                manager.notifications.ownership.close()

if __name__ == "__main__":
    main()
