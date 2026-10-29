"""Admin localization editing and registration settings workflows."""
from __future__ import annotations



def _build_localize_type_keyboard(
    translate: Optional[Translator] = None,
    *,
    back_callback: str,
) -> InlineKeyboardMarkup:
    resource_label = (
        translate(
            "admin_extra_resources",
            "localize_resource_button",
            default="🧩 Resource name",
        )
        if translate
        else "🧩 Resource name"
    )
    global_label = (
        translate(
            "admin_extra_resources",
            "localize_global_button",
            default="🌐 Global variable name",
        )
        if translate
        else "🌐 Global variable name"
    )
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=resource_label,
                    callback_data="admin:extra_resources:localize:resource",
                )
            ],
            [
                InlineKeyboardButton(
                    text=global_label,
                    callback_data="admin:extra_resources:localize:global",
                )
            ],
            [InlineKeyboardButton(text=back_label, callback_data=back_callback)],
        ]
    )

def _build_localize_language_keyboard(
    config: BotConfig,
    translate: Optional[Translator] = None,
    *,
    back_callback: str,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    languages = config.languages or {}
    for code in languages:
        label = _format_language_label(code, config)
        rows.append(
            [
                InlineKeyboardButton(
                    text=label, callback_data=f"admin:extra_resources:localize:language:set:{code}"
                )
            ]
        )
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)

def _build_localize_global_keyboard(
    context,
    globals_list: List[str],
    *,
    prefix: str,
    back_callback: str,
    page: int,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    _reset_keyboard_tokens(state, prefix)
    visible, total_pages, current_page = _paginate(globals_list, page)
    for name in visible:
        token = _register_keyboard_token(state, prefix, name, prefix="g")
        rows.append(
            [
                InlineKeyboardButton(
                    text=name, callback_data=f"{prefix}:select:{token}"
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                prefix, current_page, total_pages, translate=translate
            )
        )
    if not globals_list:
        empty_label = (
            translate(
                "admin_extra_resources",
                "localize_no_globals",
                default="No global variables available.",
            )
            if translate
            else "No global variables available."
        )
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)

def _resolve_localize_resource_token(context, token: str) -> Optional[str]:
    return _resolve_keyboard_token(
        context, "admin:extra_resources:localize:resource", token
    ) or _resolve_keyboard_token(context, "admin:resource_caps:localize", token)

def _resolve_localize_global_token(context, token: str) -> Optional[str]:
    return _resolve_keyboard_token(
        context, "admin:extra_resources:localize:global", token
    ) or _resolve_keyboard_token(context, "admin:globals:localize", token)

async def _render_localize_language_picker(
    query,
    context,
    config: BotConfig,
    state: Dict,
    translate: Translator,
    *,
    back_callback: str,
) -> None:
    languages = config.languages or {}
    if not languages:
        message = translate(
            "admin_extra_resources",
            "localize_language_missing",
            default="No languages are configured.",
        )
        await query.edit_message_text(
            message,
            parse_mode=ParseMode.HTML,
            reply_markup=InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=translate("general", "back", default="⬅️ Back"),
                            callback_data=back_callback,
                        )
                    ]
                ]
            ),
        )
        return
    prompt = translate(
        "admin_extra_resources",
        "localize_prompt_language",
        default="Choose a language for the localized name:",
    )
    keyboard = _build_localize_language_keyboard(
        config, translate, back_callback=back_callback
    )
    await query.edit_message_text(
        prompt,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )

