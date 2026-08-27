"""Registration and player language Telegram workflows."""
from __future__ import annotations

import os

from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..i18n import Translator
from ..keyboards import build_language_keyboard, main_menu
from .auth import is_admin, is_sysadmin
from .common import _menu_history, _record_menu_action, get_translator


def _language_prompt_and_keyboard(
    context, config: BotConfig, db: Database, user_id: int, translate: Translator
):
    current_language = db.get_player_language(user_id)
    context.user_data["language"] = current_language
    prompt = translate(
        "language", "prompt", default="🌐 Choose your preferred language:"
    )
    return (
        prompt,
        build_language_keyboard(config.languages or {}, current_language, translate),
        current_language,
    )


def _resolve_registration_password(
    context, config: BotConfig, db: Database
) -> str:
    stored_password = db.get_registration_password().strip()
    if context.application:
        context.application.bot_data["registration_password"] = stored_password
    if not db.get_registration_password_required():
        return ""
    if stored_password:
        return stored_password
    fallback = (config.registration_password or "").strip() or (
        os.getenv("REGISTRATION_PASSWORD") or ""
    ).strip()
    if fallback:
        stored_password = db.set_registration_password(fallback)
        if context.application:
            context.application.bot_data["registration_password"] = stored_password
    return stored_password


async def start(
    update,
    context,
) -> None:
    user = update.effective_user
    if not user:
        return
    config = context.application.bot_data["config"]
    db = context.application.bot_data["db"]
    translate = get_translator(context, user.id)
    admin_user = is_admin(user.id, config, db)
    sysadmin_user = is_sysadmin(user.id, config, db)
    stored_password = _resolve_registration_password(context, config, db)
    snapshot = db.snapshot()
    player_entry = snapshot.get("players", {}).get(str(user.id))
    if admin_user and not player_entry:
        db.register_player(user.id, name=user.full_name)
        db.add_admin(user.id)
        player_entry = db.snapshot().get("players", {}).get(str(user.id))
    if not player_entry and not stored_password:
        db.register_player(user.id, name=user.full_name)
        player_entry = db.snapshot().get("players", {}).get(str(user.id))
    if not player_entry:
        intro = translate("welcome", "intro", default="<b>Welcome to the Strategy Bot!</b>\nCoordinate with your allies, negotiate trades, and manage your nation.")
        hint = translate("welcome", "registration_hint", default="To get started, please register using <code>/password &lt;your_password&gt;</code>.")
        target = update.message or (
            update.callback_query.message if update.callback_query else None
        )
        if target:
            await target.reply_text(f"{intro}\n\n{hint}", parse_mode=ParseMode.HTML)
        elif update.effective_chat:
            await update.effective_chat.send_message(
                f"{intro}\n\n{hint}", parse_mode=ParseMode.HTML
            )
        return
    if player_entry.get("country"):
        db.assign_player(user.id, player_entry["country"], name=user.full_name)
    elif player_entry.get("name") != user.full_name:
        def mutator(data):
            info = data.setdefault("players", {}).setdefault(
                str(user.id), {"user_id": user.id}
            )
            info["name"] = user.full_name
        db.update(mutator)
    context.user_data["menu_history"] = ["main"]
    intro = translate("welcome", "intro", default="<b>Welcome to the Strategy Bot!</b>\nCoordinate with your allies, negotiate trades, and manage your nation.")
    target = update.message or (
        update.callback_query.message if update.callback_query else None
    )
    if target:
        await target.reply_text(
            intro,
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu(admin_user, translate, is_sysadmin=sysadmin_user),
        )


async def language_command(update, context) -> None:
    user, message = update.effective_user, update.effective_message
    if not user or message is None:
        return
    config = context.application.bot_data["config"]
    db = context.application.bot_data["db"]
    translate = get_translator(context, user.id)
    if not config.enable_i18n:
        await message.reply_text(translate("language", "feature_disabled", default="Language selection is currently disabled."))
        return
    if not isinstance(db.snapshot().get("players", {}).get(str(user.id)), dict):
        await message.reply_text(translate("language", "registration_required", default="Please register before choosing a language."))
        return
    history = _menu_history(context)
    if not history:
        history.append("main")
    _record_menu_action(context, "language")
    prompt, keyboard, _ = _language_prompt_and_keyboard(context, config, db, user.id, translate)
    await message.reply_text(prompt, reply_markup=keyboard)