async def _apply_locale_override_name(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(
        context,
        user_message.from_user.id if user_message and user_message.from_user else None,
    )
    state["translator"] = translate
    override_language = state.get("localize_language")
    override_context = state.get("localize_context")
    override_key = state.get("localize_key")
    if not override_language or not override_context or not override_key:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "localize_missing_selection",
                    default="Selection expired. Please start again.",
                )
            )
        return

    normalized_value = value_text.strip()
    db.set_locale_override(
        override_language, override_context, override_key, normalized_value
    )
    _refresh_locale_overrides_cache(context, db)
    language_label = escape(_format_language_label(override_language, context.application.bot_data["config"]))
    label = escape(override_key)
    confirmation = translate(
        "admin_extra_resources",
        "localize_saved",
        default="Localized name for <b>{text_key}</b> saved for <b>{lang_label}</b>.",
        text_key=label,
        lang_label=language_label,
    )
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_extra_resources",
                        "localize_set_another",
                        default="🌐 Set another language",
                    ),
                    callback_data="admin:extra_resources:localize:language:back",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data=state.get("localize_back_callback", "admin:panel:back"),
                )
            ],
        ]
    )
    _clear_awaiting_input(context)
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=confirmation,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
    elif user_message is not None:
        await user_message.reply_text(
            confirmation, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
from html import escape
from typing import Any, Dict, List, Mapping, Optional, Tuple

from telegram import InlineKeyboardButton, InlineKeyboardMarkup
from telegram.constants import ParseMode

from ..config import BotConfig
from ..database import Database
from ..i18n import (
    I18nManager,
    Translator,
    edit_texts_category_contexts,
    list_edit_texts_category_ids,
    list_editable_locale_categories,
    list_editable_locale_keys,
    resolve_editable_locale_context,
)
from ..keyboards import admin_edit_texts_keyboard, admin_panel_keyboard
from ..runtime_config import runtime_config
from ..runtime_database import database_manager
from .auth import is_admin, is_sysadmin
from .text_preview import compatible_template, literal, preview_guidance
from .admin_common import (
    _admin_state,
    _admin_translator,
    _build_pagination_row,
    _clear_admin_state,
    _clear_awaiting_input,
    _clear_sysadmin_state,
    _display_input_prompt,
    _panel_state,
    _register_keyboard_token,
    _reset_keyboard_tokens,
    _resolve_keyboard_token,
    _store_message_context,
    _sysadmin_translator,
)
from .common import _paginate, _set_awaiting_input
from .runtime_cache import _refresh_locale_overrides_cache


ADMIN_EDIT_TEXTS_PAGE_SIZE = 8


def _edit_texts_language(context, db: Database, user_id: Optional[int]) -> str:
    if context is None or not context.application:
        return "en"
    manager = context.application.bot_data.get("i18n")
    if not isinstance(manager, I18nManager):
        return "en"
    preferred = None
    if user_id is not None:
        try:
            preferred = db.get_player_language(user_id)
        except Exception:
            preferred = None
    return manager.resolve_language(preferred)


def _edit_texts_translations(context, language: str) -> Dict[str, Dict[str, str]]:
    if context is None or not context.application:
        return {}
    manager = context.application.bot_data.get("i18n")
    if not isinstance(manager, I18nManager):
        return {}
    translations = manager.available_translations().get(language, {})
    return translations if isinstance(translations, dict) else {}


def _edit_texts_overrides(context, db: Database, language: str) -> Dict[str, Dict[str, str]]:
    # Editing must show the same current values against which its session is fenced.
    if context is not None:
        _refresh_locale_overrides_cache(context, db)
    runtime = runtime_config(context)
    if runtime is not None:
        overrides = runtime.locale_overrides.get(language, {})
        return overrides if isinstance(overrides, dict) else {}
    if context and context.application:
        cached = context.application.bot_data.get("locale_overrides")
        if isinstance(cached, dict) and language in cached:
            overrides = cached.get(language)
            return overrides if isinstance(overrides, dict) else {}
    try:
        overrides = db.get_locale_overrides(language)
    except Exception:
        return {}
    if context and context.application:
        context.application.bot_data["locale_overrides"] = db.get_locale_overrides()
    return overrides


def _truncate_preview(text: str, limit: int = 60) -> str:
    normalized = (text or "").replace("\n", " ").strip()
    if len(normalized) <= limit:
        return normalized
    return normalized[: max(0, limit - 1)].rstrip() + "…"


def _resolve_edit_texts_context(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    category: str,
    key: str,
) -> str:
    resolved = resolve_editable_locale_context(translations, overrides, category, key)
    return resolved or category


def _edit_texts_current_value(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    category: str,
    key: str,
    *,
    context: Optional[str] = None,
) -> Tuple[str, Optional[str], str, str]:
    resolved_context = context or _resolve_edit_texts_context(
        translations, overrides, category, key
    )
    base_value = (
        translations.get(resolved_context, {}).get(key, "")
        if isinstance(translations, Mapping)
        else ""
    )
    override_value = None
    if isinstance(overrides, Mapping):
        override_value = overrides.get(resolved_context, {}).get(key)
    current_value = override_value if override_value is not None else base_value
    return base_value, override_value, current_value, resolved_context


def _default_text_template(context, language, text_context, key):
    manager = context.application.bot_data.get("i18n")
    if not isinstance(manager, I18nManager):
        return ""
    candidates = (language, manager.resolve_language(manager.config.default_language), "en")
    for code in dict.fromkeys(candidates):
        value = manager.available_translations().get(code, {}).get(text_context, {}).get(key)
        if value:
            return value
    return ""


def _capture_text_session(context, state, db, actor, *, for_input=False):
    manager = database_manager(context)
    state["text_session"] = {
        "db": db, "actor": actor,
        "generation": manager.generation if manager else None,
        "language": state.get("edit_texts_language"),
        "overrides": db.get_locale_overrides(),
        "selection": tuple(state.get(k) for k in
                           ("edit_texts_category", "edit_texts_context", "edit_texts_key")),
    }
    _reset_keyboard_tokens(state, "edit_text_actions")
    token = _register_keyboard_token(state, "edit_text_actions", state["text_session"])
    state.pop("input_help_callback", None)
    if for_input:
        state["input_help_callback"] = f"admin:edit_texts:help:{token}"
    return token


def _text_session_live(context, state, db, actor):
    session = state.get("text_session")
    manager = database_manager(context)
    config = context.application.bot_data["config"]
    return (session and session["db"] is db
            and context.application.bot_data.get("db") is db
            and session["actor"] == actor
            and session["generation"] == (manager.generation if manager else None)
            and session["language"] == _edit_texts_language(context, db, actor)
            and session["overrides"] == db.get_locale_overrides()
            and session["selection"] == tuple(state.get(k) for k in
                ("edit_texts_category", "edit_texts_context", "edit_texts_key"))
            and (is_admin(actor, config, db) or is_sysadmin(actor, config, db)))


async def _reject_text_input(context, state, db, message):
    actor = getattr(getattr(message, "from_user", None), "id", None)
    if _text_session_live(context, state, db, actor):
        return False
    _clear_awaiting_input(context)
    if message is not None:
        await message.reply_text(state["translator"]("edit_texts", "selection_expired"))
    return True


def _format_language_label(code: str, config: BotConfig) -> str:
    languages = config.languages or {}
    meta = languages.get(code)
    flag = getattr(meta, "flag", "") if meta else ""
    name = getattr(meta, "name", code.upper()) if meta else code.upper()
    label = f"{flag} {name}".strip()
    return label or code.upper()


def _admin_i18n_keyboard(
    config: BotConfig,
    translate: Translator,
    *,
    prefix: str = "admin",
    back_callback: str = "admin:panel:back",
) -> InlineKeyboardMarkup:
    toggle_label = translate(
        "admin_i18n",
        "toggle_disable" if config.enable_i18n else "toggle_enable",
        default=(
            "❌ Disable language selection"
            if config.enable_i18n
            else "✅ Enable language selection"
        ),
    )

    rows: List[List[InlineKeyboardButton]] = [
        [InlineKeyboardButton(text=toggle_label, callback_data=f"{prefix}:i18n:toggle")]
    ]

    if config.languages:
        set_default_label = translate(
            "admin_i18n",
            "set_default",
            default="🌐 Set default language",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=set_default_label,
                    callback_data=f"{prefix}:i18n:default",
                )
            ]
        )

    back_label = translate("general", "back", default="⬅️ Back")
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def _admin_default_language_keyboard(
    config: BotConfig,
    translate: Translator,
    *,
    prefix: str = "admin",
    back_callback: str = "admin:i18n:back",
) -> InlineKeyboardMarkup:
    languages = config.languages or {}
    current = (config.default_language or "en").strip()
    rows: List[List[InlineKeyboardButton]] = []
    for code in languages:
        label = _format_language_label(code, config)
        if code == current:
            label = f"✅ {label}"
        rows.append(
            [
                InlineKeyboardButton(
                    text=label, callback_data=f"{prefix}:i18n:set:{code}"
                )
            ]
        )

    back_label = translate("general", "back", default="⬅️ Back")
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


async def _render_admin_i18n_menu(
    query,
    translate: Translator,
    config: BotConfig,
    *,
    highlight: Optional[str] = None,
    prefix: str = "admin",
    back_callback: str = "admin:panel:back",
) -> None:
    heading = translate("admin_i18n", "heading", default="🌐 Language selection")
    status_label = translate(
        "admin_i18n",
        "status_enabled" if config.enable_i18n else "status_disabled",
        default=(
            "Language selection is currently enabled."
            if config.enable_i18n
            else "Language selection is currently disabled."
        ),
    )
    default_label = _format_language_label(config.default_language, config)
    default_line = translate(
        "admin_i18n",
        "default_language",
        default="Default language: <b>{language_name}</b>.",
        language_name=escape(default_label),
    )
    lines = [f"<b>{escape(heading)}</b>", status_label, default_line]
    if highlight:
        lines.append(highlight)
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=_admin_i18n_keyboard(
            config, translate, prefix=prefix, back_callback=back_callback
        ),
    )


async def _admin_i18n(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
    *,
    prefix: str = "admin",
    state_key: str = "admin_state",
    translator_factory=_admin_translator,
    back_callback: str = "admin:panel:back",
) -> None:
    state = _panel_state(context, state_key)
    user_id = query.from_user.id if query else state.get("user_id")
    translate = translator_factory(context, user_id)
    state["translator"] = translate
    state["flow"] = "i18n"

    if not params or not params[0]:
        await _render_admin_i18n_menu(
            query, translate, config, prefix=prefix, back_callback=back_callback
        )
        return

    command = params[0]
    if command == "back":
        await _render_admin_i18n_menu(
            query, translate, config, prefix=prefix, back_callback=back_callback
        )
        return

    if command == "toggle":
        enabled = db.set_enable_i18n(not config.enable_i18n)
        config.enable_i18n = enabled
        if context.application and isinstance(
            context.application.bot_data.get("config"), BotConfig
        ):
            context.application.bot_data["config"].enable_i18n = enabled
        highlight = translate(
            "admin_i18n",
            "updated_enabled" if enabled else "updated_disabled",
            default=(
                "Language selection enabled."
                if enabled
                else "Language selection disabled."
            ),
        )
        await _render_admin_i18n_menu(
            query,
            translate,
            config,
            highlight=highlight,
            prefix=prefix,
            back_callback=back_callback,
        )
        return

    if command == "default":
        if not config.languages:
            await query.answer(
                translate(
                    "admin_i18n",
                    "languages_missing",
                    default="No languages are configured.",
                ),
                show_alert=True,
            )
            await _render_admin_i18n_menu(
                query, translate, config, prefix=prefix, back_callback=back_callback
            )
            return
        prompt = translate(
            "admin_i18n",
            "choose_default",
            default="Choose a default language:",
        )
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=_admin_default_language_keyboard(
                config,
                translate,
                prefix=prefix,
                back_callback=f"{prefix}:i18n:back",
            ),
        )
        return

    if command == "set" and len(params) > 1:
        code = params[1]
        if code not in (config.languages or {}):
            await query.answer(
                translate(
                    "admin_i18n",
                    "language_unavailable",
                    default="Language not available.",
                ),
                show_alert=True,
            )
            return
        config.default_language = db.set_default_language(code)
        if context.application and isinstance(
            context.application.bot_data.get("config"), BotConfig
        ):
            context.application.bot_data["config"].default_language = config.default_language

        i18n_manager = None
        if context.application:
            i18n_manager = context.application.bot_data.get("i18n")

        language_name = escape(_format_language_label(code, config))
        default_highlight = "Default language updated to {language_name}."
        if isinstance(i18n_manager, I18nManager):
            preferred_language = None
            try:
                if user_id is not None:
                    preferred_language = db.get_player_language(user_id)
            except Exception:
                preferred_language = None
            highlight_language = (config.default_language or "").strip() or preferred_language
            highlight = i18n_manager.translate(
                "admin_i18n",
                "default_updated",
                language=highlight_language,
                default=default_highlight,
                language_name=language_name,
            )
        else:
            highlight = default_highlight.format(language_name=language_name)

        await _render_admin_i18n_menu(
            query,
            translate,
            config,
            highlight=highlight,
            prefix=prefix,
            back_callback=back_callback,
        )
        return

    await query.answer()