async def password(
    update,
    context,
) -> None:
    user, message = update.effective_user, update.effective_message
    if not user or message is None:
        return
    config = context.application.bot_data["config"]
    db = context.application.bot_data["db"]
    translate = get_translator(context, user.id)
    stored_password = _resolve_registration_password(context, config, db)
    if stored_password and not context.args:
        await message.reply_text(translate("registration", "prompt", default="Please provide the registration password, e.g. /password <token>."))
        return
    if stored_password and context.args[0].strip() != stored_password:
        await message.reply_text(translate("registration", "incorrect_password", default="Incorrect registration password. Please double-check or contact an administrator."))
        return
    existing = db.snapshot().get("players", {}).get(str(user.id))
    db.register_player(user.id, name=user.full_name)
    key = "already_registered" if existing else "success"
    default = (
        "You are already registered. We'll keep your details up to date for the admins."
        if existing
        else "Registration successful! An administrator will assign you a country soon."
    )
    await message.reply_text(translate("registration", key, default=default))


async def show_language_menu(
    query, context, config: BotConfig, db: Database,
) -> None:
    user_id = query.from_user.id
    translate = get_translator(context, user_id)
    if not config.enable_i18n:
        await query.edit_message_text(
            translate("language", "feature_disabled", default="Language selection is currently disabled."),
            reply_markup=main_menu(is_admin(user_id, config, db), translate, is_sysadmin=is_sysadmin(user_id, config, db)),
        )
        context.user_data["menu_history"] = ["main"]
        return
    prompt, keyboard, _ = _language_prompt_and_keyboard(context, config, db, user_id, translate)
    await query.edit_message_text(prompt, reply_markup=keyboard)


async def handle_language_callback(
    query, parts, context, config: BotConfig, db: Database,
) -> None:
    if not parts:
        return
    user_id = query.from_user.id
    translate = get_translator(context, user_id)
    admin_user = is_admin(user_id, config, db)
    sysadmin_user = is_sysadmin(user_id, config, db)
    if not config.enable_i18n:
        await query.edit_message_text(translate("language", "feature_disabled", default="Language selection is currently disabled."), reply_markup=main_menu(admin_user, translate, is_sysadmin=sysadmin_user))
        context.user_data["menu_history"] = ["main"]
        return
    if not isinstance(db.snapshot().get("players", {}).get(str(user_id)), dict):
        await query.answer(translate("language", "registration_required", default="Please register before choosing a language."), show_alert=True)
        context.user_data["menu_history"] = ["main"]
        intro = translate("welcome", "intro", default="<b>Welcome to the Strategy Bot!</b>\nCoordinate with your allies, negotiate trades, and manage your nation.")
        await query.edit_message_text(intro, parse_mode=ParseMode.HTML, reply_markup=main_menu(admin_user, translate, is_sysadmin=sysadmin_user))
        return
    action = parts[1] if len(parts) > 1 else ""
    if action == "set" and len(parts) > 2:
        requested = parts[2].strip()
        languages = config.languages or {}
        if requested not in languages:
            return
        selected = db.set_player_language(user_id, requested)
        context.user_data["language"] = selected
        translate = get_translator(context, user_id)
        prompt, keyboard, _ = _language_prompt_and_keyboard(context, config, db, user_id, translate)
        meta = languages.get(selected)
        label = f"{getattr(meta, 'flag', '')} {getattr(meta, 'name', selected.upper())}".strip() if meta else selected.upper()
        confirmation = translate("language", "updated", default="✅ Language updated to {language_name}.", language_name=label)
        await query.edit_message_text(f"{confirmation}\n\n{prompt}" if confirmation else prompt, reply_markup=keyboard)
        _record_menu_action(context, "language")