async def _render_admin_edit_texts_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    _clear_awaiting_input(context)
    state.pop("text_session", None)
    state.pop("input_help_callback", None)
    _reset_keyboard_tokens(state, "edit_text_actions")
    translate = state.get("translator")
    user_id = getattr(getattr(query, "from_user", None), "id", None)
    if not translate:
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    language = state.get("edit_texts_language") or _edit_texts_language(
        context, db, user_id
    )
    state["edit_texts_language"] = language
    translations = _edit_texts_translations(context, language)
    overrides = _edit_texts_overrides(context, db, language)
    categories = list_editable_locale_categories(translations, overrides)
    heading = translate("edit_texts", "heading", default="📝 Edit texts")
    if not categories:
        empty_text = translate(
            "edit_texts",
            "empty",
            default="No editable texts available.",
        )
        text = f"<b>{escape(heading)}</b>\n\n{empty_text}"
        if highlight:
            text = f"{text}\n\n{highlight}"
        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate("edit_texts", "back", default="⬅️ Back"),
                        callback_data="admin:panel:back",
                    )
                ]
            ]
        )
        if query is not None:
            _store_message_context(state, query)
            await query.edit_message_text(
                text, parse_mode=ParseMode.HTML, reply_markup=keyboard
            )
            return
        message_context = state.get("message_context")
        if message_context:
            await context.bot.edit_message_text(
                chat_id=message_context["chat_id"],
                message_id=message_context["message_id"],
                text=text,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
        return

    selected_category = state.get("edit_texts_category")
    if not selected_category or selected_category not in categories:
        selected_category = categories[0]
    page = state.get("edit_texts_page", 1)
    try:
        page = max(1, int(page))
    except (TypeError, ValueError):
        page = 1
    keys = list_editable_locale_keys(translations, overrides, selected_category)
    visible_keys, total_pages, current_page = _paginate(
        keys, page - 1, per_page=ADMIN_EDIT_TEXTS_PAGE_SIZE
    )
    page = current_page + 1
    state["edit_texts_category"] = selected_category
    state["edit_texts_page"] = page
    _capture_text_session(context, state, db, user_id or state.get("text_actor"))
    entries: List[Dict[str, Any]] = []
    namespace = f"admin:edit_texts:key:{selected_category}"
    _reset_keyboard_tokens(state, namespace)
    for key in visible_keys:
        _, _, current_value, _ = _edit_texts_current_value(
            translations, overrides, selected_category, key
        )
        token = _register_keyboard_token(state, namespace, key, prefix="k")
        entries.append(
            {
                "nickname": key,
                "key": key,
                "current_value": _truncate_preview(current_value),
                "callback_data": f"admin:edit_texts:text:{token}",
            }
        )
    has_next = current_page + 1 < total_pages
    keyboard = admin_edit_texts_keyboard(
        categories,
        entries,
        page=page,
        has_next=has_next,
        translate=translate,
        back_callback="admin:panel:back",
    )
    header = translate(
        "edit_texts",
        "summary",
        default=(
            "Category: <code>{category}</code>\n"
            "Language: <code>{language_label}</code>"
        ),
        category=escape(selected_category),
        language_label=escape(language),
    )
    text = f"<b>{escape(heading)}</b>\n\n{header}"
    if not keys:
        empty_category = translate(
            "edit_texts",
            "empty_category",
            default="No entries in this category.",
        )
        text = f"{text}\n\n{empty_category}"
    if highlight:
        text = f"{text}\n\n{highlight}"
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _render_admin_edit_texts_detail(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    user_id = getattr(getattr(query, "from_user", None), "id", None)
    if not translate:
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    language = state.get("edit_texts_language") or _edit_texts_language(
        context, db, user_id
    )
    state["edit_texts_language"] = language
    category = state.get("edit_texts_category")
    key = state.get("edit_texts_key")
    resolved_context = state.get("edit_texts_context")
    if not category or not key:
        if query is not None:
            await query.answer(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                ),
                show_alert=True,
            )
        return
    translations = _edit_texts_translations(context, language)
    overrides = _edit_texts_overrides(context, db, language)
    base_value, override_value, current_value, resolved_context = _edit_texts_current_value(
        translations,
        overrides,
        category,
        key,
        context=resolved_context,
    )
    base_value = _default_text_template(context, language, resolved_context, key)
    state["edit_texts_context"] = resolved_context
    heading = translate(
        "edit_texts",
        "detail_heading",
        default="Edit text entry",
    )
    lines = [f"<b>{escape(heading)}</b>",
             translate("edit_texts", "detail_context", text_context=literal(resolved_context, 180)),
             preview_guidance(translate, language, key, base_value, override_value)]
    action_token = _capture_text_session(context, state, db, user_id or state.get("text_actor"))
    if highlight:
        lines.append(highlight)
    text = "\n".join(lines)
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=translate(
                        "edit_texts",
                        "edit",
                        default="✏️ Edit",
                    ),
                    callback_data=f"admin:edit_texts:edit:{action_token}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate(
                        "edit_texts",
                        "remove_override",
                        default="🗑️ Remove override",
                    ),
                    callback_data=f"admin:edit_texts:remove:{action_token}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("edit_texts", "back", default="⬅️ Back"),
                    callback_data="admin:edit_texts",
                )
            ],
        ]
    )
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = state.get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _admin_edit_texts(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    command = params[0] if params else ""
    actor = query.from_user.id if query else None
    if command in {"text", "edit", "remove", "help", "resume"}:
        valid = _text_session_live(context, state, db, actor)
        if command in {"edit", "remove", "help", "resume"}:
            saved = (_resolve_keyboard_token(context, "edit_text_actions", params[1])
                     if len(params) == 2 else None)
            valid = valid and saved is state.get("text_session")
        if command in {"help", "resume"}:
            valid = (valid and len(params) == 2 and state.get("input_help_callback") == f"admin:edit_texts:help:{params[1]}"
                     and context.user_data.get("awaiting_input", {}).get("handler", "").startswith("edit_texts_")
                     and isinstance(state.get("input_header"), str))
        if not valid:
            await query.answer(translate("edit_texts", "selection_expired"), show_alert=True)
            return
    state["text_actor"] = actor
    state["translator"] = translate
    state["flow"] = "edit_texts"
    language = state["edit_texts_language"] = _edit_texts_language(
        context, db, query.from_user.id if query else None
    )

    if not params or not params[0] or params[0] == "back":
        await _render_admin_edit_texts_menu(context, state, db, query=query)
        return

    command = params[0]
    if command == "category":
        category = params[1] if len(params) > 1 else None
        page = None
        if len(params) > 3 and params[2] == "page":
            try:
                page = int(params[3])
            except (TypeError, ValueError):
                page = None
        if category:
            state["edit_texts_category"] = category
            state.pop("edit_texts_key", None)
            state.pop("edit_texts_context", None)
        if page is not None:
            state["edit_texts_page"] = max(1, page)
        await _render_admin_edit_texts_menu(context, state, db, query=query)
        return

    if command == "page" and len(params) > 1:
        try:
            page = max(1, int(params[1]))
        except (TypeError, ValueError):
            page = 1
        state["edit_texts_page"] = page
        await _render_admin_edit_texts_menu(context, state, db, query=query)
        return

    if command == "text" and len(params) > 1:
        category = state.get("edit_texts_category")
        if not category:
            await _render_admin_edit_texts_menu(context, state, db, query=query)
            return
        token = params[1]
        namespace = f"admin:edit_texts:key:{category}"
        key = _resolve_keyboard_token(context, namespace, token)
        if not key:
            await query.answer(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                ),
                show_alert=True,
            )
            return
        translations = _edit_texts_translations(context, language)
        overrides = _edit_texts_overrides(context, db, language)
        resolved_context = _resolve_edit_texts_context(translations, overrides, category, key)
        state["edit_texts_key"] = key
        state["edit_texts_context"] = resolved_context
        await _render_admin_edit_texts_detail(context, state, db, query=query)
        return

    if command in {"help", "resume"}:
        if command == "resume":
            await _display_input_prompt(context, state, state["input_header"], query=query)
        else:
            await query.edit_message_text(
                state["input_header"], parse_mode=ParseMode.HTML,
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(
                    text=translate("edit_texts", "help_back"),
                    callback_data=f"admin:edit_texts:resume:{params[1]}")]]))
        return

    if command == "edit":
        category = state.get("edit_texts_category")
        key = state.get("edit_texts_key")
        language = state.get("edit_texts_language")
        if not category or not key or not language:
            await query.answer(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                ),
                show_alert=True,
            )
            return
        resolved_context = state.get("edit_texts_context")
        translations = _edit_texts_translations(context, language)
        overrides = _edit_texts_overrides(context, db, language)
        base_value, override_value, current_value, resolved_context = _edit_texts_current_value(
            translations,
            overrides,
            category,
            key,
            context=resolved_context,
        )
        base_value = _default_text_template(context, language, resolved_context, key)
        state["edit_texts_context"] = resolved_context
        header = translate(
            "edit_texts",
            "prompt",
            default="Send the new value for <b>{text_context}.{text_key}</b>:",
            text_context=literal(resolved_context, 180),
            text_key=literal(key, 180),
        )
        header += "\n\n" + preview_guidance(translate, language, key, base_value, override_value)
        state["input_help_callback"] = f"admin:edit_texts:help:{params[1]}"
        state.update(
            {
                "input_header": header,
                "input_back_callback": "admin:edit_texts",
                "input_cancel_callback": "admin:edit_texts:back",
            }
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "edit_texts_value",
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if command == "add":
        language = state.get("edit_texts_language") or _edit_texts_language(
            context, db, query.from_user.id if query else None
        )
        state["edit_texts_language"] = language
        categories = list_edit_texts_category_ids()
        category_list = ", ".join(f"<code>{escape(category)}</code>" for category in categories)
        header = translate(
            "edit_texts",
            "add_category_prompt",
            default="Enter the category for the new key: {categories}",
            categories=category_list,
        )
        state.update(
            {
                "edit_texts_add_categories": categories,
                "input_header": header,
                "input_back_callback": "admin:edit_texts",
                "input_cancel_callback": "admin:edit_texts:back",
            }
        )
        _capture_text_session(context, state, db, actor, for_input=True)
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "edit_texts_add_category",
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if command == "remove":
        category = state.get("edit_texts_category")
        key = state.get("edit_texts_key")
        language = state.get("edit_texts_language")
        resolved_context = state.get("edit_texts_context")
        if not category or not key or not language:
            await query.answer(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                ),
                show_alert=True,
            )
            return
        overrides = _edit_texts_overrides(context, db, language)
        resolved_context = resolved_context or _resolve_edit_texts_context(
            _edit_texts_translations(context, language),
            overrides,
            category,
            key,
        )
        state["edit_texts_context"] = resolved_context
        existing_override = overrides.get(resolved_context, {}).get(key)
        if existing_override is None:
            await query.answer(
                translate(
                    "edit_texts",
                    "no_override",
                    default="No override to remove.",
                ),
                show_alert=True,
            )
            await _render_admin_edit_texts_detail(context, state, db, query=query)
            return
        try:
            removed = db.remove_locale_override(language, resolved_context, key)
        except OSError:
            await query.answer(translate("edit_texts", "save_failed"), show_alert=True)
            return
        _refresh_locale_overrides_cache(context, db)
        highlight = (
            translate(
                "edit_texts",
                "removed",
                default="Override removed for <b>{text_context}.{text_key}</b>.",
                text_context=escape(resolved_context),
                text_key=escape(key),
                value=escape(existing_override or ""),
            )
            if removed
            else translate(
                "edit_texts",
                "remove_failed",
                default="Unable to remove override.",
            )
        )
        state.pop("edit_texts_key", None)
        await _render_admin_edit_texts_menu(
            context, state, db, query=query, highlight=highlight
        )
        return

    await query.answer()


async def _admin_change_password(query, context, config: BotConfig, db: Database) -> None:
    translate = _admin_translator(context, query.from_user.id if query else None)
    await _start_password_change_flow(
        query,
        context,
        translate,
        back_callback="admin:panel:back",
        awaiting_flow="admin",
        state_key="admin_state",
    )


async def _start_password_change_flow(
    query,
    context,
    translate: Translator,
    *,
    back_callback: str,
    awaiting_flow: str,
    state_key: str,
) -> None:
    state = _panel_state(context, state_key)
    state["translator"] = translate
    _store_message_context(state, query)
    header = translate(
        "admin_password",
        "enter_new",
        default="Enter the new registration password.",
    )
    state.update(
        {
            "flow": "change_password",
            "input_header": header,
            "input_back_callback": back_callback,
            "input_cancel_callback": back_callback,
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": awaiting_flow,
            "handler": "registration_password",
            "input_type": "string",
            "error_message": translate(
                "validation",
                "password_required",
                default="Password cannot be empty.",
            ),
            "state_key": state_key,
        },
    )
    await _display_input_prompt(context, state, header, query=query)


async def _sysadmin_change_password(query, context) -> None:
    translate = _sysadmin_translator(context, query.from_user.id if query else None)
    await _start_password_change_flow(
        query,
        context,
        translate,
        back_callback="sysadmin:panel",
        awaiting_flow="sysadmin",
        state_key="sysadmin_state",
    )


def _edit_texts_add_categories(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
) -> List[str]:
    return list_edit_texts_category_ids()


async def _apply_edit_text_add_category(
    context, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    user_id = getattr(getattr(user_message, "from_user", None), "id", None)
    translate = state.get("translator") or _admin_translator(context, user_id)
    state["translator"] = translate
    if await _reject_text_input(context, state, db, user_message):
        return
    language = state.get("edit_texts_language") or _edit_texts_language(
        context, db, user_id
    )
    state["edit_texts_language"] = language
    translations = _edit_texts_translations(context, language)
    overrides = _edit_texts_overrides(context, db, language)
    categories = state.get("edit_texts_add_categories")
    if not isinstance(categories, list) or not categories:
        categories = _edit_texts_add_categories(translations, overrides)
        state["edit_texts_add_categories"] = categories
    category = text_value.strip()
    if not category or (categories and category not in categories):
        category_list = ", ".join(
            f"<code>{escape(entry)}</code>" for entry in categories
        )
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "edit_texts",
                    "add_category_invalid",
                    default="Please choose a valid category: {categories}",
                    categories=category_list,
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", "Enter a category"),
        )
        return
    state["edit_texts_category"] = category
    contexts = edit_texts_category_contexts(category)
    state["edit_texts_context"] = contexts[0] if contexts else category
    state.pop("edit_texts_key", None)
    header = translate(
        "edit_texts",
        "add_key_prompt",
        default="Enter the key name for <b>{text_context}</b>:",
        text_context=escape(state["edit_texts_context"]),
    )
    state.update(
        {
            "input_header": header,
            "input_back_callback": "admin:edit_texts",
            "input_cancel_callback": "admin:edit_texts:back",
        }
    )
    _capture_text_session(context, state, db, user_id, for_input=True)
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "edit_texts_add_key",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_edit_text_add_key(
    context, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    user_id = getattr(getattr(user_message, "from_user", None), "id", None)
    translate = state.get("translator") or _admin_translator(context, user_id)
    state["translator"] = translate
    if await _reject_text_input(context, state, db, user_message):
        return
    language = state.get("edit_texts_language")
    category = state.get("edit_texts_category")
    if not language or not category:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                )
            )
        return
    key = text_value.strip()
    if not key:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", "Enter a value"),
        )
        return
    translations = _edit_texts_translations(context, language)
    overrides = _edit_texts_overrides(context, db, language)
    existing_context = resolve_editable_locale_context(
        translations, overrides, category, key
    )
    if existing_context:
        _clear_awaiting_input(context)
        state["edit_texts_key"] = key
        state["edit_texts_context"] = existing_context
        state.pop("edit_texts_add_categories", None)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "edit_texts",
                    "add_key_exists",
                    default="That key already exists. Opening it for editing.",
                )
            )
        await _render_admin_edit_texts_detail(context, state, db)
        return
    state["edit_texts_key"] = key
    state["edit_texts_context"] = state.get("edit_texts_context")
    header = translate(
        "edit_texts",
        "add_value_prompt",
        default="Send the value for <b>{text_context}.{text_key}</b>:",
        text_context=literal(state.get("edit_texts_context") or category, 180),
        text_key=literal(key, 180),
    )
    header += "\n\n" + preview_guidance(translate, language, key, "", None)
    state.update(
        {
            "input_header": header,
            "input_back_callback": "admin:edit_texts",
            "input_cancel_callback": "admin:edit_texts:back",
        }
    )
    _capture_text_session(context, state, db, user_id, for_input=True)
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "edit_texts_add_value",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_edit_text_update(
    context, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    user_id = getattr(getattr(user_message, "from_user", None), "id", None)
    translate = state.get("translator") or _admin_translator(context, user_id)
    state["translator"] = translate
    if await _reject_text_input(context, state, db, user_message):
        return
    language = state.get("edit_texts_language")
    category = state.get("edit_texts_category")
    key = state.get("edit_texts_key")
    resolved_context = state.get("edit_texts_context")
    if not language or not category or not key:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                )
            )
        return
    value = text_value.strip()
    if not value:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                )
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", "Enter a value"),
        )
        return
    translations = _edit_texts_translations(context, language)
    overrides = _edit_texts_overrides(context, db, language)
    resolved_context = resolved_context or _resolve_edit_texts_context(
        translations, overrides, category, key
    )
    state["edit_texts_context"] = resolved_context
    default = _default_text_template(context, language, resolved_context, key)
    if not compatible_template(value, default, translate):
        if user_message is not None:
            await user_message.reply_text(translate("edit_texts", "invalid_template"))
        await _display_input_prompt(context, state, state["input_header"])
        return
    try:
        db.set_locale_override(language, resolved_context, key, value)
    except OSError:
        if user_message is not None:
            await user_message.reply_text(translate("edit_texts", "save_failed"))
        return
    _refresh_locale_overrides_cache(context, db)
    _clear_awaiting_input(context)
    highlight = translate(
        "edit_texts",
        "updated",
        default="Updated <b>{text_context}.{text_key}</b>.",
        text_context=escape(resolved_context),
        text_key=literal(key, 180),
        value=literal(value),
    )
    state.pop("edit_texts_key", None)
    await _render_admin_edit_texts_menu(
        context, state, db, highlight=highlight
    )


async def _apply_edit_text_add_value(
    context, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    user_id = getattr(getattr(user_message, "from_user", None), "id", None)
    translate = state.get("translator") or _admin_translator(context, user_id)
    state["translator"] = translate
    if await _reject_text_input(context, state, db, user_message):
        return
    language = state.get("edit_texts_language")
    category = state.get("edit_texts_category")
    key = state.get("edit_texts_key")
    resolved_context = state.get("edit_texts_context")
    if not language or not category or not key:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "edit_texts",
                    "selection_expired",
                    default="Selection expired.",
                )
            )
        return
    value = text_value.strip()
    if not value:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                )
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", "Enter a value"),
        )
        return
    translations = _edit_texts_translations(context, language)
    overrides = _edit_texts_overrides(context, db, language)
    resolved_context = resolved_context or edit_texts_category_contexts(category)[0]
    resolved_context = resolved_context or _resolve_edit_texts_context(
        translations, overrides, category, key
    )
    state["edit_texts_context"] = resolved_context
    default = _default_text_template(context, language, resolved_context, key)
    if not compatible_template(value, default, translate):
        if user_message is not None:
            await user_message.reply_text(translate("edit_texts", "invalid_template"))
        await _display_input_prompt(context, state, state["input_header"])
        return
    try:
        db.set_locale_override(language, resolved_context, key, value)
    except OSError:
        if user_message is not None:
            await user_message.reply_text(translate("edit_texts", "save_failed"))
        return
    _refresh_locale_overrides_cache(context, db)
    _clear_awaiting_input(context)
    highlight = translate(
        "edit_texts",
        "added",
        default="Added <b>{text_context}.{text_key}</b>.\n\n<pre>{value}</pre>",
        text_context=escape(resolved_context),
        text_key=literal(key, 180),
        value=literal(value),
    )
    state.pop("edit_texts_key", None)
    state.pop("edit_texts_add_categories", None)
    await _render_admin_edit_texts_menu(
        context, state, db, highlight=highlight
    )


async def _apply_registration_password(
    context,
    config: BotConfig,
    db: Database,
    password_text: str,
    *,
    message=None,
    state_key: str = "admin_state",
    translator_factory=_admin_translator,
) -> None:
    state = _panel_state(context, state_key)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if message is not None and getattr(message, "from_user", None):
            user_id = message.from_user.id
        translate = translator_factory(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "change_password":
        if message is not None:
            await message.reply_text(
                translate(
                    "admin_password",
                    "expired",
                    default="Password update session expired. Please reopen the admin panel.",
                )
            )
        if state_key == "admin_state":
            _clear_admin_state(context)
        else:
            _clear_sysadmin_state(context)
        return
    new_password = password_text.strip()
    if not new_password:
        if message is not None:
            await message.reply_text(
                translate(
                    "validation",
                    "password_required",
                    default="Password cannot be empty.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "admin_password",
                    "enter_new",
                    default="Enter the new registration password.",
                ),
            ),
        )
        return

    normalized_password = db.set_registration_password(new_password)
    if context.application and "runtime_config" not in context.application.bot_data:
        context.application.bot_data["registration_password"] = normalized_password
        cfg = context.application.bot_data.get("config")
        if isinstance(cfg, BotConfig):
            cfg.registration_password = normalized_password
    confirmation = translate(
        "admin_password",
        "updated",
        default="Registration password updated.",
    )
    message_context = state.get("message_context")
    if state_key == "admin_state":
        _clear_admin_state(context)
    else:
        _clear_sysadmin_state(context)
    if message is not None:
        await message.reply_text(confirmation)
        return
    if message_context:
        await context.bot.edit_message_text(
            confirmation,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            reply_markup=admin_panel_keyboard(translate, move_number=int(db.snapshot()["global_variables"]["move_number"])),
        )
