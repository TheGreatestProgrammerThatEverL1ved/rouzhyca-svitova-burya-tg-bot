"""Entrypoint for the Telegram strategy bot."""
from __future__ import annotations

import asyncio
import ast
import io
import json
import logging
import os
import math
import operator
import re
import time
from datetime import datetime, timezone
from collections import defaultdict, deque
from html import escape
from pathlib import Path
import signal
import traceback
from typing import Any, Awaitable, Callable, Deque, Dict, Iterable, List, Mapping, Optional, Tuple
from copy import deepcopy
from uuid import uuid4

from dotenv import find_dotenv, set_key
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, InputFile, Message, Update
from telegram.constants import ParseMode
from telegram.error import BadRequest, TelegramError
from telegram.ext import (
    AIORateLimiter,
    ApplicationBuilder,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

from .config import (
    BotConfig,
    _parse_admin_ids,
    load_config,
    parse_passive_effects,
    passive_effects_to_dict,
    resource_caps_to_dict,
)
from .database import (
    DEFAULT_DB,
    Database,
    ControlDecisionChoiceResult,
    country_record_from_template,
    initialise_from_config,
)
from .i18n import (
    I18nManager,
    Translator,
    edit_texts_category_contexts,
    resolve_editable_locale_context,
    list_editable_locale_categories,
    list_edit_texts_category_ids,
    list_editable_locale_keys,
)
from .keyboards import (
    admin_panel_keyboard,
    admin_edit_texts_keyboard,
    countries_keyboard,
    build_language_keyboard,
    main_menu,
    signature_buttons,
    control_decision_admin_keyboard,
    control_decision_changes_editor_keyboard,
    control_decision_change_options_keyboard,
    control_decision_player_keyboard,
    sysadmin_panel_keyboard,
    trade_creation_keyboard,
    trade_notification_keyboard,
    tradable_resource_keyboard,
    trades_menu,
    wars_admin_keyboard,
)
from .logging_utils import (
    actor_from_user,
    configure_game_logger,
    get_game_logger,
    log_game_event,
    system_actor,
    DEFAULT_AUDIT_LOG_PATH,
)
from .models import (
    BASE_RESOURCES,
    Country,
    DEFAULT_TRADABLE_RESOURCES,
    Trade,
    render_markdown_html,
)
from .resource_filters import (
    all_resource_names as _all_resource_names,
    resource_list_for_country,
    resource_storage_for_country,
    shared_base_resources as _shared_base_resources,
)
from .utils import (
    build_country,
    calculate_production,
    enforce_caps,
    format_trade_offer,
    format_resource_label,
    _humanize_resource_name,
    player_country,
    trade_from_record,
    trade_to_record,
)


WELCOME_INTRO = (
    "<b>Welcome to the Strategy Bot!</b>\n"
    "Coordinate with your allies, negotiate trades, and manage your nation."
)
WELCOME_REGISTRATION_HINT = (
    "To get started, please register using <code>/password &lt;your_password&gt;</code>."
)


ADMIN_RULES_OVERVIEW_TITLE = "<b>Global rules</b>"
ADMIN_RULES_NO_RULES = "No rules configured."
ADMIN_RULES_SELECT_PROMPT = "Select a rule to toggle it or edit its modifiers."
ADMIN_RULES_STATUS_ENABLED = "Enabled"
ADMIN_RULES_STATUS_DISABLED = "Disabled"
ADMIN_RULES_STATUS_ENABLED_SUMMARY = ADMIN_RULES_STATUS_ENABLED.lower()
ADMIN_RULES_STATUS_DISABLED_SUMMARY = ADMIN_RULES_STATUS_DISABLED.lower()
ADMIN_RULES_NO_MODIFIERS = "No modifiers configured."
ADMIN_RULES_NO_MODIFIERS_SUMMARY = "no modifiers"
ADMIN_RULES_TOGGLE_ENABLE = "✅ Enable rule"
ADMIN_RULES_TOGGLE_DISABLE = "❌ Disable rule"
ADMIN_RULES_NO_MODIFIERS_AVAILABLE = "No modifiers available"
ADMIN_RULES_BACK_TO_LIST = "⬅️ Rule list"
ADMIN_EDIT_TEXTS_PAGE_SIZE = 8
ADMIN_EDIT_TEXTS_PAGE_SIZE = 8

APP_LOG_BUFFER: Deque[str] = deque(maxlen=200)
_APP_LOG_HANDLER: Optional[logging.Handler] = None
APP_LOG_FORMATTER = logging.Formatter(
    "%(asctime)s %(levelname)s %(name)s: %(message)s"
)
ERROR_ALERT_SUPPRESSION_SECONDS = 300
_LAST_ERROR_ALERTS: Dict[str, float] = {}
_HTML_TAG_RE = re.compile(r"</?[a-z][^>]*>", re.IGNORECASE)


class _BufferingLogHandler(logging.Handler):
    def __init__(self, buffer: Deque[str]) -> None:
        super().__init__(level=logging.INFO)
        self.buffer = buffer
        self.setFormatter(APP_LOG_FORMATTER)

    def emit(self, record: logging.LogRecord) -> None:  # pragma: no cover - thin wrapper
        try:
            message = self.format(record)
        except Exception:
            message = record.getMessage()
        self.buffer.append(message)


def _ensure_app_log_handler() -> None:
    global _APP_LOG_HANDLER
    if _APP_LOG_HANDLER is not None:
        return
    handler = _BufferingLogHandler(APP_LOG_BUFFER)
    logging.getLogger().addHandler(handler)
    _APP_LOG_HANDLER = handler


def _message_text_with_entities(message: Optional[Message]) -> str:
    if message is None or message.text is None:
        return ""
    if message.entities or message.caption_entities:
        return message.text_html or message.text_markdown_v2 or message.text or ""
    return message.text or ""


def _render_stored_text(text: str, *, allow_markdown: bool = False) -> str:
    if not text:
        return ""
    if _HTML_TAG_RE.search(text):
        return text
    if allow_markdown:
        return render_markdown_html(text)
    return escape(text)


def _application_log_candidates() -> List[Path]:
    candidates: List[Path] = []
    for env_var in ("APP_LOG_PATH", "APPLICATION_LOG_PATH", "APP_LOG_FILE"):
        candidate = os.getenv(env_var)
        if candidate:
            candidates.append(Path(candidate))
    candidates.extend([
        Path("application.log"),
        Path("data") / "application.log",
        Path("logs") / "application.log",
    ])
    unique: List[Path] = []
    seen: set[str] = set()
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        unique.append(path)
    return unique


def _read_application_logs() -> tuple[Optional[Path], List[str]]:
    for path in _application_log_candidates():
        if path.exists():
            try:
                return path, path.read_text(encoding="utf-8").splitlines()
            except OSError:
                break
    return None, list(APP_LOG_BUFFER)


def _exception_signature(error: BaseException | None) -> str:
    if error is None:
        return "unknown"
    return f"{type(error).__name__}:{error}"


def _format_exception_details(error: BaseException | None) -> str:
    if error is None:
        return "No exception information available."
    formatted = "".join(traceback.format_exception(error)).strip()
    return formatted or repr(error)


def _is_message_not_modified_error(error: BaseException | None) -> bool:
    if not isinstance(error, BadRequest):
        return False
    message = str(error)
    return "message is not modified" in message.lower()


def _summarize_update_for_alert(update: object) -> str:
    if update is None:
        return "Update summary: unavailable"
    callback_query = getattr(update, "callback_query", None)
    callback_data = getattr(callback_query, "data", None) if callback_query else None
    from_user = None
    if callback_query:
        from_user = getattr(callback_query, "from_user", None)
    from_user = from_user or getattr(update, "effective_user", None)
    from_user_id = getattr(from_user, "id", None) if from_user else None
    from_username = getattr(from_user, "username", None) if from_user else None
    message = getattr(update, "effective_message", None)
    if message is None:
        message = getattr(update, "message", None)
    if message is None and callback_query is not None:
        message = getattr(callback_query, "message", None)
    chat_id = None
    message_id = None
    reply_markup = None
    if message is not None:
        chat = getattr(message, "chat", None)
        chat_id = getattr(chat, "id", None) if chat else None
        message_id = getattr(message, "message_id", None)
        reply_markup = getattr(message, "reply_markup", None)
    inline_keyboard = (
        getattr(reply_markup, "inline_keyboard", None) if reply_markup else None
    )
    keyboard_summary = []
    if inline_keyboard:
        for row in inline_keyboard:
            row_summary = []
            for button in row:
                row_summary.append(
                    {
                        "text": str(getattr(button, "text", "")),
                        "callback_data": (
                            str(getattr(button, "callback_data", ""))
                            if getattr(button, "callback_data", None) is not None
                            else None
                        ),
                    }
                )
            keyboard_summary.append(row_summary)
    reply_markup_summary = json.dumps(keyboard_summary, ensure_ascii=False)
    username_display = f"@{from_username}" if from_username else "-"
    return (
        "Update summary:"
        f"\ncallback_data: {callback_data or '-'}"
        f"\nfrom_user: {from_user_id or '-'} ({username_display})"
        f"\nmessage: chat_id={chat_id or '-'} message_id={message_id or '-'}"
        f"\nreply_markup: {reply_markup_summary}"
    )


def _error_alert_suppressed(signature: str) -> bool:
    now = time.monotonic()
    last_sent = _LAST_ERROR_ALERTS.get(signature)
    if last_sent is not None and now - last_sent < ERROR_ALERT_SUPPRESSION_SECONDS:
        return True
    _LAST_ERROR_ALERTS[signature] = now
    return False


def _get_translator(context, user_id: Optional[int] = None) -> Translator:
    application = context.application if context else None
    def fallback(*_args, **kwargs):
        default_value = kwargs.get("default", "")
        if not isinstance(default_value, str):
            return default_value
        try:
            return default_value.format(**{k: v for k, v in kwargs.items() if k != "default"})
        except Exception:
            return default_value
    if application is None:
        return fallback
    manager = application.bot_data.get("i18n")
    if not isinstance(manager, I18nManager):
        return fallback
    preferred = None
    db_candidate = None
    if user_id is not None:
        db_candidate = application.bot_data.get("db")
        if isinstance(db_candidate, Database):
            try:
                preferred = db_candidate.get_player_language(user_id)
            except Exception:
                preferred = None
    resolved_language = manager.resolve_language(preferred)
    overrides: Dict[str, Dict[str, Dict[str, str]]] = {}
    cached_overrides = application.bot_data.get("locale_overrides")
    if isinstance(cached_overrides, dict):
        overrides = cached_overrides
    elif isinstance(application.bot_data.get("text_overrides"), dict):
        overrides = application.bot_data.get("text_overrides", {})
    if not overrides and isinstance(db_candidate, Database):
        try:
            overrides = db_candidate.get_locale_overrides()
            application.bot_data["locale_overrides"] = overrides
        except Exception:
            overrides = {}

    def _translator(context_name: str, key: str, **kwargs: Any) -> str:
        return manager.translate(
            context_name,
            key,
            language=resolved_language,
            overrides=overrides,
            **kwargs,
        )

    return _translator


def _welcome_intro_text(translate: Translator) -> str:
    text = translate("welcome", "intro", default=WELCOME_INTRO)
    return text or WELCOME_INTRO


def _welcome_hint_text(translate: Translator) -> str:
    text = translate("welcome", "registration_hint", default=WELCOME_REGISTRATION_HINT)
    return text or WELCOME_REGISTRATION_HINT


def _resolve_registration_password(
    context: ContextTypes.DEFAULT_TYPE,
    config: BotConfig,
    db: Database,
    *,
    require_password: bool = True,
) -> str:
    stored_password = db.get_registration_password().strip()
    if context.application:
        context.application.bot_data["registration_password"] = stored_password
    if not require_password:
        return ""

    if not stored_password:
        config_password = (config.registration_password or "").strip()
        env_password = (os.getenv("REGISTRATION_PASSWORD") or "").strip()
        fallback_password = config_password or env_password
        if fallback_password:
            stored_password = db.set_registration_password(fallback_password)
            if context.application:
                context.application.bot_data["registration_password"] = stored_password

    return stored_password


def _sysadmin_panel_markup(
    db: Database,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    return sysadmin_panel_keyboard(
        translate,
        registration_password_required=db.get_registration_password_required(),
    )


ADMIN_PAGE_SIZE = 10


PURCHASABLE_BUILDINGS = {
    "factories": {
        "fallback_label": "Factory",
        "label_key": "factory",
        "modifier_key": "factory_cost_multiplier",
    },
    "military_factories": {
        "fallback_label": "Military Factory",
        "label_key": "military_factory",
        "modifier_key": "military_factory_cost_multiplier",
    },
    "shipyards": {
        "fallback_label": "Shipyard",
        "label_key": "shipyard",
        "modifier_key": "shipyard_cost_multiplier",
    },
}

MODIFIER_LABELS = {
    "factory_production": {"label": "Factory production"},
    "military_factory_production": {"label": "Military factory production"},
    "shipyard_production": {"label": "Shipyard production"},
    "division_cap_multiplier": {"label": "Division cap multiplier"},
    "ship_cap_multiplier": {"label": "Ship cap multiplier"},
    "factory_cost_multiplier": {"label": "Factory cost multiplier"},
    "military_factory_cost_multiplier": {
        "label": "Military factory cost multiplier",
    },
    "shipyard_cost_multiplier": {
        "label": "Shipyard cost multiplier",
    },
}
MODIFIER_ALIASES = {"income_multiplier": "factory_production"}


def _canonical_modifier_key(modifier_key: str) -> str:
    return MODIFIER_ALIASES.get(modifier_key, modifier_key)


def _modifier_value(
    values: Dict[str, float],
    modifier_key: str,
    defaults: Optional[Dict[str, float]] = None,
) -> Optional[float]:
    canonical = _canonical_modifier_key(modifier_key)
    if canonical in values:
        return values[canonical]
    if canonical != modifier_key and modifier_key in values:
        return values[modifier_key]
    for alias, target in MODIFIER_ALIASES.items():
        if target == canonical and alias in values:
            return values[alias]
    if defaults is None:
        return None
    return defaults.get(canonical, defaults.get(modifier_key, 1.0))

RULE_DEFINITIONS = {
    "double_money_on_full_happiness": {
        "label": "Double money on full happiness",
        "modifiers": {
            "multiplier": {
                "type": "float",
                "label": "Money multiplier",
                "min": 1.0,
            },
            "happiness_threshold": {
                "type": "int",
                "label": "Happiness threshold",
                "min": 0,
                "max": 100,
            },
        },
    },
    "broadcast_standard_trades": {
        "label": "Broadcast standard trades",
        "modifiers": {},
    },
}


def _keyboard_token_store(state: Dict) -> Dict[str, Dict[str, Any]]:
    return state.setdefault("keyboard_tokens", {})


def _reset_keyboard_tokens(state: Dict, namespace: str) -> None:
    _keyboard_token_store(state).pop(namespace, None)


def _register_keyboard_token(
    state: Dict, namespace: str, value: str, *, prefix: str = "t"
) -> str:
    store = _keyboard_token_store(state)
    entry = store.setdefault(namespace, {"counter": 0, "values": {}})
    entry["counter"] += 1
    token = f"{prefix}{entry['counter']}"
    entry["values"][token] = value
    return token


def _resolve_keyboard_token(context, namespace: str, token: str) -> Optional[str]:
    state = context.user_data.get("admin_state", {}) if context else {}
    store = state.get("keyboard_tokens", {})
    entry = store.get(namespace)
    if not entry:
        return None
    return entry["values"].get(token)


def _paginate(items: Iterable, page: int, per_page: int = ADMIN_PAGE_SIZE) -> Tuple[List, int, int]:
    sequence = list(items)
    if not sequence:
        return [], 1, 0
    total_pages = max(1, math.ceil(len(sequence) / per_page))
    current_page = max(0, min(page, total_pages - 1))
    start = current_page * per_page
    end = start + per_page
    return sequence[start:end], total_pages, current_page


def _build_pagination_row(
    prefix: str,
    current_page: int,
    total_pages: int,
    *,
    translate: Optional[Translator] = None,
) -> List[InlineKeyboardButton]:
    row: List[InlineKeyboardButton] = []
    prev_text = (
        translate(
            "admin_list_navigation",
            "prev",
            default="⬅️ Prev",
        )
        if translate
        else "⬅️ Prev"
    )
    next_text = (
        translate(
            "admin_list_navigation",
            "next",
            default="Next ➡️",
        )
        if translate
        else "Next ➡️"
    )
    indicator_text = (
        translate(
            "admin_list_navigation",
            "page_indicator",
            default="{current}/{total}",
            current=current_page + 1,
            total=total_pages,
        )
        if translate
        else f"{current_page + 1}/{total_pages}"
    )
    if current_page > 0:
        row.append(
            InlineKeyboardButton(
                text=prev_text, callback_data=f"{prefix}:page:{current_page - 1}"
            )
        )
    row.append(InlineKeyboardButton(text=indicator_text, callback_data="admin:noop"))
    if current_page < total_pages - 1:
        row.append(
            InlineKeyboardButton(
                text=next_text, callback_data=f"{prefix}:page:{current_page + 1}"
            )
        )
    return row


def _resolve_admin_translator(
    context, translate: Optional[Translator] = None
) -> Optional[Translator]:
    if translate is not None:
        return translate
    if context is None:
        return None
    state = context.user_data.get("admin_state")
    if isinstance(state, dict):
        candidate = state.get("translator")
        if callable(candidate):
            return candidate
    return None


def _build_list_keyboard(
    context,
    items: Iterable,
    page: int,
    prefix: str,
    back_callback: str,
    label_builder,
    empty_label: str,
    *,
    token_prefix: str = "t",
    namespace: Optional[str] = None,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(list(items), page)
    state = _admin_state(context)
    token_namespace = namespace or prefix
    _reset_keyboard_tokens(state, token_namespace)
    translator = _resolve_admin_translator(context, translate)
    if visible:
        for item in visible:
            text, value = label_builder(item)
            token = _register_keyboard_token(
                state, token_namespace, value, prefix=token_prefix
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=text, callback_data=f"{prefix}:select:{token}"
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix, current_page, total_pages, translate=translator
                )
            )
    else:
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])
    if back_label is None:
        back_label = (
            translator("general", "back", default="⬅️ Back")
            if translator
            else "⬅️ Back"
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=back_label or "⬅️ Back", callback_data=back_callback
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _panel_state(context, key: str) -> Dict:
    return context.user_data.setdefault(key, {})


def _admin_state(context) -> Dict:
    return _panel_state(context, "admin_state")


def _sysadmin_state(context) -> Dict:
    return _panel_state(context, "sysadmin_state")


def _admin_translator(context, user_id: Optional[int] = None) -> Translator:
    state = context.user_data.get("admin_state")
    if not isinstance(state, dict):
        state = _admin_state(context)
    translator = state.get("translator")
    if translator is not None:
        return translator
    translator = _get_translator(context, user_id)
    state["translator"] = translator
    return translator


def _sysadmin_translator(context, user_id: Optional[int] = None) -> Translator:
    state = context.user_data.get("sysadmin_state")
    if not isinstance(state, dict):
        state = _sysadmin_state(context)
    translator = state.get("translator")
    if translator is not None:
        return translator
    translator = _get_translator(context, user_id)
    state["translator"] = translator
    return translator


def _clear_admin_state(context) -> None:
    context.user_data.pop("admin_state", None)
    _clear_awaiting_input(context)


def _clear_sysadmin_state(context) -> None:
    context.user_data.pop("sysadmin_state", None)
    _clear_awaiting_input(context)


def _announcement_state(context, state_key: str) -> Dict:
    if state_key == "admin_state":
        return _admin_state(context)
    return _sysadmin_state(context)


def _clear_announcement_state(context, state_key: str) -> None:
    if state_key == "admin_state":
        _clear_admin_state(context)
    else:
        _clear_sysadmin_state(context)


def _set_awaiting_input(context, descriptor: Dict) -> None:
    context.user_data["awaiting_input"] = descriptor


def _clear_awaiting_input(context) -> None:
    context.user_data.pop("awaiting_input", None)


def _store_message_context(state: Dict, query) -> None:
    message = getattr(query, "message", None)
    if message:
        state["message_context"] = {"chat_id": message.chat_id, "message_id": message.message_id}


def _resource_emojis(context) -> Dict[str, str]:
    if context.application:
        mapping = context.application.bot_data.get("resource_emojis")
        if isinstance(mapping, dict) and mapping:
            return mapping
    return {}


def _refresh_resource_caps_cache(context, db: Database) -> None:
    if context.application:
        context.application.bot_data["resource_caps"] = db.get_resource_caps()


def _refresh_locale_overrides_cache(context, db: Database) -> None:
    if context.application:
        context.application.bot_data["locale_overrides"] = db.get_locale_overrides()


def _refresh_application_cache(context, config: BotConfig, db: Database) -> None:
    if not context.application:
        return
    _sync_i18n_settings(config, db)
    tradable_resources = _initialise_tradable_resources(db, config)
    context.application.bot_data["tradable_resources"] = list(tradable_resources)
    snapshot = db.snapshot()
    context.application.bot_data["rules"] = dict(snapshot.get("rules", {}))
    context.application.bot_data["registration_password"] = db.get_registration_password()
    caps_snapshot = db.get_resource_caps()
    if not caps_snapshot and config.resource_caps:
        caps_snapshot = resource_caps_to_dict(config.resource_caps)
    context.application.bot_data["resource_caps"] = caps_snapshot
    _refresh_locale_overrides_cache(context, db)
    manager = context.application.bot_data.get("i18n")
    if isinstance(manager, I18nManager):
        default_language = manager.resolve_language(config.default_language)
        translations = manager.available_translations().get(default_language, {})
        emoji_map = dict(translations.get("resource_emojis", {})) if isinstance(translations, dict) else {}
        if config.resource_emojis:
            emoji_map.update(config.resource_emojis)
        context.application.bot_data["resource_emojis"] = emoji_map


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


def _current_move_number(snapshot: Mapping[str, Any]) -> int:
    try:
        move_number = int(snapshot.get("global_variables", {}).get("move_number", 1))
    except (TypeError, ValueError):
        move_number = 1
    return max(1, move_number)


def _normalise_deal_entry(entry: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    deal_id = str(entry.get("id", "")).strip()
    label = str(entry.get("label", "")).strip()
    resource = str(entry.get("resource", "")).strip()
    if not deal_id or not label or not resource:
        return None
    try:
        price_per_unit = int(entry.get("price_per_unit", 0))
    except (TypeError, ValueError):
        price_per_unit = 0
    try:
        max_per_move = int(entry.get("max_per_move", 0))
    except (TypeError, ValueError):
        max_per_move = 0
    return {
        "id": deal_id,
        "label": label,
        "resource": resource,
        "price_per_unit": price_per_unit,
        "max_per_move": max_per_move,
    }


def _deal_purchase_count(
    snapshot: Mapping[str, Any], country: str, deal_id: str, *, move: Optional[int] = None
) -> int:
    if move is None:
        move = _current_move_number(snapshot)
    data = snapshot.get("deal_purchases", {})
    if not isinstance(data, dict):
        return 0
    country_data = data.get(country, {})
    if not isinstance(country_data, dict):
        return 0
    move_data = country_data.get(str(move), {})
    if not isinstance(move_data, dict):
        return 0
    try:
        return int(move_data.get(deal_id, 0))
    except (TypeError, ValueError):
        return 0


def _parse_resource_changes(text: str) -> Optional[Dict[str, Dict[str, int]]]:
    tokens = [segment.strip() for segment in re.split(r"[,\n]+", text) if segment.strip()]
    if not tokens:
        return {"resources": {}, "globals": {}}
    changes: Dict[str, Dict[str, int]] = {"resources": {}, "globals": {}}
    global_prefix = re.compile(r"^global[\s.-]+(.+)$", re.IGNORECASE)
    for token in tokens:
        if ":" not in token:
            return None
        name_part, value_part = token.split(":", 1)
        name_raw = name_part.strip()
        scope = "resources"
        match = global_prefix.match(name_raw)
        if match:
            scope = "globals"
            name_raw = match.group(1)
        name_token = re.sub(r"[^a-z0-9_\s-]", "", name_raw.lower())
        name_token = name_token.replace("-", " ")
        name_token = re.sub(r"\s+", "_", name_token).strip("_")
        if not name_token:
            return None
        value_str = value_part.strip().replace(",", ".")
        try:
            value = int(float(value_str))
        except ValueError:
            return None
        changes[scope][name_token] = value
    return changes


def _parse_passive_effect_map(
    text: str,
    *,
    value_type: str = "int",
) -> Optional[Dict[str, float | int]]:
    stripped = text.strip()
    if not stripped:
        return {}
    if stripped.lower() in {"none", "clear", "empty"}:
        return {}
    tokens = [segment.strip() for segment in re.split(r"[,\n]+", stripped) if segment.strip()]
    if not tokens:
        return {}
    parsed: Dict[str, float | int] = {}
    for token in tokens:
        if ":" not in token:
            return None
        name_part, value_part = token.split(":", 1)
        name_token = _normalise_condition_key(name_part)
        if not name_token:
            return None
        value_str = value_part.strip().replace(",", ".")
        try:
            if value_type == "float":
                value = float(value_str)
            else:
                value = int(float(value_str))
        except ValueError:
            return None
        parsed[name_token] = value
    return parsed


def _parse_passive_effect_countries(value: Any) -> Optional[List[str]]:
    if value is None:
        return []
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            return []
        if stripped.lower() in {"all", "none", "clear", "empty"}:
            return []
        entries = [segment.strip() for segment in re.split(r"[,\n]+", stripped)]
    elif isinstance(value, (list, tuple, set)):
        entries = list(value)
    else:
        entries = [value]
    normalized: List[str] = []
    seen: set[str] = set()
    for entry in entries:
        if entry is None:
            continue
        name = str(entry).strip()
        if not name:
            continue
        key = name.casefold()
        if key in seen:
            continue
        seen.add(key)
        normalized.append(name)
    return normalized


def _passive_effect_countries_text(
    effect: Mapping[str, Any],
    translate: Translator,
) -> str:
    countries = _parse_passive_effect_countries(effect.get("countries")) or []
    if countries:
        return ", ".join(countries)
    return (
        translate(
            "admin_passive_effects",
            "countries_all",
            default="all",
        )
        or "all"
    )


def _passive_effect_countries_summary(
    effect: Mapping[str, Any],
    translate: Translator,
) -> str:
    countries_text = _passive_effect_countries_text(effect, translate)
    return (
        translate(
            "admin_passive_effects",
            "summary_countries",
            default="Countries: {countries}",
            countries=escape(countries_text),
        )
        or f"Countries: {escape(countries_text)}"
    )


def _normalise_country_resource_changes(raw: Any) -> Dict[str, Dict[str, int]]:
    country_changes: Dict[str, Dict[str, int]] = {}
    if isinstance(raw, list):
        entries = raw
    elif isinstance(raw, Mapping):
        entries = [
            {"country": country, "resources": resources}
            for country, resources in raw.items()
        ]
    else:
        return country_changes
    for entry in entries:
        if not isinstance(entry, Mapping):
            continue
        country = str(entry.get("country", "")).strip()
        if not country:
            continue
        resources = entry.get("resources")
        if isinstance(resources, Mapping):
            resource_items = resources.items()
        else:
            resource_items = [(entry.get("resource"), entry.get("delta"))]
        for resource, delta in resource_items:
            if resource is None:
                continue
            resource_name = str(resource).strip()
            if not resource_name:
                continue
            try:
                delta_value = int(delta)
            except (TypeError, ValueError):
                continue
            country_changes.setdefault(country, {})[resource_name] = delta_value
    return country_changes


def _format_decision_changes(
    resource_changes: Mapping[str, int],
    global_changes: Mapping[str, int],
    country_resource_changes: Optional[Mapping[str, Mapping[str, int]]],
    resource_emojis: Optional[Dict[str, str]],
    translator: Optional[Translator],
) -> str:
    has_country_changes = bool(country_resource_changes)
    if not resource_changes and not global_changes and not has_country_changes:
        return translator("general", "none", default="None") if translator else "None"
    parts: List[str] = []
    for resource, delta in resource_changes.items():
        label = format_resource_label(resource, resource_emojis, translator=translator)
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"{label}: {prefix}{int(delta)}")
    for name, delta in global_changes.items():
        label = f"🌐 {name}"
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"{label}: {prefix}{int(delta)}")
    if country_resource_changes:
        for country, changes in country_resource_changes.items():
            if not isinstance(changes, Mapping):
                continue
            for resource, delta in changes.items():
                label = format_resource_label(
                    resource, resource_emojis, translator=translator
                )
                prefix = "+" if int(delta) >= 0 else ""
                parts.append(f"{country}: {prefix}{int(delta)} {label}")
    return ", ".join(parts)


_CONTROL_DECISION_OPERATORS = {
    ">": operator.gt,
    ">=": operator.ge,
    "<": operator.lt,
    "<=": operator.le,
    "==": operator.eq,
    "!=": operator.ne,
}
_CONTROL_DECISION_EXPRESSION = re.compile(r"^(.+?)\s*(>=|<=|==|!=|>|<)\s*(.+)$")
_CONTROL_DECISION_WAR = re.compile(r"^at\s+war(?:\s+with\s+(.+))?$", re.IGNORECASE)


def _normalise_condition_entries(raw: Any) -> List[str]:
    if isinstance(raw, str):
        raw_entries = [raw]
    elif isinstance(raw, list):
        raw_entries = raw
    else:
        return []
    conditions: List[str] = []
    for entry in raw_entries:
        if entry is None:
            continue
        text = str(entry).strip()
        if text:
            conditions.append(text)
    return conditions


def _normalise_condition_key(token: str) -> str:
    cleaned = re.sub(r"[^a-z0-9_\s-]", "", token.lower())
    cleaned = cleaned.replace("-", " ")
    cleaned = re.sub(r"\s+", "_", cleaned).strip("_")
    return cleaned


def _localize_condition_resource_name(
    resource_name: str, translator: Optional[Translator]
) -> str:
    normalized = _normalise_condition_key(resource_name)
    label = None
    if translator:
        translated = translator("resources", normalized)
        if translated and translated != normalized:
            label = translated
    if not label:
        label = _humanize_resource_name(normalized)
    if not label:
        label = resource_name.strip()
    return label


def _format_condition_operand(token: str, translator: Optional[Translator]) -> str:
    raw = token.strip()
    if not raw:
        return raw
    try:
        float(raw)
    except ValueError:
        pass
    else:
        return raw
    if re.match(r"^global[\s.-]+", raw, re.IGNORECASE):
        return raw
    if "." in raw:
        country_part, resource_part = raw.split(".", 1)
        resource_label = _localize_condition_resource_name(resource_part, translator)
        return f"{country_part.strip()}.{resource_label}"
    return _localize_condition_resource_name(raw, translator)


def _format_control_decision_condition(
    condition: str, translator: Optional[Translator]
) -> str:
    stripped = condition.strip()
    if _CONTROL_DECISION_WAR.match(stripped):
        return condition
    expression = _CONTROL_DECISION_EXPRESSION.match(stripped)
    if not expression:
        return condition
    left_token, operator_token, right_token = expression.groups()
    left_text = _format_condition_operand(left_token, translator)
    right_text = _format_condition_operand(right_token, translator)
    return f"{left_text} {operator_token} {right_text}"


def _match_country_name(snapshot: Mapping[str, Any], name: str) -> Optional[str]:
    if not name:
        return None
    countries = snapshot.get("countries", {})
    if name in countries:
        return name
    lower_name = name.lower()
    for country in countries.keys():
        if str(country).lower() == lower_name:
            return country
    return None


def _country_at_war(
    snapshot: Mapping[str, Any], country: str, opponent: Optional[str] = None
) -> bool:
    if not country:
        return False
    country_match = _match_country_name(snapshot, country)
    if not country_match:
        return False
    opponent_match = _match_country_name(snapshot, opponent) if opponent else None
    for entry in snapshot.get("wars", {}).values():
        if entry.get("ended_at") is not None:
            continue
        countries = [str(name) for name in entry.get("countries", [])]
        if country_match not in countries:
            continue
        if opponent_match:
            if opponent_match in countries:
                return True
            continue
        return True
    return False


def _lookup_resource_value(
    country_data: Mapping[str, Any], resource_name: str
) -> Optional[float]:
    resources = country_data.get("resources", {})
    extra_resources = country_data.get("extra_resources", {})
    if resource_name in resources:
        return float(resources.get(resource_name, 0))
    if resource_name in extra_resources:
        return float(extra_resources.get(resource_name, 0))
    lowered = resource_name.lower()
    for key, value in resources.items():
        if str(key).lower() == lowered:
            return float(value)
    for key, value in extra_resources.items():
        if str(key).lower() == lowered:
            return float(value)
    normalized = _normalise_condition_key(resource_name)
    for key, value in resources.items():
        if _normalise_condition_key(str(key)) == normalized:
            return float(value)
    for key, value in extra_resources.items():
        if _normalise_condition_key(str(key)) == normalized:
            return float(value)
    return None


def _lookup_global_value(snapshot: Mapping[str, Any], name: str) -> Optional[float]:
    globals_map = snapshot.get("global_variables", {})
    if name in globals_map:
        return float(globals_map.get(name, 0))
    lowered = name.lower()
    for key, value in globals_map.items():
        if str(key).lower() == lowered:
            return float(value)
    normalized = _normalise_condition_key(name)
    for key, value in globals_map.items():
        if _normalise_condition_key(str(key)) == normalized:
            return float(value)
    return None


def _resolve_condition_operand(
    token: str, snapshot: Mapping[str, Any], country: str
) -> Optional[float]:
    raw = token.strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        pass
    global_match = re.match(r"^global[\s.-]+(.+)$", raw, re.IGNORECASE)
    if global_match:
        name = _normalise_condition_key(global_match.group(1))
        return _lookup_global_value(snapshot, name)
    if "." in raw:
        country_part, resource_part = raw.split(".", 1)
        target_country = _match_country_name(snapshot, country_part.strip())
        if not target_country:
            return None
        country_data = snapshot.get("countries", {}).get(target_country, {})
        resource_name = _normalise_condition_key(resource_part)
        return _lookup_resource_value(country_data, resource_name)
    country_data = snapshot.get("countries", {}).get(country, {})
    resource_name = _normalise_condition_key(raw)
    return _lookup_resource_value(country_data, resource_name)


def _evaluate_control_decision_condition(
    condition: str, snapshot: Mapping[str, Any], country: str
) -> bool:
    match = _CONTROL_DECISION_WAR.match(condition.strip())
    if match:
        opponent = match.group(1).strip() if match.group(1) else None
        return _country_at_war(snapshot, country, opponent=opponent)
    expression = _CONTROL_DECISION_EXPRESSION.match(condition.strip())
    if not expression:
        return False
    left_token, operator_token, right_token = expression.groups()
    left_value = _resolve_condition_operand(left_token, snapshot, country)
    right_value = _resolve_condition_operand(right_token, snapshot, country)
    if left_value is None or right_value is None:
        return False
    comparator = _CONTROL_DECISION_OPERATORS.get(operator_token)
    if comparator is None:
        return False
    return comparator(left_value, right_value)


def _control_decision_conditions_pass(
    decision: Mapping[str, Any], snapshot: Mapping[str, Any], country: str
) -> bool:
    conditions = _normalise_condition_entries(decision.get("conditions"))
    if not conditions:
        return True
    return all(
        _evaluate_control_decision_condition(condition, snapshot, country)
        for condition in conditions
    )


def _control_decision_condition_has_foreign_reference(
    condition: str, snapshot: Mapping[str, Any], country: str
) -> bool:
    if _CONTROL_DECISION_WAR.match(condition.strip()):
        return False
    expression = _CONTROL_DECISION_EXPRESSION.match(condition.strip())
    if not expression:
        return False
    left_token, _, right_token = expression.groups()
    for token in (left_token, right_token):
        if "." not in token:
            continue
        country_part = token.split(".", 1)[0].strip()
        if country_part.lower() == "global":
            continue
        target_country = _match_country_name(snapshot, country_part)
        if target_country and target_country != country:
            return True
    return False


def _control_decision_condition_failures(
    decision: Mapping[str, Any], snapshot: Mapping[str, Any], country: str
) -> Tuple[bool, bool]:
    conditions = _normalise_condition_entries(decision.get("conditions"))
    if not conditions:
        return False, False
    local_failed = False
    foreign_failed = False
    for condition in conditions:
        if _evaluate_control_decision_condition(condition, snapshot, country):
            continue
        if _control_decision_condition_has_foreign_reference(condition, snapshot, country):
            foreign_failed = True
        else:
            local_failed = True
    return local_failed, foreign_failed


def _control_decision_usage_counts(history_entry: Any) -> Dict[int, int]:
    counts: Dict[int, int] = {}
    if isinstance(history_entry, dict):
        for key, value in history_entry.items():
            try:
                number = int(key)
                count = int(value)
            except (TypeError, ValueError):
                continue
            if count <= 0:
                continue
            counts[number] = count
    elif isinstance(history_entry, list):
        for value in history_entry:
            try:
                number = int(value)
            except (TypeError, ValueError):
                continue
            counts[number] = counts.get(number, 0) + 1
    return counts


def _control_decision_max_uses(entry: Mapping[str, Any]) -> int:
    try:
        max_uses = int(entry.get("max_uses", 1))
    except (TypeError, ValueError):
        max_uses = 1
    if max_uses < 0:
        max_uses = 0
    return max_uses


def _control_decision_uses_remaining(
    entry: Mapping[str, Any], usage_counts: Dict[int, int]
) -> Optional[int]:
    max_uses = _control_decision_max_uses(entry)
    if max_uses == 0:
        return None
    number = entry.get("number")
    try:
        number_value = int(number)
    except (TypeError, ValueError):
        return 0
    used = usage_counts.get(number_value, 0)
    return max(max_uses - used, 0)


def _control_decision_is_available(
    entry: Mapping[str, Any], usage_counts: Dict[int, int]
) -> bool:
    if entry.get("enabled", True) is False:
        return False
    remaining = _control_decision_uses_remaining(entry, usage_counts)
    return remaining is None or remaining > 0


def _control_decision_player_status_icon(translate: Translator, status: str) -> str:
    defaults = {
        "available": "⚪️",
        "selected": "🟢",
        "unavailable": "🔴",
    }
    key = f"status_{status}"
    return translate("control_decisions", key, default=defaults.get(status, "⚪️"))


def _project_control_decision_resources(
    snapshot: Mapping[str, Any],
    country: str,
    decision: Mapping[str, Any],
) -> Dict[str, Dict[str, int]]:
    affected_countries = {country}
    country_resource_changes = _normalise_country_resource_changes(
        decision.get("country_resource_changes")
    )
    affected_countries.update(country_resource_changes.keys())
    projected: Dict[str, Dict[str, int]] = {}
    for target_country in affected_countries:
        country_info = snapshot.get("countries", {}).get(target_country)
        if not isinstance(country_info, Mapping):
            continue
        resources = dict(country_info.get("resources", {}) or {})
        extra_resources = dict(country_info.get("extra_resources", {}) or {})
        working_copy: Dict[str, Dict[str, int]] = {
            "resources": {key: int(value) for key, value in resources.items()},
            "extra_resources": {
                key: int(value) for key, value in extra_resources.items()
            },
        }
        if target_country == country:
            for resource, delta in decision.get("resource_changes", {}).items():
                try:
                    change = int(delta)
                except (TypeError, ValueError):
                    continue
                storage = resource_storage_for_country(working_copy, resource)
                storage[resource] = int(storage.get(resource, 0)) + change
        for resource, delta in country_resource_changes.get(target_country, {}).items():
            try:
                change = int(delta)
            except (TypeError, ValueError):
                continue
            storage = resource_storage_for_country(working_copy, resource)
            storage[resource] = int(storage.get(resource, 0)) + change
        totals: Dict[str, int] = {}
        totals.update({key: int(value) for key, value in working_copy["resources"].items()})
        totals.update(
            {key: int(value) for key, value in working_copy["extra_resources"].items()}
        )
        projected[target_country] = totals
    return projected


def _control_decision_projection_has_negative(
    snapshot: Mapping[str, Any],
    country: str,
    decision: Mapping[str, Any],
) -> bool:
    projected = _project_control_decision_resources(snapshot, country, decision)
    for resources in projected.values():
        if any(value < 0 for value in resources.values()):
            return True
    return False


def _runtime_resource_caps(
    context, config: BotConfig, db: Optional[Database] = None
) -> Dict[str, Dict[str, Any]]:
    if context and context.application:
        cached = context.application.bot_data.get("resource_caps")
        if isinstance(cached, dict):
            return cached
    if db is not None:
        caps = db.get_resource_caps()
        if caps:
            if context and context.application:
                context.application.bot_data["resource_caps"] = caps
            return caps
    if config.resource_caps:
        return resource_caps_to_dict(config.resource_caps)
    return {}


def _apply_caps_to_all_countries(db: Database, caps: Mapping[str, Any]) -> None:
    if not caps:
        return

    def mutator(data: Dict[str, Any]) -> None:
        for name, info in data.get("countries", {}).items():
            payload = dict(info)
            payload.setdefault("name", name)
            country = build_country(payload)
            enforce_caps(country, caps)
            info.setdefault("resources", {})
            info["resources"].update(country.resources)

    db.update(mutator)


def _format_ratio_value(value: Any) -> str:
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "?"
    formatted = f"{number:.3f}".rstrip("0").rstrip(".")
    return formatted or "0"


def _resource_cap_summary_line(
    resource: str,
    entry: Mapping[str, Any],
    emoji_map: Mapping[str, str],
    translate: Translator,
) -> str:
    label = format_resource_label(resource, emoji_map, translator=translate)
    parts: List[str] = []
    min_value = entry.get("min") if isinstance(entry, Mapping) else None
    max_value = entry.get("max") if isinstance(entry, Mapping) else None
    if isinstance(min_value, (int, float)):
        parts.append(
            translate(
                "admin_resource_caps",
                "summary_min",
                default="min <code>{value}</code>",
                value=escape(str(int(min_value))),
            )
        )
    if isinstance(max_value, (int, float)):
        parts.append(
            translate(
                "admin_resource_caps",
                "summary_max",
                default="max <code>{value}</code>",
                value=escape(str(int(max_value))),
            )
        )
    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    if isinstance(ratios, Mapping) and ratios:
        ratio_segments: List[str] = []
        for base, value in sorted(ratios.items()):
            base_label = format_resource_label(
                str(base), emoji_map, translator=translate
            )
            ratio_segments.append(
                translate(
                    "admin_resource_caps",
                    "summary_ratio_item",
                    default="{base} × <code>{value}</code>",
                    base=escape(base_label),
                    value=escape(_format_ratio_value(value)),
                )
            )
        parts.append(
            translate(
                "admin_resource_caps",
                "summary_ratios_prefix",
                default="ratios: ",
            )
            + ", ".join(ratio_segments)
        )
    detail = (
        ", ".join(parts)
        if parts
        else translate(
            "admin_resource_caps",
            "summary_no_limits",
            default="No limits configured",
        )
    )
    return translate(
        "admin_resource_caps",
        "summary_line",
        default="• <b>{label}</b>: {detail}",
        label=escape(label),
        detail=detail,
    )


def _resource_caps_overview(
    caps: Mapping[str, Any], emoji_map: Mapping[str, str], translate: Translator
) -> str:
    lines = [
        translate(
            "admin_resource_caps",
            "overview_heading",
            default="<b>Resource caps</b>",
        )
    ]
    if not caps:
        lines.append("")
        lines.append(
            translate(
                "admin_resource_caps",
                "overview_empty",
                default="No resource caps configured yet. Use the button below to add one.",
            )
        )
        return "\n".join(lines)
    lines.append("")
    lines.append(
        translate(
            "admin_resource_caps",
            "overview_current_heading",
            default="Current caps:",
        )
    )
    for resource in sorted(caps):
        entry = caps.get(resource)
        mapping = entry if isinstance(entry, Mapping) else {}
        lines.append(
            _resource_cap_summary_line(resource, mapping, emoji_map, translate)
        )
    return "\n".join(lines)


def _resource_cap_detail_text(
    resource: str,
    entry: Mapping[str, Any],
    emoji_map: Mapping[str, str],
    translate: Translator,
    *,
    highlight: Optional[str] = None,
) -> str:
    label = format_resource_label(resource, emoji_map, translator=translate)
    lines: List[str] = []
    if highlight:
        lines.append(highlight)
        lines.append("")
    lines.append(
        translate(
            "admin_resource_caps",
            "detail_heading",
            default="<b>{label}</b> cap configuration:",
            label=escape(label),
        )
    )
    min_value = entry.get("min") if isinstance(entry, Mapping) else None
    max_value = entry.get("max") if isinstance(entry, Mapping) else None
    if isinstance(min_value, (int, float)):
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_min_set",
                default="• Minimum: <code>{value}</code>",
                value=escape(str(int(min_value))),
            )
        )
    else:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_min_unset",
                default="• Minimum: <i>not set</i>",
            )
        )
    if isinstance(max_value, (int, float)):
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_max_set",
                default="• Maximum: <code>{value}</code>",
                value=escape(str(int(max_value))),
            )
        )
    else:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_max_unset",
                default="• Maximum: <i>not set</i>",
            )
        )
    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    if isinstance(ratios, Mapping) and ratios:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_ratios_heading",
                default="• Ratios:",
            )
        )
        for base, value in sorted(ratios.items()):
            base_label = format_resource_label(
                str(base), emoji_map, translator=translate
            )
            lines.append(
                translate(
                    "admin_resource_caps",
                    "detail_ratio_item",
                    default="&nbsp;&nbsp;• {base} × <code>{value}</code>",
                    base=escape(base_label),
                    value=escape(_format_ratio_value(value)),
                )
            )
    else:
        lines.append(
            translate(
                "admin_resource_caps",
                "detail_ratios_empty",
                default="• Ratios: <i>none</i>",
            )
        )
    return "\n".join(lines)


def _resource_caps_list_keyboard(
    context, caps: Mapping[str, Any], translate: Translator
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = "admin:resource_caps"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = _resource_emojis(context)
    if caps:
        for resource in sorted(caps):
            token = _register_keyboard_token(state, namespace, resource, prefix="c")
            label = format_resource_label(
                resource, emoji_map, translator=translate
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=label, callback_data=f"admin:resource_caps:select:{token}"
                    )
                ]
            )
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_resource_caps",
                        "list_empty",
                        default="No resource caps",
                    ),
                    callback_data="admin:noop",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "list_add_button",
                    default="➕ Add cap",
                ),
                callback_data="admin:resource_caps:add",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:panel:back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _resource_cap_detail_keyboard(
    context,
    resource: str,
    entry: Mapping[str, Any],
    translate: Translator,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    _reset_keyboard_tokens(state, "admin:resource_caps:localize")
    localize_token = _register_keyboard_token(
        state, "admin:resource_caps:localize", resource, prefix="l"
    )
    min_row = [
        InlineKeyboardButton(
            text=translate(
                "admin_resource_caps",
                "button_set_min",
                default="Set min",
            ),
            callback_data="admin:resource_caps:set_min",
        )
    ]
    if isinstance(entry.get("min"), (int, float)):
        min_row.append(
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "button_clear_min",
                    default="Clear min",
                ),
                callback_data="admin:resource_caps:clear_min",
            )
        )
    rows.append(min_row)
    max_row = [
        InlineKeyboardButton(
            text=translate(
                "admin_resource_caps",
                "button_set_max",
                default="Set max",
            ),
            callback_data="admin:resource_caps:set_max",
        )
    ]
    if isinstance(entry.get("max"), (int, float)):
        max_row.append(
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "button_clear_max",
                    default="Clear max",
                ),
                callback_data="admin:resource_caps:clear_max",
            )
        )
    rows.append(max_row)

    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    state = _admin_state(context)
    namespace = f"admin:resource_caps:ratio:{resource}"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = _resource_emojis(context)
    if isinstance(ratios, Mapping) and ratios:
        for base, value in sorted(ratios.items()):
            token = _register_keyboard_token(state, namespace, str(base), prefix="r")
            base_label = format_resource_label(str(base), emoji_map)
            ratio_display = _format_ratio_value(value)
            rows.append(
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_resource_caps",
                            "detail_ratio_button",
                            default="{base} × {value}",
                            base=base_label,
                            value=ratio_display,
                        ),
                        callback_data=f"admin:resource_caps:ratio:select:{token}",
                    )
                ]
            )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "detail_add_ratio_button",
                    default="➕ Add ratio",
                ),
                callback_data="admin:resource_caps:ratio:add",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "detail_remove_button",
                    default="🗑️ Remove cap",
                ),
                callback_data="admin:resource_caps:delete",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_resource_caps",
                    "button_set_localized",
                    default="🌐 Set localized name",
                ),
                callback_data=f"admin:extra_resources:localize:resource:select:{localize_token}",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:resource_caps:back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _resource_cap_ratio_text(
    resource: str,
    base_resource: str,
    entry: Mapping[str, Any],
    emoji_map: Mapping[str, str],
    translate: Translator,
    *,
    highlight: Optional[str] = None,
) -> str:
    label = format_resource_label(resource, emoji_map, translator=translate)
    base_label = format_resource_label(
        base_resource, emoji_map, translator=translate
    )
    ratios = entry.get("per_resource") if isinstance(entry, Mapping) else None
    value = None
    if isinstance(ratios, Mapping):
        value = ratios.get(base_resource)
    ratio_display = _format_ratio_value(value)
    lines: List[str] = []
    if highlight:
        lines.append(highlight)
        lines.append("")
    lines.append(
        translate(
            "admin_resource_caps",
            "ratio_heading",
            default=(
                "Adjust cap ratio for <b>{target}</b> based on <b>{base}</b>.\n"
                "Current value: <code>{value}</code>"
            ),
            target=escape(label),
            base=escape(base_label),
            value=escape(ratio_display),
        )
    )
    lines.append(
        translate(
            "admin_resource_caps",
            "ratio_help",
            default="Use the buttons below to update or remove this ratio.",
        )
    )
    return "\n".join(lines)


def _resource_cap_ratio_keyboard(translate: Translator) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_resource_caps",
                        "button_set_ratio",
                        default="Set ratio",
                    ),
                    callback_data="admin:resource_caps:ratio:edit",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_resource_caps",
                        "button_remove_ratio",
                        default="Remove ratio",
                    ),
                    callback_data="admin:resource_caps:ratio:remove",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="admin:resource_caps:ratio:back",
                )
            ],
        ]
    )


async def _render_resource_caps_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if not translate:
        user_id = getattr(getattr(query, "from_user", None), "id", None)
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    caps = db.get_resource_caps()
    emoji_map = _resource_emojis(context)
    text = _resource_caps_overview(caps, emoji_map, translate)
    if highlight:
        text = f"{highlight}\n\n{text}"
    keyboard = _resource_caps_list_keyboard(context, caps, translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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


def _coerce_passive_effect_int(effect: Mapping[str, Any], key: str, default: int) -> int:
    try:
        value = int(effect.get(key, default))
    except (TypeError, ValueError):
        return default
    return value


def _passive_effect_scope_label(scope: str, translate: Translator) -> str:
    scope_normalized = (scope or "").strip().lower()
    if scope_normalized == "global":
        return translate(
            "admin_passive_effects",
            "scope_global",
            default="Global",
        ) or "Global"
    return translate(
        "admin_passive_effects",
        "scope_country",
        default="Country",
    ) or "Country"


def _passive_effect_status_label(enabled: bool, translate: Translator) -> str:
    return (
        translate(
            "admin_passive_effects",
            "status_enabled" if enabled else "status_disabled",
            default="Enabled" if enabled else "Disabled",
        )
        or ("Enabled" if enabled else "Disabled")
    )


def _passive_effect_schedule_text(effect: Mapping[str, Any], translate: Translator) -> str:
    interval = max(1, _coerce_passive_effect_int(effect, "interval", 1))
    start_move = max(1, _coerce_passive_effect_int(effect, "start_move", 1))
    end_move_raw = effect.get("end_move")
    end_move: Optional[int]
    try:
        end_move = int(end_move_raw) if end_move_raw is not None else None
    except (TypeError, ValueError):
        end_move = None
    if end_move is not None and end_move < start_move:
        end_move = None
    if end_move is None:
        return (
            translate(
                "admin_passive_effects",
                "schedule_open",
                default="every {interval} move(s), from {start}",
                interval=interval,
                start=start_move,
            )
            or f"every {interval} move(s), from {start_move}"
        )
    return (
        translate(
            "admin_passive_effects",
            "schedule_range",
            default="every {interval} move(s), from {start} to {end}",
            interval=interval,
            start=start_move,
            end=end_move,
        )
        or f"every {interval} move(s), from {start_move} to {end_move}"
    )


def _passive_effect_changes_summary(
    effect: Mapping[str, Any],
    translate: Translator,
    resource_emojis: Optional[Dict[str, str]] = None,
) -> str:
    resource_changes = (
        effect.get("resource_changes") if isinstance(effect.get("resource_changes"), Mapping) else {}
    )
    global_changes = (
        effect.get("global_changes") if isinstance(effect.get("global_changes"), Mapping) else {}
    )
    per_resource = (
        effect.get("per_resource") if isinstance(effect.get("per_resource"), Mapping) else {}
    )
    per_building = (
        effect.get("per_building") if isinstance(effect.get("per_building"), Mapping) else {}
    )
    parts: List[str] = []
    for resource, delta in resource_changes.items():
        label = format_resource_label(resource, resource_emojis, translator=translate)
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"{label} {prefix}{int(delta)}")
    for name, delta in global_changes.items():
        prefix = "+" if int(delta) >= 0 else ""
        parts.append(f"🌐 {name} {prefix}{int(delta)}")
    if per_resource:
        for resource, ratio in per_resource.items():
            label = format_resource_label(resource, resource_emojis, translator=translate)
            parts.append(f"{label} ×{_format_ratio_value(ratio)}")
    if per_building:
        for resource, ratio in per_building.items():
            label = format_resource_label(resource, resource_emojis, translator=translate)
            parts.append(f"{label} ×{_format_ratio_value(ratio)}")
    if not parts:
        return translate(
            "admin_passive_effects",
            "summary_no_changes",
            default="no changes",
        ) or "no changes"
    return ", ".join(parts)


def _passive_effects_overview(
    translate: Translator,
    effects: List[Dict[str, Any]],
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    highlight: Optional[Tuple[str, str]] = None,
) -> str:
    title = translate(
        "admin_passive_effects",
        "overview_title",
        default="<b>Passive effects</b>",
    )
    lines = [title or "<b>Passive effects</b>"]
    if highlight is not None:
        effect_id, message = highlight
        lines.append(f"<i>{escape(effect_id)}</i> {escape(message)}.")
        lines.append("")
    if effects:
        for entry in sorted(effects, key=lambda item: str(item.get("id", ""))):
            effect_id = str(entry.get("id", "")).strip()
            if not effect_id:
                continue
            enabled = bool(entry.get("enabled", True))
            scope_label = _passive_effect_scope_label(str(entry.get("scope", "country")), translate)
            status_label = _passive_effect_status_label(enabled, translate).lower()
            schedule = _passive_effect_schedule_text(entry, translate)
            changes = _passive_effect_changes_summary(entry, translate, resource_emojis)
            summary_parts = [escape(changes)]
            if str(entry.get("scope", "country")).strip().lower() == "country":
                summary_parts.append(_passive_effect_countries_summary(entry, translate))
            summary = "; ".join(summary_parts)
            lines.append(
                (
                    f"• <b>{escape(effect_id)}</b>: {escape(status_label)}, "
                    f"{escape(scope_label.lower())}, {escape(schedule)} ({summary})"
                )
            )
    else:
        empty = translate(
            "admin_passive_effects",
            "no_effects",
            default="No passive effects configured.",
        )
        lines.append(empty or "No passive effects configured.")
    lines.append("")
    prompt = translate(
        "admin_passive_effects",
        "select_prompt",
        default="Select a passive effect to toggle or edit it.",
    )
    lines.append(prompt or "Select a passive effect to toggle or edit it.")
    return "\n".join(lines)


def _build_passive_effects_keyboard(
    context,
    effects: List[Dict[str, Any]],
    translate: Translator,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = "admin:passive_effects"
    _reset_keyboard_tokens(state, namespace)
    has_effects = False
    for entry in sorted(effects, key=lambda item: str(item.get("id", ""))):
        effect_id = str(entry.get("id", "")).strip()
        if not effect_id:
            continue
        has_effects = True
        enabled = bool(entry.get("enabled", True))
        prefix = "✅" if enabled else "❌"
        token = _register_keyboard_token(state, namespace, effect_id, prefix="p")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {effect_id}",
                    callback_data=f"admin:passive_effects:select:{token}",
                )
            ]
        )
    if not has_effects:
        empty_label = translate(
            "admin_passive_effects",
            "no_effects",
            default="No passive effects configured.",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=empty_label or "No passive effects configured.",
                    callback_data="admin:noop",
                )
            ]
        )
    back_label = translate("general", "back", default="⬅️ Back") or "⬅️ Back"
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


def _passive_effect_detail_text(
    effect: Mapping[str, Any],
    translate: Translator,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    highlight: Optional[str] = None,
) -> str:
    effect_id = str(effect.get("id", "")).strip()
    lines = [f"<b>{escape(effect_id)}</b>"]
    if highlight:
        lines.append(highlight)
        lines.append("")
    enabled = bool(effect.get("enabled", True))
    scope_label = _passive_effect_scope_label(str(effect.get("scope", "country")), translate)
    status_label = _passive_effect_status_label(enabled, translate)
    interval = max(1, _coerce_passive_effect_int(effect, "interval", 1))
    start_move = max(1, _coerce_passive_effect_int(effect, "start_move", 1))
    end_move_raw = effect.get("end_move")
    try:
        end_move = int(end_move_raw) if end_move_raw is not None else None
    except (TypeError, ValueError):
        end_move = None
    if end_move is not None and end_move < start_move:
        end_move = None
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_status",
            default="Status: <b>{status}</b>.",
            status=escape(status_label),
        )
    )
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_scope",
            default="Scope: <b>{scope}</b>.",
            scope=escape(scope_label),
        )
    )
    countries_text = _passive_effect_countries_text(effect, translate)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_countries",
            default="Countries: <b>{countries}</b>.",
            countries=escape(countries_text),
        )
    )
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_interval",
            default="Interval: every <b>{interval}</b> move(s).",
            interval=interval,
        )
    )
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_start",
            default="Starts at move <b>{start}</b>.",
            start=start_move,
        )
    )
    if end_move is None:
        lines.append(
            translate(
                "admin_passive_effects",
                "detail_end_open",
                default="Ends: <i>no end move</i>.",
            )
        )
    else:
        lines.append(
            translate(
                "admin_passive_effects",
                "detail_end",
                default="Ends at move <b>{end}</b>.",
                end=end_move,
            )
        )
    empty_label = translate(
        "admin_passive_effects",
        "detail_none",
        default="• <i>none</i>",
    ) or "• <i>none</i>"
    resource_changes = (
        effect.get("resource_changes") if isinstance(effect.get("resource_changes"), Mapping) else {}
    )
    global_changes = (
        effect.get("global_changes") if isinstance(effect.get("global_changes"), Mapping) else {}
    )
    per_resource = (
        effect.get("per_resource") if isinstance(effect.get("per_resource"), Mapping) else {}
    )
    per_building = (
        effect.get("per_building") if isinstance(effect.get("per_building"), Mapping) else {}
    )
    lines.append("")
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_resource_changes_heading",
            default="<b>Resource changes</b>:",
        )
    )
    if resource_changes:
        for resource, delta in sorted(resource_changes.items()):
            label = format_resource_label(resource, resource_emojis, translator=translate)
            prefix = "+" if int(delta) >= 0 else ""
            lines.append(
                f"• {escape(label)}: <code>{escape(f'{prefix}{int(delta)}')}</code>"
            )
    else:
        lines.append(empty_label)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_global_changes_heading",
            default="<b>Global changes</b>:",
        )
    )
    if global_changes:
        for variable, delta in sorted(global_changes.items()):
            prefix = "+" if int(delta) >= 0 else ""
            lines.append(
                f"• 🌐 {escape(str(variable))}: <code>{escape(f'{prefix}{int(delta)}')}</code>"
            )
    else:
        lines.append(empty_label)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_per_resource_heading",
            default="<b>Per resource ratios</b>:",
        )
    )
    if per_resource:
        for resource, ratio in sorted(per_resource.items()):
            label = format_resource_label(resource, resource_emojis, translator=translate)
            ratio_value = _format_ratio_value(ratio)
            lines.append(
                f"• {escape(label)} × <code>{escape(ratio_value)}</code>"
            )
    else:
        lines.append(empty_label)
    lines.append(
        translate(
            "admin_passive_effects",
            "detail_per_building_heading",
            default="<b>Per building ratios</b>:",
        )
    )
    if per_building:
        for resource, ratio in sorted(per_building.items()):
            label = format_resource_label(resource, resource_emojis, translator=translate)
            ratio_value = _format_ratio_value(ratio)
            lines.append(
                f"• {escape(label)} × <code>{escape(ratio_value)}</code>"
            )
    else:
        lines.append(empty_label)
    return "\n".join(lines)


def _build_passive_effect_detail_keyboard(
    translate: Translator,
    effect_id: str,
    effect: Mapping[str, Any],
) -> InlineKeyboardMarkup:
    enabled = bool(effect.get("enabled", True))
    toggle_label = translate(
        "admin_passive_effects",
        "toggle_disable" if enabled else "toggle_enable",
        default="❌ Disable effect" if enabled else "✅ Enable effect",
    )
    scope_label = translate(
        "admin_passive_effects",
        "edit_scope",
        default="🌐 Toggle scope",
    )
    countries_label = translate(
        "admin_passive_effects",
        "edit_countries",
        default="🌍 Edit countries",
    )
    interval_label = translate(
        "admin_passive_effects",
        "edit_interval",
        default="⏱️ Edit interval",
    )
    start_label = translate(
        "admin_passive_effects",
        "edit_start_move",
        default="🚩 Edit start move",
    )
    end_label = translate(
        "admin_passive_effects",
        "edit_end_move",
        default="🏁 Edit end move",
    )
    clear_end_label = translate(
        "admin_passive_effects",
        "clear_end_move",
        default="🧹 Clear end move",
    )
    resource_changes_label = translate(
        "admin_passive_effects",
        "edit_resource_changes",
        default="✏️ Edit resource changes",
    )
    global_changes_label = translate(
        "admin_passive_effects",
        "edit_global_changes",
        default="✏️ Edit global changes",
    )
    per_resource_label = translate(
        "admin_passive_effects",
        "edit_per_resource",
        default="✏️ Edit per-resource ratios",
    )
    per_building_label = translate(
        "admin_passive_effects",
        "edit_per_building",
        default="✏️ Edit per-building ratios",
    )
    back_label = translate(
        "admin_passive_effects",
        "back_to_list",
        default="⬅️ Effect list",
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=toggle_label or ("❌ Disable effect" if enabled else "✅ Enable effect"),
                    callback_data=f"admin:passive_effects:toggle:{effect_id}",
                )
            ],
            [
                InlineKeyboardButton(
                    text=scope_label or "🌐 Toggle scope",
                    callback_data="admin:passive_effects:edit:scope",
                )
            ],
            [
                InlineKeyboardButton(
                    text=countries_label or "🌍 Edit countries",
                    callback_data="admin:passive_effects:edit:countries",
                )
            ],
            [
                InlineKeyboardButton(
                    text=interval_label or "⏱️ Edit interval",
                    callback_data="admin:passive_effects:edit:interval",
                ),
                InlineKeyboardButton(
                    text=start_label or "🚩 Edit start move",
                    callback_data="admin:passive_effects:edit:start_move",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=end_label or "🏁 Edit end move",
                    callback_data="admin:passive_effects:edit:end_move",
                ),
                InlineKeyboardButton(
                    text=clear_end_label or "🧹 Clear end move",
                    callback_data="admin:passive_effects:clear:end_move",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=resource_changes_label or "✏️ Edit resource changes",
                    callback_data="admin:passive_effects:edit:resource_changes",
                )
            ],
            [
                InlineKeyboardButton(
                    text=global_changes_label or "✏️ Edit global changes",
                    callback_data="admin:passive_effects:edit:global_changes",
                )
            ],
            [
                InlineKeyboardButton(
                    text=per_resource_label or "✏️ Edit per-resource ratios",
                    callback_data="admin:passive_effects:edit:per_resource",
                )
            ],
            [
                InlineKeyboardButton(
                    text=per_building_label or "✏️ Edit per-building ratios",
                    callback_data="admin:passive_effects:edit:per_building",
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label or "⬅️ Effect list",
                    callback_data="admin:passive_effects:back",
                )
            ],
        ]
    )


def _resolve_passive_effects_snapshot(
    snapshot: Mapping[str, Any],
    config: BotConfig,
) -> List[Dict[str, Any]]:
    raw_effects = snapshot.get("passive_effects")
    if isinstance(raw_effects, list) and raw_effects:
        return list(raw_effects)
    if config.passive_effects:
        return passive_effects_to_dict(config.passive_effects)
    return []


async def _render_passive_effects_menu(
    context,
    state: Dict,
    config: BotConfig,
    db: Database,
    *,
    query=None,
    highlight: Optional[Tuple[str, str]] = None,
) -> None:
    snapshot = db.snapshot()
    effects = _resolve_passive_effects_snapshot(snapshot, config)
    translate = _admin_translator(context)
    resource_emojis = _resource_emojis(context)
    text = _passive_effects_overview(translate, effects, resource_emojis, highlight=highlight)
    keyboard = _build_passive_effects_keyboard(context, effects, translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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


async def _render_passive_effect_detail(
    context,
    state: Dict,
    config: BotConfig,
    db: Database,
    effect_id: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    snapshot = db.snapshot()
    effects = _resolve_passive_effects_snapshot(snapshot, config)
    effect_entry = next(
        (entry for entry in effects if str(entry.get("id", "")).strip() == effect_id),
        None,
    )
    translate = _admin_translator(context)
    if not isinstance(effect_entry, dict):
        message = translate(
            "admin_passive_effects",
            "effect_missing_highlight",
            default="is no longer available",
        )
        await _render_passive_effects_menu(
            context,
            state,
            config,
            db,
            query=query,
            highlight=(effect_id, message),
        )
        return
    resource_emojis = _resource_emojis(context)
    text = _passive_effect_detail_text(
        effect_entry,
        translate,
        resource_emojis,
        highlight=highlight,
    )
    keyboard = _build_passive_effect_detail_keyboard(translate, effect_id, effect_entry)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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



async def _render_resource_cap_detail(
    context,
    state: Dict,
    db: Database,
    resource: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if not translate:
        user_id = getattr(getattr(query, "from_user", None), "id", None)
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    caps = db.get_resource_caps()
    entry = caps.get(resource)
    mapping = entry if isinstance(entry, Mapping) else {}
    emoji_map = _resource_emojis(context)
    state["localize_back_callback"] = "admin:resource_caps:back"
    text = _resource_cap_detail_text(
        resource,
        mapping,
        emoji_map,
        translate,
        highlight=highlight,
    )
    keyboard = _resource_cap_detail_keyboard(context, resource, mapping, translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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


async def _render_resource_cap_ratio(
    context,
    state: Dict,
    db: Database,
    resource: str,
    base_resource: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if not translate:
        user_id = getattr(getattr(query, "from_user", None), "id", None)
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    caps = db.get_resource_caps()
    entry = caps.get(resource)
    mapping = entry if isinstance(entry, Mapping) else {}
    emoji_map = _resource_emojis(context)
    text = _resource_cap_ratio_text(
        resource,
        base_resource,
        mapping,
        emoji_map,
        translate,
        highlight=highlight,
    )
    keyboard = _resource_cap_ratio_keyboard(translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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


def _building_label_parts(
    resource: str,
    resource_emojis: Optional[Dict[str, str]] = None,
    *,
    translator: Optional[Translator] = None,
) -> Tuple[str, str]:
    meta = PURCHASABLE_BUILDINGS.get(resource, {})
    fallback = meta.get("fallback_label") if isinstance(meta, dict) else None
    if not fallback:
        fallback = resource.replace("_", " ").title()
    building_key = meta.get("label_key") if isinstance(meta, dict) else None
    translated = ""
    if translator and building_key:
        translated = translator("buildings", building_key)
        if translated == building_key:
            translated = ""
    name = translated or fallback
    formatted = format_resource_label(
        resource, resource_emojis, translator=translator
    )
    if not formatted:
        return "", name
    emoji = formatted.split(" ", 1)[0]
    return emoji, name


def _resource_emoji(
    resource: str, resource_emojis: Optional[Dict[str, str]] = None
) -> str:
    formatted = format_resource_label(resource, resource_emojis)
    if not formatted:
        return ""
    return formatted.split(" ", 1)[0]


def _tradable_resources(context) -> List[str]:
    if context.application:
        resources = context.application.bot_data.get("tradable_resources")
        if isinstance(resources, (list, tuple)):
            return list(resources)
    return list(DEFAULT_TRADABLE_RESOURCES)


def _format_global_variable_value(
    value: Any, translate: Optional[Translator] = None
) -> str:
    if translate is not None:
        if value is None:
            unset = translate("admin_globals", "unset", default="unset")
            return unset or "unset"
        if isinstance(value, bool):
            key = "boolean_true" if value else "boolean_false"
            default = "true" if value else "false"
            translated = translate("admin_globals", key, default=default)
            return translated or default
    if isinstance(value, float):
        return f"{value:g}"
    return str(value)


def _rule_metadata(rule_name: str) -> Dict[str, Any]:
    return RULE_DEFINITIONS.get(rule_name, {})


def _rule_label(rule_name: str) -> str:
    meta = _rule_metadata(rule_name)
    label = meta.get("label") if isinstance(meta, dict) else None
    if isinstance(label, str) and label:
        return label
    normalized = rule_name.replace("_", " ").strip()
    return normalized.title() if normalized else rule_name


def _rule_modifier_metadata(rule_name: str, modifier: str) -> Dict[str, Any]:
    meta = _rule_metadata(rule_name)
    modifiers = meta.get("modifiers") if isinstance(meta, dict) else None
    if isinstance(modifiers, dict):
        entry = modifiers.get(modifier)
        if isinstance(entry, dict):
            return entry
    return {}


def _rule_modifier_label(rule_name: str, modifier: str) -> str:
    meta = _rule_modifier_metadata(rule_name, modifier)
    label = meta.get("label") if isinstance(meta, dict) else None
    if isinstance(label, str) and label:
        return label
    normalized = modifier.replace("_", " ").strip()
    return normalized.title() if normalized else modifier


def _summarise_no_modifiers(text: str) -> str:
    summary = (text or "").strip()
    if not summary:
        return ADMIN_RULES_NO_MODIFIERS_SUMMARY
    summary = summary.rstrip(".!").strip()
    lower_summary = summary.lower()
    for suffix in (" configured",):
        if lower_summary.endswith(suffix):
            summary = summary[: -len(suffix)].strip()
            break
    if not summary:
        return ADMIN_RULES_NO_MODIFIERS_SUMMARY
    lowered = summary[:1].lower() + summary[1:]
    return lowered


def _rules_overview(
    translate: Translator,
    rules: Dict[str, Any],
    *,
    highlight: Optional[Tuple[str, str]] = None,
) -> str:
    title = translate("admin_rules", "overview_title", default=ADMIN_RULES_OVERVIEW_TITLE)
    lines = [title or ADMIN_RULES_OVERVIEW_TITLE]
    if highlight is not None:
        rule_name, message = highlight
        lines.append(
            f"<i>{escape(_rule_label(rule_name))}</i> {escape(message)}."
        )
        lines.append("")

    if rules:
        enabled_label = translate(
            "admin_rules", "status_enabled", default=ADMIN_RULES_STATUS_ENABLED
        )
        disabled_label = translate(
            "admin_rules", "status_disabled", default=ADMIN_RULES_STATUS_DISABLED
        )
        no_modifiers_label = translate(
            "admin_rules", "no_modifiers", default=ADMIN_RULES_NO_MODIFIERS
        )
        no_modifiers_summary = _summarise_no_modifiers(no_modifiers_label)
        for name in sorted(rules.keys()):
            info = rules.get(name)
            if not isinstance(info, dict):
                continue
            status = "enabled" if bool(info.get("enabled", False)) else "disabled"
            modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
            if modifiers:
                modifier_parts = []
                for key in sorted(modifiers.keys()):
                    value = modifiers[key]
                    modifier_parts.append(
                        f"{escape(key)}={escape(_format_global_variable_value(value))}"
                    )
                modifiers_text = ", ".join(modifier_parts)
            else:
                modifiers_text = no_modifiers_summary or ADMIN_RULES_NO_MODIFIERS_SUMMARY
            status_label = enabled_label if status == "enabled" else disabled_label
            if status_label:
                status_text = status_label.strip().lower()
            else:
                status_text = (
                    ADMIN_RULES_STATUS_ENABLED_SUMMARY
                    if status == "enabled"
                    else ADMIN_RULES_STATUS_DISABLED_SUMMARY
                )
            lines.append(
                f"• <b>{escape(_rule_label(name))}</b>: {status_text} ({modifiers_text})"
            )
    else:
        no_rules = translate("admin_rules", "no_rules", default=ADMIN_RULES_NO_RULES)
        lines.append(no_rules or ADMIN_RULES_NO_RULES)

    lines.append("")
    prompt = translate("admin_rules", "select_prompt", default=ADMIN_RULES_SELECT_PROMPT)
    lines.append(prompt or ADMIN_RULES_SELECT_PROMPT)
    return "\n".join(lines)


def _build_rules_keyboard(
    context, rules: Dict[str, Any], translate: Translator
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = "admin:rules"
    _reset_keyboard_tokens(state, namespace)
    has_rules = False
    for name in sorted(rules.keys()):
        info = rules.get(name)
        if not isinstance(info, dict):
            continue
        has_rules = True
        enabled = bool(info.get("enabled", False))
        prefix = "✅" if enabled else "❌"
        token = _register_keyboard_token(state, namespace, name, prefix="r")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {_rule_label(name)}",
                    callback_data=f"admin:rules:select:{token}",
                )
            ]
        )
    if not has_rules:
        no_rules = translate("admin_rules", "no_rules", default=ADMIN_RULES_NO_RULES)
        rows.append(
            [
                InlineKeyboardButton(
                    text=no_rules or ADMIN_RULES_NO_RULES,
                    callback_data="admin:noop",
                )
            ]
        )
    back_label = translate("general", "back", default="⬅️ Back") or "⬅️ Back"
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


def _rule_detail_text(
    translate: Translator,
    rule_name: str,
    info: Dict[str, Any],
    *,
    highlight: Optional[str] = None,
) -> str:
    lines = [f"<b>{escape(_rule_label(rule_name))}</b>"]
    if highlight:
        lines.append(highlight)
        lines.append("")
    enabled = bool(info.get("enabled", False))
    status_label = translate(
        "admin_rules",
        "status_enabled" if enabled else "status_disabled",
        default=ADMIN_RULES_STATUS_ENABLED if enabled else ADMIN_RULES_STATUS_DISABLED,
    )
    default_status = ADMIN_RULES_STATUS_ENABLED if enabled else ADMIN_RULES_STATUS_DISABLED
    lines.append(f"Status: <b>{escape(status_label or default_status)}</b>.")
    modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
    if modifiers:
        lines.append("")
        lines.append("<b>Modifiers</b>:")
        for key in sorted(modifiers.keys()):
            value = modifiers[key]
            label = _rule_modifier_label(rule_name, key)
            lines.append(
                f"• <code>{escape(label)}</code>: <code>{escape(_format_global_variable_value(value))}</code>"
            )
    else:
        lines.append("")
        no_modifiers = translate(
            "admin_rules", "no_modifiers", default=ADMIN_RULES_NO_MODIFIERS
        )
        lines.append(no_modifiers or ADMIN_RULES_NO_MODIFIERS)
    lines.append("")
    lines.append("Use the buttons below to toggle the rule or edit its modifiers.")
    return "\n".join(lines)


def _build_rule_detail_keyboard(
    context,
    translate: Translator,
    rule_name: str,
    info: Dict[str, Any],
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    enabled = bool(info.get("enabled", False))
    toggle_label = translate(
        "admin_rules",
        "toggle_disable" if enabled else "toggle_enable",
        default=ADMIN_RULES_TOGGLE_DISABLE if enabled else ADMIN_RULES_TOGGLE_ENABLE,
    )
    default_toggle = ADMIN_RULES_TOGGLE_DISABLE if enabled else ADMIN_RULES_TOGGLE_ENABLE
    rows.append(
        [
            InlineKeyboardButton(
                text=toggle_label or default_toggle,
                callback_data=f"admin:rules:toggle:{rule_name}",
            )
        ]
    )
    modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
    namespace = f"admin:rules:modifier:{rule_name}"
    state = _admin_state(context)
    _reset_keyboard_tokens(state, namespace)
    if modifiers:
        for key in sorted(modifiers.keys()):
            token = _register_keyboard_token(state, namespace, key, prefix="m")
            label = _rule_modifier_label(rule_name, key)
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"✏️ {label}",
                        callback_data=f"admin:rules:modifier:{rule_name}:{token}",
                    )
                ]
            )
    else:
        empty_label = translate(
            "admin_rules", "no_modifiers_available", default=ADMIN_RULES_NO_MODIFIERS_AVAILABLE
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=empty_label or ADMIN_RULES_NO_MODIFIERS_AVAILABLE,
                    callback_data="admin:noop",
                )
            ]
        )
    back_label = translate(
        "admin_rules", "back_to_list", default=ADMIN_RULES_BACK_TO_LIST
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=back_label or ADMIN_RULES_BACK_TO_LIST,
                callback_data="admin:rules:back",
            )
        ]
    )
    return InlineKeyboardMarkup(rows)


def _refresh_rules_cache(context, db: Database) -> None:
    if context.application:
        snapshot = db.snapshot()
        context.application.bot_data["rules"] = dict(snapshot.get("rules", {}))


async def _render_rules_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[Tuple[str, str]] = None,
) -> None:
    snapshot = db.snapshot()
    rules = snapshot.get("rules", {}) if isinstance(snapshot.get("rules"), dict) else {}
    translate = _admin_translator(context)
    text = _rules_overview(translate, rules, highlight=highlight)
    keyboard = _build_rules_keyboard(context, rules, translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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


async def _render_rule_detail(
    context,
    state: Dict,
    db: Database,
    rule_name: str,
    *,
    query=None,
    highlight: Optional[str] = None,
) -> None:
    snapshot = db.snapshot()
    info = snapshot.get("rules", {}).get(rule_name)
    translate = _admin_translator(context)
    if not isinstance(info, dict):
        message = translate(
            "admin_rules",
            "rule_missing_highlight",
            default="is no longer available",
        )
        await _render_rules_menu(
            context,
            state,
            db,
            query=query,
            highlight=(rule_name, message),
        )
        return
    text = _rule_detail_text(translate, rule_name, info, highlight=highlight)
    keyboard = _build_rule_detail_keyboard(context, translate, rule_name, info)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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
def _build_global_variable_keyboard(
    context, values: Dict[str, Any], translate: Optional[Translator] = None
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    if translate is None:
        translate = state.get("translator")
        if translate is None:
            translate = _admin_translator(context)
            state["translator"] = translate
    namespace = "admin:globals:select"
    _reset_keyboard_tokens(state, namespace)
    if values:
        for name in sorted(values.keys()):
            value = values[name]
            display = _format_global_variable_value(value, translate)
            token = _register_keyboard_token(state, namespace, name, prefix="g")
            button_label = (
                translate(
                    "admin_globals",
                    "variable_button",
                    default=f"{name} ({display})",
                    name=name,
                    value=display,
                )
                if translate
                else f"{name} ({display})"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=button_label,
                        callback_data=f"admin:globals:select:{token}",
                    )
                ]
            )
    else:
        empty_label = (
            translate(
                "admin_globals",
                "empty_keyboard",
                default="No variables yet",
            )
            if translate
            else "No variables yet"
        )
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])
    add_label = (
        translate("admin_globals", "add_button", default="➕ Add variable")
        if translate
        else "➕ Add variable"
    )
    rows.append([InlineKeyboardButton(text=add_label, callback_data="admin:globals:add")])
    back_label = (
        translate("admin_globals", "back_button", default="⬅️ Back")
        if translate
        else "⬅️ Back"
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


def _global_variable_overview(
    values: Dict[str, Any],
    translate: Optional[Translator] = None,
    *,
    highlight: Optional[Tuple[str, Any]] = None,
) -> str:
    title = (
        translate("admin_globals", "overview_title", default="<b>Global variables</b>")
        if translate
        else "<b>Global variables</b>"
    )
    lines = [title]
    if highlight is not None:
        name, value = highlight
        display_value = _format_global_variable_value(value, translate)
        value_html = f"<code>{escape(display_value)}</code>"
        highlight_line = (
            translate(
                "admin_globals",
                "highlight",
                default=f"<i>{escape(name)}</i> set to {value_html}.",
                name=escape(name),
                value=value_html,
            )
            if translate
            else f"<i>{escape(name)}</i> set to {value_html}."
        )
        lines.append(highlight_line)
        lines.append("")
    if values:
        for name in sorted(values.keys()):
            value = values[name]
            display_value = _format_global_variable_value(value, translate)
            value_html = f"<code>{escape(display_value)}</code>"
            entry = (
                translate(
                    "admin_globals",
                    "variable_entry",
                    default=f"• <code>{escape(name)}</code>: {value_html}",
                    name=escape(name),
                    value=value_html,
                )
                if translate
                else f"• <code>{escape(name)}</code>: {value_html}"
            )
            lines.append(entry)
    else:
        empty = (
            translate("admin_globals", "empty_state", default="No global variables defined.")
            if translate
            else "No global variables defined."
        )
        lines.append(empty)
    lines.append("")
    prompt = (
        translate(
            "admin_globals",
            "select_prompt",
            default="Select a variable to update or add a new entry.",
        )
        if translate
        else "Select a variable to update or add a new entry."
    )
    lines.append(prompt)
    return "\n".join(lines)


def _collect_tradable_resource_candidates(
    config: BotConfig, snapshot: Dict[str, Any]
) -> List[str]:
    candidates: List[str] = []

    def add_items(items: Iterable[str]) -> None:
        for item in items:
            if not item:
                continue
            if item not in candidates:
                candidates.append(item)

    add_items(DEFAULT_TRADABLE_RESOURCES)
    add_items(config.tradable_resources)
    add_items(config.default_country.keys())
    add_items(config.resource_emojis.keys())
    for template in config.countries:
        add_items(template.resources.keys())
        add_items(template.extra_resources.keys())

    current = snapshot.get("tradable_resources", [])
    if isinstance(current, list):
        add_items(current)

    for country in snapshot.get("countries", {}).values():
        add_items(country.get("resources", {}).keys())
        add_items(country.get("extra_resources", {}).keys())

    return candidates


def _tradable_resources_overview(
    enabled: List[str],
    *,
    highlight: Optional[Tuple[str, bool]] = None,
    resource_emojis: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    heading = (
        translate("admin_tradable_resources", "heading", default="<b>Tradable resources</b>")
        if translate
        else "<b>Tradable resources</b>"
    )
    lines = [heading]
    if highlight is not None:
        name, enabled_state = highlight
        label = format_resource_label(name, resource_emojis)
        key = "highlight_enabled" if enabled_state else "highlight_disabled"
        lines.append(
            translate(
                "admin_tradable_resources",
                key,
                default=(
                    f"<i>{escape(label)}</i> {'enabled' if enabled_state else 'disabled'} for trading."
                ),
                label=escape(label),
            )
            if translate
            else f"<i>{escape(label)}</i> {'enabled' if enabled_state else 'disabled'} for trading."
        )
        lines.append("")

    if enabled:
        lines.append(
            translate(
                "admin_tradable_resources",
                "currently_enabled",
                default="Currently enabled:",
            )
            if translate
            else "Currently enabled:"
        )
        for resource in enabled:
            lines.append(f"• {escape(format_resource_label(resource, resource_emojis))}")
    else:
        lines.append(
            translate(
                "admin_tradable_resources",
                "empty_state",
                default="No tradable resources are currently enabled.",
            )
            if translate
            else "No tradable resources are currently enabled."
        )

    lines.append("")
    lines.append(
        translate(
            "admin_tradable_resources",
            "instruction",
            default="Select a resource below to toggle its tradable status.",
        )
        if translate
        else "Select a resource below to toggle its tradable status."
    )
    return "\n".join(lines)


def _build_tradable_resource_keyboard(
    context,
    resources: Iterable[str],
    enabled: Iterable[str],
    *,
    resource_emojis: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    enabled_set = set(enabled)
    state = _admin_state(context)
    namespace = "admin:tradable_resources"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = resource_emojis or _resource_emojis(context)

    has_resources = False
    for resource in resources:
        has_resources = True
        label = format_resource_label(resource, emoji_map, translator=translate)
        prefix = "✅" if resource in enabled_set else "❌"
        token = _register_keyboard_token(state, namespace, resource, prefix="r")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {label}",
                    callback_data=f"admin:tradable_resources:toggle:{token}",
                )
            ]
        )

    if not has_resources:
        empty_label = (
            translate(
                "admin_tradable_resources",
                "no_resources",
                default="No resources available",
            )
            if translate
            else "No resources available"
        )
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])

    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")])
    return InlineKeyboardMarkup(rows)


async def _render_global_variable_menu(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    highlight: Optional[Tuple[str, Any]] = None,
) -> None:
    snapshot = db.snapshot()
    values = snapshot.get("global_variables", {})
    translate = state.get("translator")
    if translate is None:
        user_id = state.get("user_id")
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
        if user_id is None and query is not None and getattr(query, "from_user", None):
            state["user_id"] = query.from_user.id
    text = _global_variable_overview(values, translate, highlight=highlight)
    keyboard = _build_global_variable_keyboard(context, values, translate)
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(text, parse_mode=ParseMode.HTML, reply_markup=keyboard)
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


def _parse_global_value(text: str) -> Any:
    normalized = text.strip()
    lowered = normalized.lower()
    if lowered == "true":
        return True
    if lowered == "false":
        return False
    if lowered in {"none", "null"}:
        return None
    try:
        return int(normalized)
    except ValueError:
        pass
    try:
        return float(normalized.replace(",", "."))
    except ValueError:
        return normalized


def _build_text_input_markup(
    back_callback: Optional[str],
    cancel_callback: Optional[str],
    translate: Optional[Translator] = None,
) -> Optional[InlineKeyboardMarkup]:
    rows: List[List[InlineKeyboardButton]] = []
    row: List[InlineKeyboardButton] = []
    if back_callback:
        back_label = (
            translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
        )
        row.append(InlineKeyboardButton(text=back_label, callback_data=back_callback))
    if cancel_callback and cancel_callback != back_callback:
        cancel_label = (
            translate("general", "cancel", default="🚫 Cancel")
            if translate
            else "🚫 Cancel"
        )
        row.append(InlineKeyboardButton(text=cancel_label, callback_data=cancel_callback))
    if row:
        rows.append(row)
    return InlineKeyboardMarkup(rows) if rows else None


async def _display_input_prompt(
    context,
    state: Dict,
    header: str,
    *,
    query=None,
) -> None:
    back_callback = state.get("input_back_callback")
    cancel_callback = state.get("input_cancel_callback", "admin:panel:back")
    translate: Optional[Translator] = state.get("translator")
    if translate is None:
        user_id = None
        if query is not None and getattr(query, "from_user", None):
            user_id = query.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    instructions = translate(
        "admin_flow",
        "input_instructions",
        default=f"{header}\n\nSend the value as a message.",
        header=header,
    )
    markup = _build_text_input_markup(back_callback, cancel_callback, translate)
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            instructions,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=instructions,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


def _clear_custom_country_state(state: Dict) -> None:
    state.pop("custom_stage", None)
    state.pop("custom_data", None)
    state.pop("custom_message", None)


def _custom_country_creation_keyboard(translate: Translator) -> InlineKeyboardMarkup:
    back_to_templates = translate(
        "admin_create_country",
        "keyboard_back_to_templates",
        default="⬅️ Back to templates",
    )
    admin_button = translate(
        "admin_create_country",
        "keyboard_admin_panel",
        default="🏠 Admin",
    )
    return InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=back_to_templates, callback_data="admin:create_country:cancel"
                )
            ],
            [InlineKeyboardButton(text=admin_button, callback_data="admin:panel:back")],
        ]
    )


async def _update_custom_country_message(context, state: Dict, text: str, reply_markup=None) -> None:
    message_info = state.get("custom_message")
    if not message_info:
        return
    try:
        await context.bot.edit_message_text(
            chat_id=message_info["chat_id"],
            message_id=message_info["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=reply_markup,
        )
    except Exception as exc:  # pragma: no cover - network errors shouldn't break flow
        logger.warning("Failed to update custom country prompt: %s", exc)


async def _handle_custom_country_input(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    state: Dict,
    translate: Translator,
    config: BotConfig,
    db: Database,
) -> None:
    message = update.message
    if not message:
        return
    if message.text is None:
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_non_text",
                default="Please send text input for this step.",
            )
        )
        return

    text = _message_text_with_entities(message).strip()
    if not text:
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_empty_input",
                default="Input cannot be empty. Please try again.",
            )
        )
        return

    stage = state.get("custom_stage")
    if stage == "name":
        snapshot = db.snapshot()
        if text in snapshot.get("countries", {}):
            await message.reply_text(
                translate(
                    "admin_create_country",
                    "message_name_exists",
                    default="A country with that name already exists. Please choose another name.",
                )
            )
            return

        state.setdefault("custom_data", {})["name"] = text
        state["custom_stage"] = "flag"
        prompt = translate(
            "admin_create_country",
            "prompt_flag",
            default=(
                "✏️ <b>Custom country creation</b>\n\n"
                "Name: <b>{name}</b>\n"
                "Send the flag emoji or text for this country."
            ),
            name=escape(text),
        )
        await _update_custom_country_message(
            context,
            state,
            prompt,
            reply_markup=_custom_country_creation_keyboard(translate),
        )
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_name_set",
                default=(
                    "Name set to <b>{name}</b>. Now send the flag emoji or text."
                ),
                name=escape(text),
            ),
            parse_mode=ParseMode.HTML,
        )
        return

    if stage == "flag":
        name = state.get("custom_data", {}).get("name")
        if not name:
            state["custom_stage"] = "name"
            state["custom_data"] = {}
            prompt = translate(
                "admin_create_country",
                "prompt_name",
                default=(
                    "✏️ <b>Custom country creation</b>\n\n"
                    "Send the name for the new country as a text message."
                ),
            )
            await _update_custom_country_message(
                context,
                state,
                prompt,
                reply_markup=_custom_country_creation_keyboard(translate),
            )
            await message.reply_text(
                translate(
                    "admin_create_country",
                    "message_name_missing",
                    default="Country name missing. Please provide the name first.",
                )
            )
            return

        flag_value = text
        snapshot = db.snapshot()
        if name in snapshot.get("countries", {}):
            state["custom_stage"] = "name"
            state["custom_data"] = {}
            prompt = translate(
                "admin_create_country",
                "prompt_name_in_use",
                default=(
                    "✏️ <b>Custom country creation</b>\n\n"
                    "The chosen name is already in use. Send a new name for the country."
                ),
            )
            await _update_custom_country_message(
                context,
                state,
                prompt,
                reply_markup=_custom_country_creation_keyboard(translate),
            )
            await message.reply_text(
                translate(
                    "admin_create_country",
                    "message_name_in_use",
                    default=(
                        "A country with that name already exists. Please provide a different name."
                    ),
                )
            )
            return

        country_data = {
            "name": name,
            "flag": flag_value,
            "resources": dict(config.default_country),
            "description": "",
            "extra_resources": {},
            "disabled_resources": [],
            "modifiers": config.default_modifiers.dict(),
            "national_goal": "",
            "players": [],
        }
        actor = actor_from_user(getattr(message, "from_user", None), role="admin")
        timestamp = time.time()
        db.create_country(name, country_data)
        log_game_event(
            "admin_country_create",
            actor=actor,
            target_country=name,
            resources_before={},
            resources_after=country_data.get("resources", {}),
            metadata={
                "mode": "custom",
                "flag": flag_value,
                "handler": "_admin_create_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        summary = translate(
            "admin_create_country",
            "summary_created",
            default=(
                "✅ <b>Country created</b>\n\n"
                "Name: <b>{name}</b>\n"
                "Flag: {flag}"
            ),
            name=escape(name),
            flag=escape(flag_value),
        )
        await _update_custom_country_message(
            context,
            state,
            summary,
            reply_markup=admin_panel_keyboard(
                _admin_translator(
                    context,
                    update.effective_user.id if update and update.effective_user else None,
                )
            ),
        )
        await message.reply_text(
            translate(
                "admin_create_country",
                "message_country_created",
                default=(
                    "Country <b>{name}</b> ({flag}) created with default resources and modifiers."
                ),
                name=escape(name),
                flag=escape(flag_value),
            ),
            parse_mode=ParseMode.HTML,
        )
        _clear_admin_state(context)
        return

    await message.reply_text(
        translate(
            "admin_create_country",
            "message_unexpected_step",
            default="Unexpected step. Please use the admin menu to start again.",
        )
    )
    _clear_custom_country_state(state)

def _sorted_countries(snapshot: Dict[str, Dict]) -> List[Dict]:
    return sorted(snapshot.get("countries", {}).values(), key=lambda item: item.get("name", ""))


def _collect_country_flags(snapshot: Dict) -> Dict[str, str]:
    return {
        name: info.get("flag", "🏳️")
        for name, info in snapshot.get("countries", {}).items()
    }


def _collect_player_names(snapshot: Dict) -> Dict[int, str]:
    players_lookup: Dict[int, str] = {}
    for pid, info in snapshot.get("players", {}).items():
        pid_int = int(pid)
        players_lookup[pid_int] = info.get("name") or info.get("username") or pid
    return players_lookup


def _country_label_builder(info: Dict) -> Tuple[str, str]:
    name = info.get("name", "Unnamed")
    flag = info.get("flag", "🏳️")
    return f"{flag} {name}", name


async def _show_country_list(
    query,
    context,
    db: Database,
    page: int,
    prefix: str,
    back_callback: str,
    prompt: str,
    *,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
    empty_label: Optional[str] = None,
    countries_override: Optional[List[Dict[str, Any]]] = None,
) -> None:
    snapshot = db.snapshot()
    countries = list(countries_override) if countries_override is not None else _sorted_countries(snapshot)
    translator = _resolve_admin_translator(context, translate)
    if translator is None and query is not None:
        user = getattr(query, "from_user", None)
        user_id = getattr(user, "id", None)
        if user_id is not None:
            translator = _admin_translator(context, user_id)
    if translator is not None:
        back_label = back_label or translator("general", "back", default="⬅️ Back")
        empty_label = empty_label or translator(
            "admin_country_list",
            "empty",
            default="No countries available",
        )
    if empty_label is None:
        empty_label = "No countries available"
    keyboard = _build_list_keyboard(
        context,
        countries,
        page,
        prefix=prefix,
        back_callback=back_callback,
        label_builder=_country_label_builder,
        empty_label=empty_label,
        token_prefix="c",
        back_label=back_label,
        translate=translator,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)


def _sorted_players(snapshot: Dict[str, Dict]) -> List[Dict]:
    players = list(snapshot.get("players", {}).values())
    return sorted(players, key=lambda info: info.get("name") or str(info.get("user_id", "")))


def _build_player_keyboard(
    players: List[Dict],
    page: int,
    prefix: str,
    back_callback: str,
    include_manual: bool,
    *,
    highlight_ids: Optional[Iterable[int]] = None,
    manual_label: Optional[str] = None,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(players, page)
    highlight_set = set(int(pid) for pid in highlight_ids or [])
    if translate is not None:
        no_players_label = translate(
            "admin_players",
            "empty_list",
            default="No known players",
        )
    else:
        no_players_label = "No known players"
    if visible:
        for info in visible:
            user_id = info.get("user_id") or int(info.get("id", 0))
            name = info.get("name") or str(user_id)
            country = info.get("country")
            suffix = f" – {country}" if country else ""
            prefix_symbol = "🛡️ " if int(user_id) in highlight_set else ""
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{prefix_symbol}{name}{suffix}",
                        callback_data=f"{prefix}:select:{int(user_id)}",
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix, current_page, total_pages, translate=translate
                )
            )
    else:
        rows.append(
            [InlineKeyboardButton(text=no_players_label, callback_data="admin:noop")]
        )
    if translate is not None and manual_label is None and include_manual:
        manual_label = translate(
            "admin_players",
            "manual_entry_button",
            default="✍️ Enter ID",
        )
    if include_manual:
        rows.append(
            [
                InlineKeyboardButton(
                    text=manual_label or "✍️ Enter ID",
                    callback_data=f"{prefix}:manual",
                )
            ]
        )
    if translate is not None and back_label is None:
        back_label = translate("general", "back", default="⬅️ Back")
    rows.append(
        [
            InlineKeyboardButton(
                text=back_label or "⬅️ Back", callback_data=back_callback
            )
        ]
    )
    return InlineKeyboardMarkup(rows)
def _build_resource_keyboard(
    context,
    resources: List[str],
    prefix: str,
    back_callback: str,
    page: int = 0,
    *,
    namespace: Optional[str] = None,
    translate: Optional[Translator] = None,
    back_label: Optional[str] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    token_namespace = namespace or prefix
    _reset_keyboard_tokens(state, token_namespace)
    emoji_map = _resource_emojis(context)
    if translate is not None:
        none_fallback = translate("general", "none", default="No resources")
        no_resources_label = translate(
            "admin_resource_adjust",
            "no_resources",
            default=none_fallback or "No resources",
        )
    else:
        no_resources_label = "No resources"
    if resources:
        visible, total_pages, current_page = _paginate(resources, page)
        for resource in visible:
            token = _register_keyboard_token(
                state, token_namespace, resource, prefix="r"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=format_resource_label(
                            resource,
                            emoji_map,
                            translator=translate,
                        ),
                        callback_data=f"{prefix}:select:{token}"
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix,
                    current_page,
                    total_pages,
                    translate=translate,
                )
            )
    else:
        rows.append(
            [InlineKeyboardButton(text=no_resources_label, callback_data="admin:noop")]
        )
    if translate is not None and back_label is None:
        back_label = translate("general", "back", default="⬅️ Back")
    rows.append([
        InlineKeyboardButton(text=back_label or "⬅️ Back", callback_data=back_callback)
    ])
    return InlineKeyboardMarkup(rows)


async def _show_resource_list(
    query,
    context,
    resources: List[str],
    prefix: str,
    back_callback: str,
    prompt: str,
    page: int,
    *,
    translate: Optional[Translator] = None,
    back_label: Optional[str] = None,
) -> None:
    keyboard = _build_resource_keyboard(
        context,
        resources,
        prefix=prefix,
        back_callback=back_callback,
        page=page,
        translate=translate,
        back_label=back_label,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)


def _format_resource_names(
    names: Iterable[str],
    emoji_map: Optional[Dict[str, str]] = None,
    *,
    translate: Optional[Translator] = None,
) -> str:
    values = [
        f"{escape(format_resource_label(name, emoji_map, translator=translate))} (<code>{escape(name)}</code>)"
        for name in sorted(set(names))
    ]
    if values:
        return ", ".join(values)
    if translate is not None:
        fallback = translate("general", "none", default="None")
        if fallback:
            return escape(fallback)
    return "None"


def _format_extra_mapping(
    values: Dict[str, int],
    emoji_map: Optional[Dict[str, str]] = None,
    *,
    translate: Optional[Translator] = None,
) -> str:
    entries = [
        f"{escape(format_resource_label(name, emoji_map, translator=translate))}: {amount}"
        for name, amount in sorted(values.items())
    ]
    if entries:
        return ", ".join(entries)
    if translate is not None:
        fallback = translate("general", "none", default="None")
        if fallback:
            return escape(fallback)
    return "None"


def _extra_resource_prompt(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    info = snapshot.get("countries", {}).get(country, {})
    extras = info.get("extra_resources", {})
    disabled = info.get("disabled_resources", [])
    active = resource_list_for_country(snapshot, country)
    extras_text = _format_extra_mapping(extras, emoji_map, translate=translate)
    disabled_text = _format_resource_names(disabled, emoji_map, translate=translate)
    active_text = _format_resource_names(active, emoji_map, translate=translate)
    default_prompt = (
        "<b>{country}</b> – extra resources.\n"
        "Current extras: {extras}.\n"
        "Disabled resources: {disabled}.\n"
        "Active resources: {active}.\n\n"
        "Send updates as <code>resource amount</code> pairs separated by commas or new lines. "
        "You can also use <code>resource:amount</code>. Use zero or negative values to remove an entry."
    )
    if translate is not None:
        return translate(
            "admin_extra_resources",
            "input_header",
            default=default_prompt,
            country=escape(country),
            extras=extras_text,
            disabled=disabled_text,
            active=active_text,
        )
    return default_prompt.format(
        country=escape(country),
        extras=extras_text,
        disabled=disabled_text,
        active=active_text,
    )


def _extra_resources_menu_text(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    info = snapshot.get("countries", {}).get(country, {})
    extras_text = _format_extra_mapping(
        info.get("extra_resources", {}), emoji_map, translate=translate
    )
    default_prompt = (
        "<b>{country}</b> – extra resources.\n"
        "Current extras: {extras}.\n\n"
        "Choose an action:"
    )
    if translate is not None:
        return translate(
            "admin_extra_resources",
            "menu_header",
            default=default_prompt,
            country=escape(country),
            extras=extras_text,
        )
    return default_prompt.format(country=escape(country), extras=extras_text)


def _extra_resources_menu_keyboard(
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    edit_label = (
        translate(
            "admin_extra_resources",
            "menu_edit_button",
            default="✏️ Update extras",
        )
        if translate
        else "✏️ Update extras"
    )
    localize_label = (
        translate(
            "admin_extra_resources",
            "menu_localize_button",
            default="🌐 Set localized name",
        )
        if translate
        else "🌐 Set localized name"
    )
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=edit_label, callback_data="admin:extra_resources:edit")],
            [
                InlineKeyboardButton(
                    text=localize_label,
                    callback_data="admin:extra_resources:localize",
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label, callback_data="admin:extra_resources:country:back"
                )
            ],
        ]
    )


def _deal_menu_text(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> Tuple[str, bool]:
    info = snapshot.get("countries", {}).get(country, {})
    raw_deals = info.get("deals", []) if isinstance(info, dict) else []
    deals = [
        entry for entry in (_normalise_deal_entry(item) for item in raw_deals) if entry
    ]
    header = (
        "<b>{country}</b> – deals."
        if translate is None
        else translate(
            "admin_deals",
            "menu_header",
            default="<b>{country}</b> – deals.",
            country=escape(country),
        )
    )
    if translate is None:
        header = header.format(country=escape(country))
    if not deals:
        empty_text = (
            translate(
                "admin_deals",
                "empty_state",
                default="No deals configured.",
            )
            if translate
            else "No deals configured."
        )
        return f"{header}\n\n{empty_text}", False

    lines = [header, ""]
    for entry in deals:
        resource_label = format_resource_label(
            entry["resource"], emoji_map, translator=translate
        )
        lines.append(
            translate(
                "admin_deals",
                "deal_line",
                default="• {label}: {resource} @ {price} each (max {max_per_move}/move)",
                label=escape(entry["label"]),
                resource=escape(resource_label),
                price=entry["price_per_unit"],
                max_per_move=entry["max_per_move"],
            )
            if translate
            else (
                "• {label}: {resource} @ {price} each (max {max_per_move}/move)".format(
                    label=entry["label"],
                    resource=resource_label,
                    price=entry["price_per_unit"],
                    max_per_move=entry["max_per_move"],
                )
            )
        )
    return "\n".join(lines), True


def _deals_menu_keyboard(
    translate: Optional[Translator] = None,
    *,
    has_deals: bool = False,
) -> InlineKeyboardMarkup:
    add_label = (
        translate("admin_deals", "add_button", default="➕ Add deal")
        if translate
        else "➕ Add deal"
    )
    edit_label = (
        translate("admin_deals", "edit_button", default="✏️ Edit deal")
        if translate
        else "✏️ Edit deal"
    )
    delete_label = (
        translate("admin_deals", "delete_button", default="🗑️ Remove deal")
        if translate
        else "🗑️ Remove deal"
    )
    back_label = (
        translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    )
    return InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=add_label, callback_data="admin:deals:add")],
            [
                InlineKeyboardButton(
                    text=edit_label,
                    callback_data="admin:deals:edit" if has_deals else "admin:noop",
                ),
                InlineKeyboardButton(
                    text=delete_label,
                    callback_data="admin:deals:delete" if has_deals else "admin:noop",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=back_label, callback_data="admin:deals:country:back"
                )
            ],
        ]
    )


async def _render_deals_menu(
    query,
    context,
    db: Database,
    *,
    country: str,
    translate: Translator,
) -> None:
    emoji_map = _resource_emojis(context)
    snapshot = db.snapshot()
    header, has_deals = _deal_menu_text(country, snapshot, emoji_map, translate)
    keyboard = _deals_menu_keyboard(translate, has_deals=has_deals)
    if query is not None:
        _store_message_context(_admin_state(context), query)
        await query.edit_message_text(
            header, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        return
    message_context = _admin_state(context).get("message_context")
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=header,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _show_deal_list(
    query,
    context,
    db: Database,
    *,
    country: str,
    page: int,
    back_callback: str,
    translate: Translator,
    prompt_key: str,
) -> None:
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country, {})
    raw_deals = info.get("deals", []) if isinstance(info, dict) else []
    deals = [
        entry for entry in (_normalise_deal_entry(item) for item in raw_deals) if entry
    ]
    emoji_map = _resource_emojis(context)

    def _label_builder(entry: Dict[str, Any]) -> Tuple[str, str]:
        resource_label = format_resource_label(
            entry["resource"], emoji_map, translator=translate
        )
        label = translate(
            "admin_deals",
            "deal_button",
            default="{label} ({resource})",
            label=entry["label"],
            resource=resource_label,
        )
        return label, entry["id"]

    prompt = translate(
        "admin_deals",
        prompt_key,
        default="Select a deal:",
    )
    keyboard = _build_list_keyboard(
        context,
        deals,
        page,
        prefix="admin:deals:deal",
        back_callback=back_callback,
        label_builder=_label_builder,
        empty_label=translate(
            "admin_deals",
            "empty_state",
            default="No deals configured.",
        ),
        token_prefix="d",
        translate=translate,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)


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


def _disabled_resource_prompt(
    country: str,
    snapshot: Dict[str, Dict],
    emoji_map: Optional[Dict[str, str]] = None,
    translate: Optional[Translator] = None,
) -> str:
    info = snapshot.get("countries", {}).get(country, {})
    disabled = info.get("disabled_resources", [])
    active = resource_list_for_country(snapshot, country)
    disabled_text = _format_resource_names(disabled, emoji_map, translate=translate)
    active_text = _format_resource_names(active, emoji_map, translate=translate)
    default_prompt = (
        "<b>{country}</b> – disabled resources.\n"
        "Currently disabled: {disabled}.\n"
        "Active resources: {active}.\n\n"
        "Send resource names separated by commas or new lines to toggle their disabled state. "
        "Prefix with '-' to re-enable a resource or '+' to disable explicitly. Send 'clear' to remove all disabled entries."
    )
    if translate is not None:
        return translate(
            "admin_disabled_resources",
            "input_header",
            default=default_prompt,
            country=escape(country),
            disabled=disabled_text,
            active=active_text,
        )
    return default_prompt.format(
        country=escape(country),
        disabled=disabled_text,
        active=active_text,
    )


def _disabled_resource_candidates(snapshot: Dict[str, Dict], country: str) -> List[str]:
    info = snapshot.get("countries", {}).get(country, {})
    resources = set(info.get("resources", {}).keys())
    resources.update(info.get("extra_resources", {}).keys())
    resources.update(info.get("disabled_resources", []))
    return sorted(resources)


def _build_disabled_resource_keyboard(
    context,
    country: str,
    resources: List[str],
    disabled: set[str],
    *,
    translate: Optional[Translator] = None,
    page: int = 0,
    back_callback: str,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    namespace = f"admin:disabled_resources:{country}"
    _reset_keyboard_tokens(state, namespace)
    emoji_map = _resource_emojis(context)
    visible, total_pages, current_page = _paginate(resources, page)
    for resource in visible:
        token = _register_keyboard_token(state, namespace, resource, prefix="d")
        label = format_resource_label(resource, emoji_map, translator=translate)
        prefix = "🚫" if resource in disabled else "✅"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {label}",
                    callback_data=f"admin:disabled_resources:resource:toggle:{token}",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                "admin:disabled_resources:resource:page", current_page, total_pages, translate=translate
            )
        )
    back_label = translate("general", "back", default="⬅️ Back") if translate else "⬅️ Back"
    rows.append(
        [InlineKeyboardButton(text=back_label, callback_data=back_callback)]
    )
    return InlineKeyboardMarkup(rows)


async def _render_disabled_resource_selector(
    context,
    config: BotConfig,
    translate: Translator,
    state: Dict[str, Any],
    db: Database,
    *,
    query=None,
    page: int = 0,
) -> None:
    country = state.get("country")
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        await _admin_disabled_resources(query, ["country"], context, config, db)
        return
    candidates = _disabled_resource_candidates(snapshot, country)
    before_disabled = list(info.get("disabled_resources", []))
    disabled_set = set(before_disabled)
    active = [r for r in candidates if r not in disabled_set]
    emoji_map = _resource_emojis(context)
    disabled_text = _format_resource_names(disabled_set, emoji_map, translate=translate)
    active_text = _format_resource_names(active, emoji_map, translate=translate)
    overview = translate(
        "admin_disabled_resources",
        "inline_overview",
        default=(
            "<b>{country}</b> – disabled resources.\n"
            "Currently disabled: {disabled}.\n"
            "Active resources: {active}.\n\n"
            "Tap a resource to toggle its disabled state."
        ),
        country=escape(str(country)),
        disabled=disabled_text,
        active=active_text,
    )
    state.update({"stage": "resource", "page": page})
    keyboard = _build_disabled_resource_keyboard(
        context,
        country,
        candidates,
        disabled_set,
        translate=translate,
        page=page,
        back_callback="admin:disabled_resources:country:back",
    )
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            overview,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=overview,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


def _modifier_names(snapshot: Dict[str, Dict], country: str, config: BotConfig) -> List[str]:
    names = {_canonical_modifier_key(key) for key in config.default_modifiers.dict().keys()}
    modifiers = snapshot.get("countries", {}).get(country, {}).get("modifiers", {})
    names.update(_canonical_modifier_key(key) for key in modifiers.keys())
    return sorted(names)


def _modifier_label(
    modifier_key: str,
    translate: Optional[Translator] = None,
    *,
    include_emoji: bool = True,
) -> str:
    canonical = _canonical_modifier_key(modifier_key)
    meta = MODIFIER_LABELS.get(canonical, {})
    default_label = meta.get("label") or canonical.replace("_", " ").title()
    label = (
        translate("modifiers", canonical, default=default_label)
        if translate is not None
        else default_label
    )
    emoji = None
    if translate and include_emoji:
        translated = translate("modifier_emojis", canonical)
        if translated and translated != canonical:
            emoji = translated
    prefix = f"{emoji} " if emoji else ""
    return f"{prefix}{label}"


def _build_modifier_keyboard(
    context,
    modifier_names: List[str],
    values: Dict[str, float],
    prefix: str,
    back_callback: str,
    page: int,
    *,
    namespace: Optional[str] = None,
    back_label: Optional[str] = None,
    translate: Optional[Translator] = None,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    state = _admin_state(context)
    token_namespace = namespace or prefix
    _reset_keyboard_tokens(state, token_namespace)
    translator = _resolve_admin_translator(context, translate)
    if translator:
        empty_label = translator(
            "admin_modifiers",
            "keyboard_empty",
            default="No modifiers",
        )
        manual_label = translator(
            "admin_modifiers",
            "keyboard_manual_entry",
            default="⌨️ Enter modifier key",
        )
        default_back_label = translator(
            "admin_modifiers",
            "keyboard_back",
            default=translator("general", "back", default="⬅️ Back"),
        )
    else:
        empty_label = "No modifiers"
        manual_label = "⌨️ Enter modifier key"
        default_back_label = "⬅️ Back"
    back_text = back_label or default_back_label
    if modifier_names:
        visible, total_pages, current_page = _paginate(modifier_names, page)
        for name in visible:
            value = _modifier_value(values, name)
            label = _modifier_label(name, translator)
            display = (
                f"{label} ({value:.2f})"
                if isinstance(value, (int, float))
                else label
            )
            token = _register_keyboard_token(state, token_namespace, name, prefix="m")
            rows.append(
                [
                    InlineKeyboardButton(
                        text=display,
                        callback_data=f"{prefix}:select:{token}",
                    )
                ]
            )
        if total_pages > 1:
            rows.append(
                _build_pagination_row(
                    prefix, current_page, total_pages, translate=translator
                )
            )
    else:
        rows.append([InlineKeyboardButton(text=empty_label, callback_data="admin:noop")])
    rows.append(
        [
            InlineKeyboardButton(
                text=manual_label, callback_data=f"{prefix}:manual"
            )
        ]
    )
    rows.append([InlineKeyboardButton(text=back_text, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)

logger = logging.getLogger(__name__)
game_logger = get_game_logger()


def _menu_history(context) -> List[str]:
    return context.user_data.setdefault("menu_history", [])


def _record_menu_action(context, action: str) -> None:
    history = _menu_history(context)
    if history and history[-1] == action:
        return
    history.append(action)
    if len(history) > 20:
        del history[:-20]


def _language_prompt_and_keyboard(
    context,
    config: BotConfig,
    db: Database,
    user_id: int,
    translate: Translator,
) -> Tuple[str, InlineKeyboardMarkup, str]:
    languages = config.languages or {}
    current_language = db.get_player_language(user_id)
    context.user_data["language"] = current_language
    prompt = translate(
        "language",
        "prompt",
        default="🌐 Choose your preferred language:",
    )
    keyboard = build_language_keyboard(languages, current_language, translate)
    return prompt, keyboard, current_language


def _initialise_tradable_resources(database: Database, config: BotConfig) -> List[str]:
    if database.has_tradable_resource_config():
        return database.list_tradable_resources()
    configured = list(config.tradable_resources or [])
    return database.set_tradable_resources(configured)


def _sync_i18n_settings(config: BotConfig, database: Database) -> None:
    """Align persisted i18n settings with the live configuration."""

    snapshot = database.snapshot()
    settings = snapshot.get("settings") if isinstance(snapshot, dict) else {}
    if not isinstance(settings, dict):
        settings = {}

    updated = False
    stored_enable = settings.get("enable_i18n")
    if isinstance(stored_enable, bool):
        config.enable_i18n = stored_enable
    else:
        stored_enable = bool(config.enable_i18n)
        updated = True

    stored_default = settings.get("default_language")
    if isinstance(stored_default, str) and stored_default.strip():
        config.default_language = stored_default.strip()
    else:
        stored_default = (config.default_language or "en").strip() or "en"
        updated = True

    if updated:
        def mutator(data: Dict[str, Any]) -> None:
            settings = data.setdefault("settings", {})
            settings["enable_i18n"] = stored_enable
            settings["default_language"] = stored_default

        database.update(mutator)

    database.default_language = config.default_language


async def handle_application_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    error = getattr(context, "error", None)
    if _is_message_not_modified_error(error):
        logger.info("Ignoring BadRequest: message is not modified.")
        return
    logger.exception(
        "Unhandled application exception while processing update %s", update, exc_info=True
    )
    signature = _exception_signature(error)
    if _error_alert_suppressed(signature):
        logger.info("Suppressing duplicate error alert for signature %s", signature)
        return

    summary = _summarize_update_for_alert(update)
    message_parts = ["There's an error", summary]
    if error:
        message_parts.append(_format_exception_details(error))
    message = "\n\n".join(message_parts)
    if len(message) > 4000:
        message = message[:3997] + "..."

    try:
        await _alert_sysadmins(
            context,
            message,
            label="unhandled application error",
        )
    except Exception:
        logger.exception("Failed to alert sysadmins of unhandled error", exc_info=True)


def build_application(config: BotConfig) -> Tuple[Database, "Application"]:  # type: ignore[name-defined]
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
    application.add_handler(MessageHandler(filters.Document.ALL, handle_document_message))
    application.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_text_message))
    application.add_error_handler(handle_application_error)
    return database, application


async def post_init(application) -> None:
    logger.info("Bot initialised with username %s", (await application.bot.get_me()).username)


def is_admin(user_id: int, config: BotConfig, db: Optional[Database] = None) -> bool:
    return user_id in _gather_role_ids("admin", config, db)


def is_sysadmin(user_id: int, config: BotConfig, db: Optional[Database] = None) -> bool:
    return user_id in _gather_role_ids("sysadmin", config, db)


def _admin_recipient_ids(config: BotConfig, db: Optional[Database] = None) -> set[int]:
    recipients = _gather_role_ids("admin", config, db)
    recipients.update(_gather_role_ids("sysadmin", config, db))
    return recipients


def _all_player_ids(db: Database) -> set[int]:
    snapshot = db.snapshot()
    players = snapshot.get("players", {}) if isinstance(snapshot, dict) else {}
    recipients: set[int] = set()
    for pid in players.keys():
        try:
            recipients.add(int(pid))
        except Exception:
            continue
    return recipients


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if not user:
        return

    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    translate = _get_translator(context, user.id)
    admin_user = is_admin(user.id, config, db)
    sysadmin_user = is_sysadmin(user.id, config, db)
    password_required = db.get_registration_password_required()
    stored_password = _resolve_registration_password(
        context,
        config,
        db,
        require_password=password_required,
    )

    snapshot = db.snapshot()
    player_entry = snapshot.get("players", {}).get(str(user.id))

    if admin_user and not player_entry:
        db.register_player(user.id, name=user.full_name)
        db.add_admin(user.id)
        snapshot = db.snapshot()
        player_entry = snapshot.get("players", {}).get(str(user.id))

    if not player_entry and not stored_password:
        db.register_player(user.id, name=user.full_name)
        snapshot = db.snapshot()
        player_entry = snapshot.get("players", {}).get(str(user.id))

    if not player_entry:
        message_target = update.message or (
            update.callback_query.message if update.callback_query else None
        )
        welcome_intro = _welcome_intro_text(translate)
        registration_hint = _welcome_hint_text(translate)
        payload = f"{welcome_intro}\n\n{registration_hint}"
        if message_target:
            await message_target.reply_text(
                payload,
                parse_mode=ParseMode.HTML,
            )
        else:
            chat = update.effective_chat
            if chat:
                await chat.send_message(
                    payload,
                    parse_mode=ParseMode.HTML,
                )
        return

    if player_entry.get("country"):
        db.assign_player(user.id, player_entry["country"], name=user.full_name)
    elif player_entry.get("name") != user.full_name:
        def mutator(data: Dict[str, Any]) -> None:
            players = data.setdefault("players", {})
            info = players.setdefault(str(user.id), {"user_id": user.id})
            info["name"] = user.full_name

        db.update(mutator)

    reply_markup = main_menu(admin_user, translate, is_sysadmin=sysadmin_user)
    welcome_intro = _welcome_intro_text(translate)
    context.user_data["menu_history"] = ["main"]
    if update.message:
        await update.message.reply_text(
            welcome_intro, parse_mode=ParseMode.HTML, reply_markup=reply_markup
        )
    elif update.callback_query and update.callback_query.message:
        await update.callback_query.message.reply_text(
            welcome_intro, parse_mode=ParseMode.HTML, reply_markup=reply_markup
        )


async def language(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if not user or message is None:
        return

    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    translate = _get_translator(context, user.id)

    if not config.enable_i18n:
        await message.reply_text(
            translate(
                "language",
                "feature_disabled",
                default="Language selection is currently disabled.",
            )
        )
        return

    snapshot = db.snapshot()
    player_entry = snapshot.get("players", {}).get(str(user.id))
    if not isinstance(player_entry, dict):
        await message.reply_text(
            translate(
                "language",
                "registration_required",
                default="Please register before choosing a language.",
            )
        )
        return

    history = _menu_history(context)
    if not history:
        history.append("main")
    _record_menu_action(context, "language")

    prompt, keyboard, _ = _language_prompt_and_keyboard(
        context, config, db, user.id, translate
    )
    await message.reply_text(
        prompt,
        reply_markup=keyboard,
    )


async def password(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    message = update.effective_message
    if not user or message is None:
        return

    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    translate = _get_translator(context, user.id)
    password_required = db.get_registration_password_required()
    stored_password = _resolve_registration_password(
        context,
        config,
        db,
        require_password=password_required,
    )

    if not stored_password:
        snapshot = db.snapshot()
        existing_entry = snapshot.get("players", {}).get(str(user.id))
        db.register_player(user.id, name=user.full_name)

        if existing_entry:
            await message.reply_text(
                translate(
                    "registration",
                    "already_registered",
                    default="You are already registered. We'll keep your details up to date for the admins.",
                )
            )
            return

        await message.reply_text(
            translate(
                "registration",
                "success",
                default="Registration successful! An administrator will assign you a country soon.",
            )
        )
        return

    if not context.args:
        await message.reply_text(
            translate(
                "registration",
                "prompt",
                default="Please provide the registration password, e.g. /password <token>.",
            )
        )
        return

    supplied = context.args[0].strip()
    if supplied != stored_password:
        await message.reply_text(
            translate(
                "registration",
                "incorrect_password",
                default=(
                    "Incorrect registration password. Please double-check or contact an administrator."
                ),
            )
        )
        return

    snapshot = db.snapshot()
    existing_entry = snapshot.get("players", {}).get(str(user.id))
    db.register_player(user.id, name=user.full_name)

    if existing_entry:
        await message.reply_text(
            translate(
                "registration",
                "already_registered",
                default="You are already registered. We'll keep your details up to date for the admins.",
            )
        )
        return

    await message.reply_text(
        translate(
            "registration",
            "success",
            default="Registration successful! An administrator will assign you a country soon.",
        )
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

    if data.startswith("country:"):
        await handle_country_actions(query, data.split(":")[1:], context, config, db)
        return

    if data.startswith("language:"):
        await handle_language_actions(query, data.split(":"), context, config, db)
        return

    if data.startswith("trade:"):
        await handle_trade_actions(query, data.split(":")[1:], context, config, db)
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
        await show_country_view(query, context, config, db)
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
        if not config.enable_i18n:
            await query.edit_message_text(
                translate(
                    "language",
                    "feature_disabled",
                    default="Language selection is currently disabled.",
                ),
                reply_markup=main_menu(
                    admin_user, translate, is_sysadmin=sysadmin_user
                ),
            )
            context.user_data["menu_history"] = ["main"]
            return
        if record_history:
            history = _menu_history(context)
            if not history:
                history.append("main")
            _record_menu_action(context, action)
        prompt, keyboard, _ = _language_prompt_and_keyboard(
            context, config, db, user_id, translate
        )
        await query.edit_message_text(
            prompt,
            reply_markup=keyboard,
        )
        return


async def handle_language_actions(
    query,
    parts: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    if not parts:
        return

    user_id = query.from_user.id
    translate = _get_translator(context, user_id)
    admin_user = is_admin(user_id, config, db)
    sysadmin_user = is_sysadmin(user_id, config, db)

    if not config.enable_i18n:
        await query.edit_message_text(
            translate(
                "language",
                "feature_disabled",
                default="Language selection is currently disabled.",
            ),
            reply_markup=main_menu(admin_user, translate, is_sysadmin=sysadmin_user),
        )
        context.user_data["menu_history"] = ["main"]
        return

    snapshot = db.snapshot()
    player_entry = snapshot.get("players", {}).get(str(user_id))
    if not isinstance(player_entry, dict):
        registration_prompt = translate(
            "language",
            "registration_required",
            default="Please register before choosing a language.",
        )
        await query.answer(registration_prompt, show_alert=True)
        context.user_data["menu_history"] = ["main"]
        await query.edit_message_text(
            _welcome_intro_text(translate),
            parse_mode=ParseMode.HTML,
            reply_markup=main_menu(admin_user, translate, is_sysadmin=sysadmin_user),
        )
        return

    action = parts[1] if len(parts) > 1 else ""
    if action == "set" and len(parts) > 2:
        requested_code = parts[2].strip()
        languages = config.languages or {}
        if requested_code not in languages:
            return
        new_language = db.set_player_language(user_id, requested_code)
        context.user_data["language"] = new_language
        translate = _get_translator(context, user_id)
        prompt, keyboard, _ = _language_prompt_and_keyboard(
            context, config, db, user_id, translate
        )
        meta = languages.get(new_language)
        label = (
            f"{getattr(meta, 'flag', '')} {getattr(meta, 'name', new_language.upper())}".strip()
            if meta
            else new_language.upper()
        )
        confirmation = translate(
            "language",
            "updated",
            default="✅ Language updated to {language_name}.",
            language_name=label,
        )
        text = f"{confirmation}\n\n{prompt}" if confirmation else prompt
        await query.edit_message_text(
            text,
            reply_markup=keyboard,
        )
        _record_menu_action(context, "language")
        return


async def show_country_view(query, context, config: BotConfig, db: Database) -> None:
    snapshot = db.snapshot()
    user_id = query.from_user.id
    translate = _get_translator(context, user_id)
    admin_user = is_admin(user_id, config, db)
    sysadmin_user = is_sysadmin(user_id, config, db)
    country_name = player_country(snapshot, user_id)
    if not country_name:
        await query.edit_message_text(
            translate(
                "errors",
                "no_country_assignment",
                default="You are not assigned to any country yet.",
            ),
            reply_markup=main_menu(
                admin_user, translate, is_sysadmin=sysadmin_user
            ),
        )
        return

    country_record = snapshot["countries"][country_name]
    country = build_country(country_record)
    emoji_map = _resource_emojis(context)
    decisions = snapshot.get("control_decisions", {}).get(country_name, [])
    text = country.describe(
        snapshot.get("global_variables", {}),
        resource_emojis=emoji_map,
        translator=translate,
    )
    war_lines = _format_war_lines(
        snapshot.get("wars", {}).values(),
        country_name,
        translate,
        country_flags={
            name: info.get("flag", "🏳️")
            for name, info in snapshot.get("countries", {}).items()
            if isinstance(info, dict)
        },
    )
    if war_lines:
        war_heading = translate(
            "country_view", "wars_heading", default="⚔️ War status"
        )
        text = f"{text}\n\n{war_heading}\n" + "\n".join(war_lines)
    keyboard = _build_country_view_keyboard(
        config,
        country,
        translate,
        resource_emojis=emoji_map,
        has_control_decisions=bool(decisions),
    )
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


def _build_country_view_keyboard(
    config: BotConfig,
    country: Country,
    translate: Translator,
    *,
    resource_emojis: Optional[Dict[str, str]] = None,
    has_control_decisions: bool = False,
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    disabled_resources = set(country.disabled_resources)
    if has_control_decisions:
        rows.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "country_view",
                        "control_decisions",
                        default="🧭 Control decisions",
                    ),
                    callback_data="country:decisions",
                )
            ]
        )
    for resource in PURCHASABLE_BUILDINGS:
        if resource in disabled_resources:
            continue
        cost = _calculate_purchase_cost(config, country, resource)
        if cost is None:
            continue
        building_emoji, building_name = _building_label_parts(
            resource, resource_emojis, translator=translate
        )
        money_emoji = _resource_emoji("money", resource_emojis)
        cost_display = f"{cost}{money_emoji}" if money_emoji else str(cost)
        prefix = f"{building_emoji} " if building_emoji else ""
        label = translate(
            "country_view",
            "buy_button",
            prefix=prefix,
            building=building_name,
            cost=cost_display,
            default=f"{prefix}Buy {building_name} (-{cost_display})",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"country:buy:{resource}",
                )
            ]
        )
    for deal in country.deals:
        if deal.resource in disabled_resources:
            continue
        cost = deal.price_per_unit
        if cost <= 0:
            continue
        money_emoji = _resource_emoji("money", resource_emojis)
        cost_display = f"{cost}{money_emoji}" if money_emoji else str(cost)
        label = translate(
            "country_deals",
            "button",
            label=deal.label,
            cost=cost_display,
            default=f"{deal.label} (-{cost_display})",
        )
        rows.append(
            [
                InlineKeyboardButton(
                    text=label,
                    callback_data=f"country:deal:{deal.id}",
                )
            ]
        )
    back_text = translate(
        "country_view",
        "back_button",
        default="⬅️ Back",
    )
    main_menu_text = translate(
        "country_view",
        "main_menu_button",
        default="🏠 Main Menu",
    )
    rows.append([InlineKeyboardButton(text=back_text, callback_data="country:back")])
    rows.append(
        [InlineKeyboardButton(text=main_menu_text, callback_data="menu:main")]
    )
    return InlineKeyboardMarkup(rows)


def _calculate_purchase_cost(config: BotConfig, country: Country, resource: str) -> Optional[int]:
    base_prices = config.purchase_prices.dict()
    if resource not in base_prices:
        return None
    base_cost = base_prices[resource]
    global_modifiers = config.purchase_price_modifiers.dict()
    modifier = float(global_modifiers.get(resource, 1.0))
    meta = PURCHASABLE_BUILDINGS.get(resource, {})
    modifier_key = meta.get("modifier_key")
    if modifier_key:
        modifier *= float(country.modifiers.get(modifier_key, 1.0))
    adjusted_cost = base_cost * modifier
    if adjusted_cost <= 0:
        return 0
    return max(1, int(math.ceil(adjusted_cost)))


async def handle_country_actions(
    query,
    parts: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    if not parts:
        return
    action = parts[0]
    if action == "back":
        history = context.user_data.get("menu_history", [])
        while history and history[-1] == "my_country":
            history.pop()
        target = history[-1] if history else "main"
        await handle_menu_actions(
            query,
            target,
            context,
            config,
            db,
            record_history=False,
        )
        return
    if action == "buy" and len(parts) > 1:
        await _handle_country_purchase(query, parts[1], context, config, db)
        return
    if action == "deal" and len(parts) > 1:
        await _handle_country_deal_purchase(query, parts[1], context, config, db)
        return
    if action == "decisions":
        page = 0
        if len(parts) > 2 and parts[1] == "page":
            try:
                page = int(parts[2])
            except (TypeError, ValueError):
                page = 0
        await _show_country_decisions(query, context, config, db, page=page)
        return
    if action == "decision_select" and len(parts) > 1:
        page = 0
        if len(parts) > 3 and parts[2] == "page":
            try:
                page = int(parts[3])
            except (TypeError, ValueError):
                page = 0
        await _select_country_decision(
            query, parts[1], context, config, db, page=page
        )
        return
    if action == "decisions_back":
        await show_country_view(query, context, config, db)
        return
    await query.answer()


async def _handle_country_purchase(
    query,
    resource: str,
    context,
    config: BotConfig,
    db: Database,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    if resource not in PURCHASABLE_BUILDINGS:
        await query.answer(
            translate(
                "country_purchase",
                "unknown_option",
                default="Unknown purchase option",
            ),
            show_alert=True,
        )
        return
    user_id = query.from_user.id
    snapshot = db.snapshot()
    country_name = player_country(snapshot, user_id)
    if not country_name:
        await query.answer(
            translate(
                "country_purchase",
                "not_assigned",
                default="You are not assigned to any country.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    country_record = snapshot.get("countries", {}).get(country_name)
    if not country_record:
        await query.answer(
            translate(
                "country_purchase",
                "country_not_found",
                default="Country not found.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    country = build_country(country_record)
    if resource in set(country.disabled_resources):
        await query.answer(
            translate(
                "country_purchase",
                "purchase_unavailable",
                default="Purchasing not available.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    cost = _calculate_purchase_cost(config, country, resource)
    if cost is None:
        await query.answer(
            translate(
                "country_purchase",
                "purchase_unavailable",
                default="Purchasing not available.",
            ),
            show_alert=True,
        )
        return

    result: Dict[str, str] = {"status": "pending"}
    audit_snapshot: Dict[str, Dict[str, int]] = {}
    actor = actor_from_user(query.from_user)
    timestamp = time.time()

    def mutator(data: Dict[str, Dict]) -> None:
        countries = data.setdefault("countries", {})
        country_data = countries.get(country_name)
        if not country_data:
            result["status"] = "missing"
            return
        disabled = set(country_data.get("disabled_resources", []))
        if resource in disabled:
            result["status"] = "disabled"
            return
        resources = country_data.setdefault("resources", {})
        current_money = int(resources.get("money", 0))
        current_buildings = int(resources.get(resource, 0))
        audit_snapshot["before"] = {
            "money": current_money,
            resource: current_buildings,
        }
        if current_money < cost:
            result["status"] = "insufficient"
            audit_snapshot["after"] = dict(audit_snapshot["before"])
            return
        resources["money"] = current_money - cost
        resources[resource] = current_buildings + 1
        audit_snapshot["after"] = {
            "money": resources["money"],
            resource: resources[resource],
        }
        result["status"] = "success"

    db.update(mutator)
    status = result.get("status")
    emoji_map = _resource_emojis(context)
    building_label = format_resource_label(
        resource, emoji_map, translator=translate
    )
    money_label = format_resource_label("money", emoji_map, translator=translate)
    cost_display = f"{cost} {money_label}".strip()
    if status == "insufficient":
        alert_text = translate(
            "country_purchase",
            "insufficient_funds_alert",
            building=building_label,
            money=money_label,
            cost=cost_display,
            default=(
                f"Not enough {money_label} to buy {building_label}. "
                f"Need {cost_display}."
            ),
        )
        await query.answer(alert_text, show_alert=True)
        if query.message:
            reply_text = translate(
                "country_purchase",
                "insufficient_funds_reply",
                building=building_label,
                money=money_label,
                cost=cost_display,
                default=(
                    f"❌ Insufficient {money_label} to purchase {building_label}. "
                    f"Need {cost_display}."
                ),
            )
            await query.message.reply_text(reply_text)
    elif status == "missing":
        await query.answer(
            translate(
                "country_purchase",
                "country_missing_alert",
                default="Country not available.",
            ),
            show_alert=True,
        )
    elif status == "success":
        alert_text = translate(
            "country_purchase",
            "purchase_success_alert",
            building=building_label,
            cost=cost_display,
            default=f"Purchased {building_label} for {cost_display}.",
        )
        await query.answer(alert_text)
        if query.message:
            reply_text = translate(
                "country_purchase",
                "purchase_success_reply",
                building=building_label,
                cost=cost_display,
                default=f"✅ Purchased {building_label} for {cost_display}.",
            )
            await query.message.reply_text(reply_text)
    elif status == "disabled":
        await query.answer(
            translate(
                "country_purchase",
                "purchase_unavailable",
                default="Purchasing not available.",
            ),
            show_alert=True,
        )
    else:
        await query.answer(
            translate(
                "country_purchase",
                "unable_to_process",
                default="Unable to process purchase.",
            ),
            show_alert=True,
        )

    if audit_snapshot:
        log_game_event(
            "country_purchase",
            actor=actor,
            target_country=country_name,
            resources_before=audit_snapshot.get("before", {}),
            resources_after=audit_snapshot.get("after", {}),
            metadata={
                "resource": resource,
                "cost": cost,
                "status": status,
                "handler": "_handle_country_purchase",
            },
            timestamp=timestamp,
            logger=game_logger,
        )

    await show_country_view(query, context, config, db)


async def _handle_country_deal_purchase(
    query,
    deal_id: str,
    context,
    config: BotConfig,
    db: Database,
) -> None:
    translate = _get_translator(context, query.from_user.id)
    user_id = query.from_user.id
    snapshot = db.snapshot()
    country_name = player_country(snapshot, user_id)
    if not country_name:
        await query.answer(
            translate(
                "country_purchase",
                "not_assigned",
                default="You are not assigned to any country.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    country_record = snapshot.get("countries", {}).get(country_name)
    if not country_record:
        await query.answer(
            translate(
                "country_purchase",
                "country_not_found",
                default="Country not found.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    raw_deals = country_record.get("deals", [])
    deal = None
    for entry in raw_deals:
        normalised = _normalise_deal_entry(entry) if isinstance(entry, dict) else None
        if normalised and normalised["id"] == deal_id:
            deal = normalised
            break
    if not deal:
        await query.answer(
            translate(
                "country_deals",
                "deal_missing_alert",
                default="Deal not available.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    resource = deal["resource"]
    disabled = set(country_record.get("disabled_resources", []))
    if resource in disabled:
        await query.answer(
            translate(
                "country_deals",
                "resource_disabled_alert",
                default="That resource is currently disabled.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    price_per_unit = int(deal.get("price_per_unit", 0))
    if price_per_unit <= 0:
        await query.answer(
            translate(
                "country_deals",
                "deal_unavailable_alert",
                default="This deal is not available.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return
    max_per_move = int(deal.get("max_per_move", 0))
    if price_per_unit < 200:
        used = _deal_purchase_count(snapshot, country_name, deal_id)
        remaining = max(0, max_per_move - used)
        if max_per_move > 0 and remaining <= 0:
            await query.answer(
                translate(
                    "country_deals",
                    "limit_reached_alert",
                    default="You've reached the max per move for this deal.",
                ),
                show_alert=True,
            )
            await show_country_view(query, context, config, db)
            return
        resource_label = format_resource_label(
            resource, _resource_emojis(context), translator=translate
        )
        prompt = translate(
            "country_deals",
            "quantity_prompt",
            default=(
                "Enter amount to purchase for {label} ({resource}). Max per move: {max_per_move}."
            ),
            label=deal["label"],
            resource=resource_label,
            max_per_move=max_per_move,
            remaining=remaining,
        )
        context.user_data["deal_purchase"] = {
            "country": country_name,
            "deal_id": deal_id,
        }
        _set_awaiting_input(
            context,
            {"flow": "country_deal_purchase", "handler": "deal_quantity"},
        )
        if query.message:
            await query.message.reply_text(prompt, parse_mode=ParseMode.HTML)
        await query.answer()
        return
    await _process_country_deal_purchase(
        context,
        db,
        deal_id=deal_id,
        country_name=country_name,
        quantity=1,
        query=query,
        config=config,
    )


async def _process_country_deal_purchase(
    context,
    db: Database,
    *,
    deal_id: str,
    country_name: str,
    quantity: int,
    config: BotConfig,
    query=None,
    message: Optional[Message] = None,
) -> None:
    user_id = None
    if query is not None and getattr(query, "from_user", None):
        user_id = query.from_user.id
    elif message is not None and getattr(message, "from_user", None):
        user_id = message.from_user.id
    translate = _get_translator(context, user_id) if user_id is not None else None
    translator = translate or (lambda *args, **kwargs: "")
    snapshot = db.snapshot()
    country_record = snapshot.get("countries", {}).get(country_name)
    if not country_record:
        if query is not None:
            await query.answer(
                translator(
                    "country_purchase",
                    "country_not_found",
                    default="Country not found.",
                ),
                show_alert=True,
            )
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_purchase",
                    "country_not_found",
                    default="Country not found.",
                )
            )
        return
    raw_deals = country_record.get("deals", [])
    deal = None
    for entry in raw_deals:
        normalised = _normalise_deal_entry(entry) if isinstance(entry, dict) else None
        if normalised and normalised["id"] == deal_id:
            deal = normalised
            break
    if not deal:
        if query is not None:
            await query.answer(
                translator(
                    "country_deals",
                    "deal_missing_alert",
                    default="Deal not available.",
                ),
                show_alert=True,
            )
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_deals",
                    "deal_missing_alert",
                    default="Deal not available.",
                )
            )
        return
    resource = deal["resource"]
    price_per_unit = int(deal.get("price_per_unit", 0))
    max_per_move = int(deal.get("max_per_move", 0))
    if quantity <= 0:
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_deals",
                    "quantity_invalid",
                    default="Please enter a positive integer amount.",
                )
            )
        return

    result: Dict[str, str] = {"status": "pending"}
    audit_snapshot: Dict[str, Dict[str, int]] = {}
    actor = actor_from_user(
        getattr(query, "from_user", None) or getattr(message, "from_user", None)
    )
    timestamp = time.time()
    current_move = _current_move_number(snapshot)

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country_name)
        if not country_data:
            result["status"] = "missing"
            return
        disabled = set(country_data.get("disabled_resources", []))
        if resource in disabled:
            result["status"] = "disabled"
            return
        resources = country_data.setdefault("resources", {})
        storage = resource_storage_for_country(country_data, resource)
        current_money = int(resources.get("money", 0))
        current_resource = int(storage.get(resource, 0))
        cost = price_per_unit * quantity
        audit_snapshot["before"] = {
            "money": current_money,
            resource: current_resource,
        }
        purchases = data.setdefault("deal_purchases", {})
        country_purchases = purchases.setdefault(country_name, {})
        move_key = str(current_move)
        move_purchases = country_purchases.setdefault(move_key, {})
        try:
            current_count = int(move_purchases.get(deal_id, 0))
        except (TypeError, ValueError):
            current_count = 0
        if max_per_move > 0 and current_count + quantity > max_per_move:
            result["status"] = "limit"
            audit_snapshot["after"] = dict(audit_snapshot["before"])
            return
        if current_money < cost:
            result["status"] = "insufficient"
            audit_snapshot["after"] = dict(audit_snapshot["before"])
            return
        resources["money"] = current_money - cost
        storage[resource] = current_resource + quantity
        move_purchases[deal_id] = current_count + quantity
        audit_snapshot["after"] = {
            "money": resources["money"],
            resource: storage[resource],
        }
        result["status"] = "success"

    db.update(mutator)
    status = result.get("status")
    emoji_map = _resource_emojis(context)
    resource_label = format_resource_label(resource, emoji_map, translator=translate)
    money_label = format_resource_label("money", emoji_map, translator=translate)
    cost_display = f"{price_per_unit * quantity} {money_label}".strip()
    if status == "insufficient":
        alert_text = translator(
            "country_deals",
            "insufficient_funds_alert",
            money=money_label,
            resource=resource_label,
            cost=cost_display,
            amount=quantity,
            default=f"Not enough {money_label} to buy {quantity} {resource_label}. Need {cost_display}.",
        )
        if query is not None:
            await query.answer(alert_text, show_alert=True)
            if query.message is not None and translate is not None:
                await query.message.reply_text(
                    translate(
                        "country_deals",
                        "insufficient_funds_reply",
                        money=money_label,
                        resource=resource_label,
                        cost=cost_display,
                        amount=quantity,
                        default=(
                            f"❌ Insufficient {money_label} to buy {quantity} {resource_label}. "
                            f"Need {cost_display}."
                        ),
                    )
                )
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_deals",
                    "insufficient_funds_reply",
                    money=money_label,
                    resource=resource_label,
                    cost=cost_display,
                    amount=quantity,
                    default=(
                        f"❌ Insufficient {money_label} to buy {quantity} {resource_label}. "
                        f"Need {cost_display}."
                    ),
                )
            )
    elif status == "limit":
        remaining = max(0, max_per_move - _deal_purchase_count(snapshot, country_name, deal_id))
        alert_text = translator(
            "country_deals",
            "limit_reached_alert",
            default="You've reached the max per move for this deal.",
        )
        if query is not None:
            await query.answer(alert_text, show_alert=True)
            if query.message is not None and translate is not None:
                await query.message.reply_text(
                    translate(
                        "country_deals",
                        "limit_exceeded_reply",
                        label=deal["label"],
                        remaining=remaining,
                        default="❌ You can only buy {remaining} more this move for {label}.",
                    )
                )
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_deals",
                    "limit_exceeded_reply",
                    label=deal["label"],
                    remaining=remaining,
                    default="❌ You can only buy {remaining} more this move for {label}.",
                )
            )
    elif status == "missing":
        if query is not None:
            await query.answer(
                translator(
                    "country_purchase",
                    "country_missing_alert",
                    default="Country not available.",
                ),
                show_alert=True,
            )
    elif status == "success":
        alert_text = translator(
            "country_deals",
            "purchase_success_alert",
            resource=resource_label,
            cost=cost_display,
            amount=quantity,
            default=f"Purchased {quantity} {resource_label} for {cost_display}.",
        )
        if query is not None:
            await query.answer(alert_text)
            if query.message is not None and translate is not None:
                await query.message.reply_text(
                    translate(
                        "country_deals",
                        "purchase_success_reply",
                        resource=resource_label,
                        cost=cost_display,
                        amount=quantity,
                        default=f"✅ Purchased {quantity} {resource_label} for {cost_display}.",
                    )
                )
        if message is not None and translate is not None:
            await message.reply_text(
                translate(
                    "country_deals",
                    "purchase_success_reply",
                    resource=resource_label,
                    cost=cost_display,
                    amount=quantity,
                    default=f"✅ Purchased {quantity} {resource_label} for {cost_display}.",
                )
            )
    elif status == "disabled":
        if query is not None:
            await query.answer(
                translator(
                    "country_deals",
                    "resource_disabled_alert",
                    default="That resource is currently disabled.",
                ),
                show_alert=True,
            )
            if query.message is not None and translate is not None:
                await query.message.reply_text(
                    translate(
                        "country_deals",
                        "resource_disabled_alert",
                        default="That resource is currently disabled.",
                    )
                )
    else:
        if query is not None:
            await query.answer(
                translator(
                    "country_deals",
                    "deal_unavailable_alert",
                    default="This deal is not available.",
                ),
                show_alert=True,
            )

    if audit_snapshot:
        log_game_event(
            "country_deal_purchase",
            actor=actor,
            target_country=country_name,
            resources_before=audit_snapshot.get("before", {}),
            resources_after=audit_snapshot.get("after", {}),
            metadata={
                "deal_id": deal_id,
                "resource": resource,
                "price_per_unit": price_per_unit,
                "quantity": quantity,
                "status": status,
                "handler": "_process_country_deal_purchase",
            },
            timestamp=timestamp,
            logger=game_logger,
        )

    if query is not None:
        await show_country_view(query, context, config, db)


async def _show_country_decisions(
    query, context, config: BotConfig, db: Database, page: int = 0
) -> None:
    translate = _get_translator(context, query.from_user.id)
    snapshot = db.snapshot()
    country_name = player_country(snapshot, query.from_user.id)
    if not country_name:
        await query.answer(
            translate(
                "errors",
                "no_country_assignment",
                default="You are not assigned to any country yet.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return

    decisions = db.list_control_decisions(country_name)
    visible_decisions, total_pages, current_page = _paginate(
        decisions, page, per_page=5
    )
    emoji_map = _resource_emojis(context)
    current_move = _current_move_number(snapshot)
    history_entry = snapshot.get("control_decision_history", {}).get(country_name, {})
    usage_counts = _control_decision_usage_counts(history_entry)
    selection = snapshot.get("control_decision_choices", {}).get(country_name)
    selected_number = None
    if selection and int(selection.get("move", 0)) == current_move:
        try:
            selected_number = int(selection.get("number"))
        except (TypeError, ValueError):
            selected_number = None

    lines: List[str] = []
    decisions_with_status: List[Dict[str, Any]] = []
    if not decisions:
        lines.append(
            translate(
                "control_decisions",
                "none_available",
                default="No control decisions configured for your country.",
            )
        )
    else:
        for entry in visible_decisions:
            number = entry.get("number")
            local_failed, foreign_failed = _control_decision_condition_failures(
                entry, snapshot, country_name
            )
            resource_failed = _control_decision_projection_has_negative(
                snapshot, country_name, entry
            )
            available = _control_decision_is_available(entry, usage_counts)
            selectable = not local_failed and not resource_failed and available
            if entry.get("enabled", True) is False:
                status = "disabled"
            else:
                status = (
                    "unavailable"
                    if not selectable
                    else ("selected" if selected_number == number else "available")
                )
            status_icon = _control_decision_player_status_icon(translate, status)
            entry_with_status = dict(entry)
            entry_with_status["_player_status"] = status
            decisions_with_status.append(entry_with_status)
            name = escape(str(entry.get("name", number)))
            description = _render_stored_text(entry.get("description", ""))
            remaining = _control_decision_uses_remaining(entry, usage_counts)
            if remaining is None:
                uses_text = translate(
                    "control_decisions",
                    "uses_unlimited",
                    default="Unlimited",
                )
                uses_label = translate(
                    "control_decisions",
                    "uses_line_unlimited",
                    default="Uses: {uses}",
                    uses=uses_text,
                )
            else:
                try:
                    number_value = int(number)
                except (TypeError, ValueError):
                    number_value = None
                used_count = usage_counts.get(number_value, 0) if number_value is not None else 0
                max_uses = _control_decision_max_uses(entry)
                uses_label = translate(
                    "control_decisions",
                    "uses_line",
                    default="Uses: {used}/{max}",
                    used=used_count,
                    max=max_uses,
                )
            entry_with_status["_player_uses_label"] = uses_label
            reason_line = ""
            if status in {"unavailable", "disabled"}:
                reason_key = None
                reason_default = "Unavailable"
                if entry.get("enabled", True) is False:
                    reason_key = "unavailable_reason_disabled"
                    reason_default = "Disabled by admins"
                elif remaining is not None and remaining <= 0:
                    reason_key = "unavailable_reason_used"
                    reason_default = "Already used"
                elif resource_failed:
                    reason_key = "unavailable_reason_resources"
                    reason_default = "Not enough resources"
                elif local_failed:
                    reason_key = "unavailable_reason_conditions"
                    reason_default = "Conditions aren't met"
                if reason_key:
                    reason_text = translate(
                        "control_decisions",
                        reason_key,
                        default=reason_default,
                    )
                    reason_line = f"\n{escape(reason_text)}"
            conditions = _normalise_condition_entries(entry.get("conditions"))
            if conditions:
                condition_labels = [
                    _format_control_decision_condition(condition, translate)
                    for condition in conditions
                ]
                conditions_text = escape(", ".join(condition_labels))
                conditions_line = translate(
                    "control_decisions",
                    "conditions_line",
                    default="Conditions: {conditions}",
                    conditions=conditions_text,
                )
            else:
                conditions_line = translate(
                    "control_decisions",
                    "conditions_none",
                    default="None",
                )
            changes_text = escape(
                _format_decision_changes(
                    entry.get("resource_changes", {}),
                    entry.get("global_changes", {}),
                    _normalise_country_resource_changes(
                        entry.get("country_resource_changes")
                    ),
                    emoji_map,
                    translate,
                )
            )
            lines.append(
                f"{status_icon} <b>#{number}</b> {name}\n{description}{reason_line}\n{conditions_line}\n<code>{changes_text}</code>"
            )

    header = translate(
        "control_decisions",
        "player_header",
        default="Control decisions for <b>{country}</b> (move {move}).",
        country=escape(country_name),
        move=current_move,
    )
    legend = translate(
        "control_decisions",
        "control_decisions",
        default=(
            "⚪️ - decision available\n"
            "🔴 - decision unavailable (already used/conditions not met)\n"
            "🟡 - contact admins\n"
            "🟢 - control decision selected (will be executed at the end of the move)"
        ),
    )
    text = header + "\n\n" + "\n\n".join(lines) + "\n\n" + legend
    keyboard = control_decision_player_keyboard(
        decisions_with_status,
        selected_number,
        translate=translate,
        page=current_page,
        total_pages=total_pages,
    )
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _select_country_decision(
    query, number_token: str, context, config: BotConfig, db: Database, page: int = 0
) -> None:
    translate = _get_translator(context, query.from_user.id)
    snapshot = db.snapshot()
    country_name = player_country(snapshot, query.from_user.id)
    if not country_name:
        await query.answer(
            translate(
                "errors",
                "no_country_assignment",
                default="You are not assigned to any country yet.",
            ),
            show_alert=True,
        )
        await show_country_view(query, context, config, db)
        return

    try:
        number = int(number_token)
    except (TypeError, ValueError):
        await query.answer(
            translate(
                "control_decisions",
                "invalid_selection",
                default="Invalid decision selection.",
            ),
            show_alert=True,
        )
        return

    decision = next(
        (
            entry
            for entry in db.list_control_decisions(country_name)
            if int(entry.get("number", -1)) == number
        ),
        None,
    )
    if decision:
        local_failed, _ = _control_decision_condition_failures(
            decision, snapshot, country_name
        )
        if local_failed:
            await query.answer(
                translate(
                    "control_decisions",
                    "conditions_not_met",
                    default="This decision is not available right now.",
                ),
                show_alert=True,
            )
            await _show_country_decisions(query, context, config, db, page=page)
            return
        resource_failed = _control_decision_projection_has_negative(
            snapshot, country_name, decision
        )
        if resource_failed:
            await query.answer(
                translate(
                    "control_decisions",
                    "conditions_not_met",
                    default="This decision is not available right now.",
                ),
                show_alert=True,
            )
            await _show_country_decisions(query, context, config, db, page=page)
            return
    if decision:
        history_entry = snapshot.get("control_decision_history", {}).get(country_name, {})
        usage_counts = _control_decision_usage_counts(history_entry)
        if decision.get("enabled", True) is False:
            await query.answer(
                translate(
                    "control_decisions",
                    "decision_disabled",
                    default="This decision is currently disabled.",
                ),
                show_alert=True,
            )
            await _show_country_decisions(query, context, config, db, page=page)
            return
        remaining = _control_decision_uses_remaining(decision, usage_counts)
        if remaining is not None and remaining <= 0:
            await query.answer(
                translate(
                    "control_decisions",
                    "max_uses_reached",
                    default="This decision has no remaining uses.",
                ),
                show_alert=True,
            )
            await _show_country_decisions(query, context, config, db, page=page)
            return

    current_move = _current_move_number(snapshot)
    selection = snapshot.get("control_decision_choices", {}).get(country_name)
    selected_move = None
    selected_number = None
    if selection:
        try:
            selected_move = int(selection.get("move", 0))
        except (TypeError, ValueError):
            selected_move = None
        try:
            selected_number = int(selection.get("number"))
        except (TypeError, ValueError):
            selected_number = None
    if selected_move == current_move and selected_number == number:
        db.clear_control_decision_choice(country_name)
        await query.answer(
            translate(
                "control_decisions",
                "selection_cleared",
                default="Decision cleared for the current move.",
            )
        )
        await _show_country_decisions(query, context, config, db, page=page)
        return
    result = db.set_control_decision_choice(country_name, number, current_move)
    if result is ControlDecisionChoiceResult.ALREADY_USED:
        await query.answer(
            translate(
                "control_decisions",
                "already_activated",
                default="This decision was already activated.",
            ),
            show_alert=True,
        )
    elif result is ControlDecisionChoiceResult.NOT_FOUND:
        await query.answer(
            translate(
                "control_decisions",
                "selection_failed",
                default="Unable to select this decision.",
            ),
            show_alert=True,
        )
    else:
        await query.answer(
            translate(
                "control_decisions",
                "selection_saved",
                default="Decision saved for the current move.",
            )
        )
    await _show_country_decisions(query, context, config, db, page=page)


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

        summary_text = trade.summary(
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


def _format_timestamp(timestamp: Optional[float]) -> str:
    if timestamp is None:
        return ""
    try:
        dt = datetime.fromtimestamp(float(timestamp), tz=timezone.utc)
    except (TypeError, ValueError, OSError):  # pragma: no cover - defensive
        return ""
    return dt.strftime("%Y-%m-%d %H:%M UTC")


def _format_war_lines(
    wars: Iterable[Dict[str, Any]],
    country_name: str,
    translator: Optional[Translator] = None,
    *,
    country_flags: Optional[Dict[str, str]] = None,
) -> List[str]:
    lines: List[str] = []
    for entry in wars:
        countries = entry.get("countries", [])
        if country_name not in countries or len(countries) != 2:
            continue
        opponent = countries[0] if countries[1] == country_name else countries[1]
        opponent_flag = country_flags.get(opponent, "🏳️") if country_flags else "🏳️"
        opponent_label = f"{opponent_flag} {opponent}".strip()
        started_at = _format_timestamp(entry.get("started_at"))
        ended_at = _format_timestamp(entry.get("ended_at"))
        status = (
            translator("wars", "status_active", default="Active")
            if translator
            else "Active"
        )
        if ended_at:
            status = translator("wars", "status_ended", default="Ended") if translator else "Ended"
        start_text = (
            translator("wars", "started", default="started {date}", date=started_at)
            if translator and started_at
            else (f"started {started_at}" if started_at else "")
        )
        end_reason = entry.get("end_reason")
        end_reason_text = (
            translator("wars", "end_reason", default="Reason: {reason}", reason=end_reason)
            if translator and end_reason
            else (f"Reason: {end_reason}" if end_reason else "")
        )
        if ended_at:
            end_text = translator(
                "wars",
                "ended",
                default="ended {date}",
                date=ended_at,
            ) if translator and ended_at else f"ended {ended_at}" if ended_at else ""
            meta = ", ".join([part for part in (start_text, end_text, end_reason_text) if part])
            lines.append(f"🕊️ vs {opponent_label} ({status}{f', {meta}' if meta else ''})")
        else:
            meta = start_text or ""
            lines.append(f"⚔️ vs {opponent_label} ({status}{f', {meta}' if meta else ''})")
    return lines


def _format_war_status_lines(
    wars: Iterable[Dict[str, Any]],
    countries: Dict[str, Any],
    translator: Optional[Translator] = None,
) -> List[str]:
    flags = {
        name: info.get("flag", "🏳️")
        for name, info in countries.items()
        if isinstance(info, dict)
    }
    lines: List[str] = []
    for country_name in sorted(countries.keys()):
        war_lines = _format_war_lines(
            wars, country_name, translator, country_flags=flags
        )
        if not war_lines:
            continue
        country_label = f"{flags.get(country_name, '🏳️')} {country_name}".strip()
        lines.extend(f"{country_label} {line}" for line in war_lines)
    return lines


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
        trade_type=(draft.get("type") or "silent").lower(),
    )

    record = trade_to_record(trade)
    db.upsert_trade(trade_id, record)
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
                summary_text = trade.summary(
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
            summary_text = trade.summary(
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
            summary_text = trade.summary(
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
    snapshot = db.snapshot()
    trade_record = snapshot.get("trades", {}).get(trade_id)
    if not trade_record:
        return
    trade = trade_from_record(trade_record)
    if trade.is_fully_signed():
        return

    db.delete_trade(trade_id)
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
            summary_text = trade.summary(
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
                    trade.summary(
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

    current_state = trade.signatures[country].get(user_id, False)
    trade.mark_signature(user_id, country, not current_state)
    db.upsert_trade(trade.trade_id, trade_to_record(trade))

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
                text=trade.summary(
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
    snapshot = db.snapshot()
    from_country = snapshot["countries"].get(trade.from_country)
    to_country = snapshot["countries"].get(trade.to_country)
    if not from_country or not to_country:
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
        db.delete_trade(trade.trade_id)
        return

    if not trade.offer_from and not trade.offer_to:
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
        db.delete_trade(trade.trade_id)
        return

    def has_enough(country: Dict[str, Dict[str, int]], offer: Dict[str, int]) -> bool:
        for resource, amount in offer.items():
            if country["resources"].get(resource, 0) < amount:
                return False
        return True

    if not has_enough(from_country, trade.offer_from) or not has_enough(to_country, trade.offer_to):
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
        db.delete_trade(trade.trade_id)
        return

    resources_of_interest = set(trade.offer_from.keys()) | set(trade.offer_to.keys())
    before_states: Dict[str, Dict[str, int]] = {}
    for country_name, info in (
        (trade.from_country, from_country),
        (trade.to_country, to_country),
    ):
        resources = info.get("resources", {}) if info else {}
        before_states[country_name] = {
            key: int(resources.get(key, 0)) for key in resources_of_interest
        }

    def mutator(data: Dict[str, Dict]) -> None:
        fc = data["countries"][trade.from_country]
        tc = data["countries"][trade.to_country]
        for resource, amount in trade.offer_from.items():
            fc["resources"][resource] = fc["resources"].get(resource, 0) - amount
            tc["resources"][resource] = tc["resources"].get(resource, 0) + amount
        for resource, amount in trade.offer_to.items():
            tc["resources"][resource] = tc["resources"].get(resource, 0) - amount
            fc["resources"][resource] = fc["resources"].get(resource, 0) + amount

    war_end_info: Optional[Dict[str, Any]] = None
    with db.batch_update():
        db.update(mutator)

        # Enforce caps
        snapshot = db.snapshot()
        caps = _runtime_resource_caps(context, config, db)
        for country_name in (trade.from_country, trade.to_country):
            country_record = snapshot["countries"].get(country_name)
            if not country_record:
                continue
            country_obj = build_country(country_record)
            if caps:
                enforce_caps(country_obj, caps)
            db.update(
                lambda data, country=country_name, resources=country_obj.resources: data["countries"][country]["resources"].update(
                    resources
                )
            )

        post_caps_snapshot = db.snapshot()
        after_states: Dict[str, Dict[str, int]] = {}
        for country_name in (trade.from_country, trade.to_country):
            info = post_caps_snapshot.get("countries", {}).get(country_name, {})
            resources = info.get("resources", {}) if isinstance(info, dict) else {}
            after_states[country_name] = {
                key: int(resources.get(key, 0)) for key in resources_of_interest
            }

        if trade.trade_type == "peace":
            choices = snapshot.get("control_decision_choices", {})
            end_markers = {
                country: meta
                for country, meta in choices.items()
                if country in {trade.from_country, trade.to_country}
            }
            war_end_info = db.end_war(
                trade.from_country,
                trade.to_country,
                end_decisions=end_markers,
                reason="peace_deal",
                metadata={"trade_id": trade.trade_id},
                defer_sync=True,
            )

        if trade.trade_type == "standard":
            trade_record = trade_to_record(trade)

            def mutator(data: Dict[str, Dict]) -> None:
                settings = data.setdefault("settings", {})
                pending = settings.get("pending_trade_broadcasts", [])
                if not isinstance(pending, list):
                    pending = []
                pending.append(trade_record)
                settings["pending_trade_broadcasts"] = pending
                data["trades"].pop(trade.trade_id, None)

            db.update(mutator)
        else:
            db.delete_trade(trade.trade_id)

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
        default_message = (
            "Peace deal executed; war concluded."
            if war_end_info
            else "Peace deal executed."
        )
        await notify_trade_state(
            context,
            trade,
            "executed_peace",
            default=default_message,
        )
        return
    await notify_trade_state(
        context,
        trade,
        "executed_success",
        default="Trade executed successfully!",
    )


async def handle_text_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return

    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    message = update.message
    state = context.user_data.get("admin_state", {})
    awaiting = context.user_data.get("awaiting_input")
    user_id = update.effective_user.id
    translate_user = _get_translator(context, user_id)

    if awaiting and awaiting.get("flow") == "country_deal_purchase":
        text_value = _message_text_with_entities(message).strip()
        try:
            quantity = int(text_value)
        except ValueError:
            await message.reply_text(
                translate_user(
                    "country_deals",
                    "quantity_invalid",
                    default="Please enter a positive integer amount.",
                )
            )
            return
        if quantity <= 0:
            await message.reply_text(
                translate_user(
                    "country_deals",
                    "quantity_invalid",
                    default="Please enter a positive integer amount.",
                )
            )
            return
        purchase_state = context.user_data.get("deal_purchase", {})
        deal_id = purchase_state.get("deal_id")
        country_name = purchase_state.get("country")
        _clear_awaiting_input(context)
        context.user_data.pop("deal_purchase", None)
        if not deal_id or not country_name:
            await message.reply_text(
                translate_user(
                    "country_deals",
                    "deal_missing_alert",
                    default="Deal not available.",
                )
            )
            return
        await _process_country_deal_purchase(
            context,
            db,
            deal_id=deal_id,
            country_name=country_name,
            quantity=quantity,
            config=config,
            message=message,
        )
        return

    if awaiting and awaiting.get("flow") in {"admin", "sysadmin"}:
        flow = awaiting.get("flow")
        state_key = awaiting.get("state_key") or (
            "sysadmin_state" if flow == "sysadmin" else "admin_state"
        )
        translator_factory = (
            _admin_translator if flow == "admin" else _sysadmin_translator
        )
        panel_state = _panel_state(context, state_key)
        panel_translate = translator_factory(context, user_id)
        panel_state["translator"] = panel_translate
        if flow == "admin" and not is_admin(update.effective_user.id, config, db):
            await message.reply_text(
                panel_translate(
                    "errors",
                    "not_admin",
                    default="You are not an administrator.",
                )
            )
            _clear_admin_state(context)
            _clear_awaiting_input(context)
            return
        if flow == "sysadmin" and not is_sysadmin(update.effective_user.id, config, db):
            await message.reply_text(
                panel_translate(
                    "errors",
                    "not_admin",
                    default="You are not an administrator.",
                )
            )
            _clear_sysadmin_state(context)
            _clear_awaiting_input(context)
            return

        text_value = _message_text_with_entities(message).strip()
        input_type = awaiting.get("input_type", "string")
        parsed_value = text_value
        error_prompt = awaiting.get("error_message")

        if input_type == "int":
            try:
                parsed_value = int(text_value)
            except ValueError:
                await message.reply_text(
                    error_prompt
                    or panel_translate(
                        "validation",
                        "invalid_integer",
                        default="Please provide a valid integer.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
        elif input_type == "float":
            try:
                parsed_value = float(text_value.replace(",", "."))
            except ValueError:
                await message.reply_text(
                    error_prompt
                    or panel_translate(
                        "validation",
                        "invalid_number",
                        default="Please provide a valid number.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
        else:
            if not text_value:
                await message.reply_text(
                    error_prompt
                    or panel_translate(
                        "validation",
                        "value_required",
                        default="Value cannot be empty.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return

        handler = awaiting.get("handler")
        if handler == "resource_adjust":
            if input_type == "string":
                await _apply_resource_adjustment(context, config, db, text_value, message)
            else:
                await _apply_resource_adjustment(context, config, db, int(parsed_value), message)
            return
        if handler == "resource_caps_add":
            await _apply_resource_cap_add(context, config, db, text_value, message)
            return
        if handler == "resource_caps_set_min":
            await _apply_resource_cap_bound(context, config, db, int(parsed_value), "min", message)
            return
        if handler == "resource_caps_set_max":
            await _apply_resource_cap_bound(context, config, db, int(parsed_value), "max", message)
            return
        if handler == "resource_caps_ratio_add":
            await _apply_resource_cap_ratio_add(context, config, db, text_value, message)
            return
        if handler == "resource_caps_ratio_update":
            await _apply_resource_cap_ratio_update(context, config, db, float(parsed_value), message)
            return
        if handler == "modifier_value":
            await _apply_modifier_update(context, config, db, float(parsed_value), message)
            return
        if handler == "rule_modifier":
            await _apply_rule_modifier_update(context, config, db, float(parsed_value), message)
            return
        if handler == "passive_effect_update":
            await _apply_passive_effect_update(
                context,
                config,
                db,
                parsed_value,
                raw_text=text_value,
                user_message=message,
            )
            return
        if handler == "modifier_key":
            modifier_key = text_value.strip()
            if not modifier_key:
                await message.reply_text(
                    panel_translate(
                        "validation",
                        "modifier_key_required",
                        default="Please provide a modifier key.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
            modifier_key = _canonical_modifier_key(modifier_key)
            panel_state["modifier"] = modifier_key
            panel_state["stage"] = "value"
            country = panel_state.get("country")
            snapshot = db.snapshot()
            current_value = _modifier_value(
                snapshot.get("countries", {})
                .get(country or "", {})
                .get("modifiers", {}),
                modifier_key,
                config.default_modifiers.dict(),
            )
            header = (
                f"Set the value for <b>{modifier_key}</b> in <b>{country}</b> (current: {current_value})."
                if country
                else f"Set the value for <b>{modifier_key}</b>."
            )
            panel_state["input_header"] = header
            panel_state["input_back_callback"] = "admin:modifiers:modifier:back"
            panel_state["input_cancel_callback"] = "admin:panel:back"
            _set_awaiting_input(
                context,
                {
                    "flow": flow,
                    "handler": "modifier_value",
                    "input_type": "float",
                },
            )
            await _display_input_prompt(context, panel_state, header)
            return
        if handler == "extra_resources":
            await _apply_extra_resources(context, config, db, text_value, message)
            return
        if handler == "disabled_resources":
            await _apply_disabled_resources(context, config, db, text_value, message)
            return
        if handler == "deal_label":
            await _apply_deal_label(context, db, text_value, message)
            return
        if handler == "deal_resource":
            await _apply_deal_resource(context, db, text_value, message)
            return
        if handler == "deal_price":
            await _apply_deal_price(context, db, int(parsed_value), message)
            return
        if handler == "deal_max":
            await _apply_deal_max(context, db, int(parsed_value), message)
            return
        if handler == "control_decision_name":
            await _apply_control_decision_name(context, db, text_value, message)
            return
        if handler == "control_decision_description":
            await _apply_control_decision_description(context, db, text_value, message)
            return
        if handler == "control_decision_changes":
            await _apply_control_decision_changes(context, db, text_value, message)
            return
        if handler == "control_decision_change_value":
            await _apply_control_decision_change_value(context, db, int(parsed_value), message)
            return
        if handler == "control_decision_conditions":
            await _apply_control_decision_conditions(context, db, text_value, message)
            return
        if handler == "control_decision_uses":
            await _apply_control_decision_uses(context, db, int(parsed_value), message)
            return
        if handler == "assign_role_manual":
            role = panel_state.get("role")
            if not role:
                await message.reply_text(
                    panel_translate(
                        "errors", "not_admin", default="Selection expired."
                    )
                )
                _clear_sysadmin_state(context)
                _clear_awaiting_input(context)
                return
            try:
                target_id = int(parsed_value)
            except Exception:
                await message.reply_text(
                    panel_translate(
                        "validation",
                        "invalid_integer",
                        default="Please provide a valid integer.",
                    )
                )
                await _display_input_prompt(
                    context,
                    panel_state,
                    panel_state.get("input_header", "Enter a value"),
                )
                return
            _, result = await _update_role_membership(
                context, config, db, role, target_id, actor_user=message.from_user
            )
            await message.reply_text(result)
            _clear_awaiting_input(context)
            await _render_role_assignment(
                context,
                panel_translate,
                panel_state,
                config,
                db,
                role,
            )
            return
        if handler == "global_variable_name":
            await _handle_global_variable_name_input(context, db, text_value, message)
            return
        if handler == "global_variable_value":
            await _apply_global_variable_value(context, db, text_value, message)
            return
        if handler == "locale_override_name":
            await _apply_locale_override_name(context, db, text_value, message)
            return
        if handler == "add_player_manual":
            await _apply_player_assignment(context, config, db, int(parsed_value), message)
            return
        if handler == "add_admin_manual":
            await _apply_admin_promotion(
                context,
                config,
                db,
                int(parsed_value),
                message=message,
                toggle=True,
            )
            return
        if handler == "registration_password":
            await _apply_registration_password(
                context,
                config,
                db,
                text_value,
                message=message,
                state_key=state_key,
                translator_factory=translator_factory,
            )
            return
        if handler == "announcement":
            await _apply_sysadmin_announcement(
                context,
                db,
                text_value,
                panel_translate,
                state_key=state_key,
                message=message,
            )
            return
        if handler == "edit_texts_value":
            await _apply_edit_text_update(context, db, text_value, message)
            return
        if handler == "edit_texts_add_category":
            await _apply_edit_text_add_category(context, db, text_value, message)
            return
        if handler == "edit_texts_add_key":
            await _apply_edit_text_add_key(context, db, text_value, message)
            return
        if handler == "edit_texts_add_value":
            await _apply_edit_text_add_value(context, db, text_value, message)
            return
        if handler == "national_goal":
            await _apply_national_goal(context, db, text_value, message)
            return
        if handler == "country_description":
            await _apply_country_description(context, db, text_value, message)
            return
        _clear_awaiting_input(context)
        return

    if (
        state.get("flow") == "create_country"
        and state.get("custom_stage") in {"name", "flag"}
        and is_admin(update.effective_user.id, config, db)
    ):
        translate = state.get("translator") or _get_translator(
            context, update.effective_user.id if update and update.effective_user else None
        )
        state["translator"] = translate
        await _handle_custom_country_input(update, context, state, translate, config, db)
        return

    if "awaiting_amount" in context.user_data:
        await handle_trade_amount_input(update, context)
        return

    await update.message.reply_text(
        translate_user(
            "guidance",
            "use_menu_buttons",
            default="Use the menu buttons to interact with the bot.",
        )
    )


async def handle_document_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_user is None or update.message is None:
        return
    message = update.message
    document = message.document
    if document is None:
        return
    awaiting = context.user_data.get("awaiting_input")
    if not awaiting or awaiting.get("handler") != "database_upload":
        return
    config: BotConfig = context.application.bot_data["config"]
    db: Database = context.application.bot_data["db"]
    translate = _sysadmin_translator(context, update.effective_user.id)
    state = _sysadmin_state(context)
    state["translator"] = translate
    if not is_sysadmin(update.effective_user.id, config, db):
        await message.reply_text(
            translate("admin_panel", "not_admin", default="You are not an administrator.")
        )
        _clear_sysadmin_state(context)
        return
    if state.get("flow") != "database_upload":
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_expired",
                default="Database upload session expired. Please reopen the SysAdmin panel.",
            )
        )
        _clear_sysadmin_state(context)
        return
    try:
        file = await context.bot.get_file(document.file_id)
        payload_bytes = await file.download_as_bytearray()
        payload_text = payload_bytes.decode("utf-8")
        snapshot = json.loads(payload_text)
        if not isinstance(snapshot, dict):
            raise ValueError("Snapshot must be a JSON object")
    except json.JSONDecodeError:
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_invalid",
                default="The uploaded file does not contain valid JSON.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    except ValueError:
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_invalid",
                default="The uploaded file does not contain valid JSON.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    except Exception:
        logger.exception("Failed to parse uploaded database snapshot", exc_info=True)
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_failed",
                default="Unable to process the uploaded database file. Please try again.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    try:
        db.replace_data(snapshot)
        _refresh_application_cache(context, config, db)
    except Exception:
        logger.exception("Failed to replace database from uploaded snapshot", exc_info=True)
        await message.reply_text(
            translate(
                "sysadmin_panel",
                "database_upload_failed",
                default="Unable to process the uploaded database file. Please try again.",
            )
        )
        await _render_sysadmin_database_upload_prompt(context, translate, state)
        return
    confirmation = translate(
        "sysadmin_panel",
        "database_upload_success",
        default="Database upload applied successfully.",
    )
    _clear_sysadmin_state(context)
    await message.reply_text(
        confirmation,
        reply_markup=_sysadmin_panel_markup(db, translate),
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
    state["edit_texts_context"] = resolved_context
    heading = translate(
        "edit_texts",
        "detail_heading",
        default="Edit text entry",
    )
    lines = [
        f"<b>{escape(heading)}</b>",
        translate(
            "edit_texts",
            "detail_context",
            default="Context: <code>{text_context}</code>",
            text_context=escape(resolved_context),
        ),
        translate(
            "edit_texts",
            "detail_key",
            default="Key: <code>{text_key}</code>",
            text_key=escape(key),
        ),
        translate(
            "edit_texts",
            "detail_current",
            default="Current value:",
        ),
        f"<pre>{escape(current_value or '')}</pre>",
    ]
    if override_value is not None and base_value != override_value:
        lines.extend(
            [
                translate(
                    "edit_texts",
                    "detail_default",
                    default="Default value:",
                ),
                f"<pre>{escape(base_value or '')}</pre>",
            ]
        )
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
                    callback_data="admin:edit_texts:edit",
                )
            ],
            [
                InlineKeyboardButton(
                    text=translate(
                        "edit_texts",
                        "remove_override",
                        default="🗑️ Remove override",
                    ),
                    callback_data="admin:edit_texts:remove",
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
    state["translator"] = translate
    state["flow"] = "edit_texts"
    state["edit_texts_language"] = _edit_texts_language(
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
        _, _, current_value, resolved_context = _edit_texts_current_value(
            translations,
            overrides,
            category,
            key,
            context=resolved_context,
        )
        state["edit_texts_context"] = resolved_context
        header = translate(
            "edit_texts",
            "prompt",
            default="Send the new value for <b>{text_context}.{text_key}</b>:",
            text_context=escape(resolved_context),
            text_key=escape(key),
        )
        if current_value:
            preview = translate(
                "edit_texts",
                "prompt_preview",
                default="Current value:\n<pre>{value}</pre>",
                value=escape(current_value),
            )
            header = f"{header}\n\n{preview}"
        state.update(
            {
                "input_header": header,
                "input_back_callback": "admin:edit_texts",
                "input_cancel_callback": "admin:edit_texts",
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
                "input_cancel_callback": "admin:edit_texts",
            }
        )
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
        removed = db.remove_locale_override(language, resolved_context, key)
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


async def _render_sysadmin_panel(query, translate: Translator, db: Database) -> None:
    await query.edit_message_text(
        translate("sysadmin_panel", "heading", default="SysAdmin panel"),
        reply_markup=_sysadmin_panel_markup(db, translate),
        parse_mode=ParseMode.HTML,
    )


def _database_reset_payload(snapshot: Dict[str, Any]) -> Dict[str, Any]:
    payload = deepcopy(DEFAULT_DB)
    preserve_keys = (
        "admins",
        "sysadmins",
        "settings",
        "locale_overrides",
        "text_overrides",
        "tradable_resources",
    )
    for key in preserve_keys:
        value = snapshot.get(key)
        if value is not None:
            payload[key] = deepcopy(value)
    return payload


async def _sysadmin_confirm_database_delete(query, translate: Translator) -> None:
    prompt = translate(
        "sysadmin_panel",
        "database_delete_confirm",
        default=(
            "⚠️ This will delete all game data. A backup will be sent before deletion. "
            "Continue?"
        ),
    )
    confirm_label = translate(
        "sysadmin_panel",
        "database_delete_action",
        default="🗑️ Delete database",
    )
    cancel_label = translate("general", "cancel", default="❌ Cancel")
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=confirm_label,
                    callback_data="sysadmin:database_delete:confirm",
                )
            ],
            [
                InlineKeyboardButton(
                    text=cancel_label,
                    callback_data="sysadmin:panel",
                )
            ],
        ]
    )
    await query.edit_message_text(
        prompt,
        reply_markup=keyboard,
        parse_mode=ParseMode.HTML,
    )


async def _sysadmin_delete_database(
    query, context, config: BotConfig, db: Database, translate: Translator
) -> None:
    chat_id = query.message.chat_id if query.message else query.from_user.id
    caption = translate(
        "sysadmin_panel",
        "database_delete_backup_caption",
        default="Database backup before deletion.",
    )
    try:
        await context.bot.send_document(
            chat_id=chat_id,
            document=_database_snapshot_document(db),
            caption=caption,
        )
    except TelegramError:
        logger.exception("Failed to send database backup before deletion", exc_info=True)
    except Exception:
        logger.exception("Unexpected error sending database backup", exc_info=True)

    snapshot = db.snapshot()
    payload = _database_reset_payload(snapshot)
    db.replace_data(payload)
    _refresh_application_cache(context, config, db)
    _clear_sysadmin_state(context)
    confirmation = translate(
        "sysadmin_panel",
        "database_delete_success",
        default="Database reset complete. Game data cleared.",
    )
    await query.edit_message_text(
        confirmation,
        reply_markup=_sysadmin_panel_markup(db, translate),
    )


async def _broadcast_message(
    context, recipients: Iterable[int], text: str, *, label: str
) -> int:
    sent = 0
    for chat_id in set(recipients):
        try:
            await context.bot.send_message(chat_id=chat_id, text=text)
            sent += 1
        except Exception:
            logger.exception("Failed to send %s", label, exc_info=True)
    return sent


async def _broadcast_to_all_players(
    context,
    db: Database,
    send_fn: Callable[[int], Awaitable[None]],
    *,
    label: str,
) -> int:
    recipients = set(_all_player_ids(db))
    if not recipients:
        return 0
    sent = 0
    for player_id in recipients:
        try:
            await send_fn(player_id)
            sent += 1
        except Exception as exc:  # pragma: no cover - best effort broadcast
            logger.warning(
                "Failed to broadcast %s to player %s: %s",
                label,
                player_id,
                exc,
            )
    return sent


async def _alert_sysadmins(context, message: str, *, label: str = "sysadmin alert") -> None:
    config: BotConfig | None = context.application.bot_data.get("config")
    sysadmins: Iterable[int] = getattr(config, "sysadmins", []) if config else []
    recipients: List[int] = []
    for candidate in sysadmins:
        try:
            recipients.append(int(candidate))
        except Exception:
            continue
    if not recipients:
        return
    await _broadcast_message(context, recipients, message, label=label)


SYSADMIN_ANNOUNCEMENT_ROLES: list[tuple[str, str]] = [
    ("players", "Players"),
    ("admins", "Admins"),
    ("sysadmins", "SysAdmins"),
]

SYSADMIN_ANNOUNCEMENT_DEFAULT_ROLES = {"players"}


def _sysadmin_selected_roles(state: Mapping[str, Any]) -> set[str]:
    roles = state.get("announcement_roles")
    valid_roles = {role for role, _ in SYSADMIN_ANNOUNCEMENT_ROLES}
    if roles is None:
        return set(SYSADMIN_ANNOUNCEMENT_DEFAULT_ROLES)
    if isinstance(roles, (list, set, tuple)):
        selected = {r for r in roles if r in valid_roles}
    elif isinstance(roles, str):
        selected = {roles} if roles in valid_roles else set()
    else:
        selected = set()
    return selected


def _sysadmin_announcement_recipients(
    state: Mapping[str, Any], config: BotConfig | None, db: Database
) -> set[int]:
    selected_roles = _sysadmin_selected_roles(state)
    recipients: set[int] = set()
    if "players" in selected_roles:
        recipients.update(_all_player_ids(db))
    if "admins" in selected_roles:
        recipients.update(_admin_recipient_ids(config, db))
    if "sysadmins" in selected_roles:
        try:
            recipients.update(int(s) for s in getattr(config, "sysadmins", []) or [])
        except Exception:
            pass
    return recipients


async def _broadcast_sysadmin_announcement(
    context, recipients: Iterable[int], text: str
) -> int:
    return await _broadcast_message(
        context, recipients, text, label="sysadmin announcement"
    )


async def _apply_sysadmin_announcement(
    context,
    db: Database,
    announcement_text: str,
    translate: Translator,
    *,
    state_key: str = "sysadmin_state",
    message=None,
) -> None:
    state = _announcement_state(context, state_key)
    config: BotConfig | None = None
    if context.application:
        config_candidate = context.application.bot_data.get("config")
        if isinstance(config_candidate, BotConfig):
            config = config_candidate
    cleaned = announcement_text.strip()
    if not cleaned:
        if message is not None:
            await message.reply_text(
                translate("validation", "value_required", default="Value cannot be empty.")
            )
        roles_summary = _sysadmin_announcement_role_summary(
            translate, _sysadmin_selected_roles(state)
        )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "sysadmin_panel",
                    "announcement_prompt",
                    default="Enter an announcement to send to: {roles}.",
                    roles=roles_summary,
                ),
            ),
        )
        return

    recipients = _sysadmin_announcement_recipients(state, config, db)
    if not recipients:
        warning = translate(
            "sysadmin_panel",
            "announcement_no_recipients",
            default="No recipients match the selected roles. Update the selection and try again.",
        )
        if message is not None:
            await message.reply_text(warning)
        else:
            message_context = state.get("message_context")
            if message_context:
                await context.bot.edit_message_text(warning, **message_context)
        _clear_awaiting_input(context)
        return

    header = translate(
        "sysadmin_panel",
        "announcement_header",
        default="📢 Announcement",
    )
    payload = f"{header}\n\n{cleaned}"
    sent = await _broadcast_sysadmin_announcement(context, recipients, payload)
    message_context = state.get("message_context")
    _clear_awaiting_input(context)
    _clear_announcement_state(context, state_key)
    confirmation = translate(
        "sysadmin_panel",
        "announcement_sent",
        default="Announcement sent to {count} users.",
        count=sent,
    )
    if message is not None:
        await message.reply_text(confirmation)
        return
    if message_context:
        await context.bot.edit_message_text(confirmation, **message_context)


async def _sysadmin_announcement(
    query,
    context,
    translate: Translator,
    *,
    prefix: str = "sysadmin",
    state_key: str = "sysadmin_state",
    back_callback: str = "sysadmin:panel",
) -> None:
    state = _announcement_state(context, state_key)
    state["translator"] = translate
    _store_message_context(state, query)
    await _render_sysadmin_announcement_selector(
        context,
        translate,
        state,
        query=query,
        prefix=prefix,
        back_callback=back_callback,
    )


def _sysadmin_announcement_role_label(role: str, translate: Translator) -> str:
    default_label = next(
        (label for key, label in SYSADMIN_ANNOUNCEMENT_ROLES if key == role), role
    )
    return translate(
        "sysadmin_panel",
        f"announcement_role_{role}",
        default=default_label,
    )


def _sysadmin_announcement_roles_keyboard(
    translate: Translator,
    selected_roles: set[str],
    *,
    prefix: str = "sysadmin",
    back_callback: str = "sysadmin:panel",
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    for role, _ in SYSADMIN_ANNOUNCEMENT_ROLES:
        selected = role in selected_roles
        label = _sysadmin_announcement_role_label(role, translate)
        indicator = "✅" if selected else "⬜️"
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{indicator} {label}",
                    callback_data=f"{prefix}:announcement:role:{role}",
                )
            ]
        )

    compose_label = translate(
        "sysadmin_panel",
        "announcement_compose",
        default="✏️ Compose announcement",
    )
    back_label = translate("general", "back", default="⬅️ Back")
    rows.append(
        [InlineKeyboardButton(text=compose_label, callback_data=f"{prefix}:announcement:compose")]
    )
    rows.append([InlineKeyboardButton(text=back_label, callback_data=back_callback)])
    return InlineKeyboardMarkup(rows)


def _sysadmin_announcement_role_summary(
    translate: Translator, selected_roles: set[str]
) -> str:
    labels = [
        _sysadmin_announcement_role_label(role, translate)
        for role, _ in SYSADMIN_ANNOUNCEMENT_ROLES
        if role in selected_roles
    ]
    return ", ".join(labels) if labels else translate("general", "none", default="None")


async def _render_sysadmin_announcement_selector(
    context,
    translate: Translator,
    state: Dict,
    *,
    query=None,
    prefix: str = "sysadmin",
    back_callback: str = "sysadmin:panel",
) -> None:
    selected_roles = _sysadmin_selected_roles(state)
    state["announcement_roles"] = list(selected_roles)
    prompt = translate(
        "sysadmin_panel",
        "announcement_recipient_prompt",
        default="Choose which roles should receive the announcement.",
    )
    summary = translate(
        "sysadmin_panel",
        "announcement_recipient_summary",
        default="Currently selected: {roles}.",
        roles=_sysadmin_announcement_role_summary(translate, selected_roles),
    )
    text = f"{prompt}\n\n{summary}" if summary else prompt
    markup = _sysadmin_announcement_roles_keyboard(
        translate, selected_roles, prefix=prefix, back_callback=back_callback
    )
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


async def _sysadmin_toggle_announcement_role(
    query,
    context,
    translate: Translator,
    role: str,
    *,
    prefix: str = "sysadmin",
    state_key: str = "sysadmin_state",
    back_callback: str = "sysadmin:panel",
) -> None:
    state = _announcement_state(context, state_key)
    selected_roles = _sysadmin_selected_roles(state)
    if role not in {name for name, _ in SYSADMIN_ANNOUNCEMENT_ROLES}:
        await query.answer()
        return
    if role in selected_roles:
        selected_roles.remove(role)
    else:
        selected_roles.add(role)
    state["announcement_roles"] = list(selected_roles)
    if not selected_roles:
        await query.answer(
            translate(
                "sysadmin_panel",
                "announcement_no_roles_selected",
                default="No roles selected. Announcements will not be sent until a role is chosen.",
            ),
            show_alert=True,
        )
    else:
        await query.answer()
    await _render_sysadmin_announcement_selector(
        context,
        translate,
        state,
        query=query,
        prefix=prefix,
        back_callback=back_callback,
    )


async def _sysadmin_prompt_announcement_input(
    query,
    context,
    translate: Translator,
    *,
    prefix: str = "sysadmin",
    state_key: str = "sysadmin_state",
    back_callback: str = "sysadmin:panel",
) -> None:
    state = _announcement_state(context, state_key)
    selected_roles = _sysadmin_selected_roles(state)
    if not selected_roles:
        await query.answer(
            translate(
                "sysadmin_panel",
                "announcement_no_roles_selected",
                default="No roles selected. Please choose at least one audience.",
            ),
            show_alert=True,
        )
        await _render_sysadmin_announcement_selector(
            context,
            translate,
            state,
            query=query,
            prefix=prefix,
            back_callback=back_callback,
        )
        return
    roles_summary = _sysadmin_announcement_role_summary(translate, selected_roles)
    header = translate(
        "sysadmin_panel",
        "announcement_prompt",
        default="Enter an announcement to send to: {roles}.",
        roles=roles_summary,
    )
    state.update(
        {
            "flow": f"{prefix}_announcement",
            "input_header": header,
            "input_back_callback": f"{prefix}:announcement",
            "input_cancel_callback": back_callback,
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin" if state_key == "admin_state" else "sysadmin",
            "handler": "announcement",
            "state_key": state_key,
        },
    )
    await _display_input_prompt(context, state, header, query=query)


async def _render_sysadmin_database_upload_prompt(
    context,
    translate: Translator,
    state: Dict[str, Any],
    *,
    query=None,
) -> None:
    prompt = translate(
        "sysadmin_panel",
        "database_upload_prompt",
        default="Send a database JSON file to replace the current database snapshot.",
    )
    markup = _build_text_input_markup(
        state.get("input_back_callback"),
        state.get("input_cancel_callback"),
        translate,
    )
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )


async def _sysadmin_prompt_database_upload(
    query,
    context,
    translate: Translator,
) -> None:
    state = _sysadmin_state(context)
    state.update(
        {
            "flow": "database_upload",
            "input_back_callback": "sysadmin:panel",
            "input_cancel_callback": "sysadmin:panel",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "sysadmin",
            "handler": "database_upload",
            "state_key": "sysadmin_state",
        },
    )
    await _render_sysadmin_database_upload_prompt(context, translate, state, query=query)


async def _send_database_export(query, context, db: Database, translate: Translator) -> None:
    document, persisted = _database_export_document(db)
    caption = translate(
        "sysadmin_panel",
        "database_caption",
        default="Current database snapshot.",
    )
    confirmation = translate(
        "sysadmin_panel",
        "database_export_sent",
        default="Database export sent to your chat.",
    )
    fallback_confirmation = translate(
        "sysadmin_panel",
        "database_export_sent_fallback",
        default="Database export sent using an in-memory snapshot.",
    )
    error_message = translate(
        "sysadmin_panel",
        "database_export_failed",
        default="Unable to deliver the database export. Please try again.",
    )
    await query.answer(
        translate(
            "sysadmin_panel",
            "database_exporting",
            default="Preparing database export…"
            if persisted
            else "Preparing in-memory database snapshot…",
        )
    )
    chat_id = query.message.chat_id if query.message else query.from_user.id
    try:
        await context.bot.send_document(
            chat_id=chat_id,
            document=document,
            caption=caption,
        )
        await query.edit_message_text(
            confirmation, reply_markup=_sysadmin_panel_markup(db, translate)
        )
        return
    except (FileNotFoundError, OSError, TelegramError) as exc:
        logger.exception("Database export delivery failed; attempting fallback", exc_info=True)

    if not persisted:
        await query.edit_message_text(
            error_message, reply_markup=_sysadmin_panel_markup(db, translate)
        )
        return

    try:
        snapshot_document = _database_snapshot_document(db)
        await context.bot.send_document(
            chat_id=chat_id,
            document=snapshot_document,
            caption=caption,
        )
        await query.edit_message_text(
            fallback_confirmation,
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    except TelegramError:
        logger.exception("Failed to deliver in-memory database export", exc_info=True)
    except Exception:
        logger.exception("Unexpected error sending in-memory database export", exc_info=True)

    await query.edit_message_text(
        error_message, reply_markup=_sysadmin_panel_markup(db, translate)
    )


def _database_export_document(db: Database) -> Tuple[InputFile, bool]:
    db_path = getattr(db, "path", None)
    if not isinstance(db_path, Path):
        db_path = Path("data") / "database.json"
    if db_path.exists():
        return InputFile(db_path.open("rb"), filename="database.json"), True

    return _database_snapshot_document(db), False


def _database_snapshot_document(db: Database) -> InputFile:
    buffer = io.BytesIO()
    buffer.write(json.dumps(db.snapshot(), ensure_ascii=False, indent=2).encode("utf-8"))
    buffer.seek(0)
    buffer.name = "database.json"
    return InputFile(buffer, filename="database.json")


def _persist_environment_variable(name: str, value: str) -> None:
    env_path_str = find_dotenv(usecwd=True)
    env_path = Path(env_path_str) if env_path_str else Path(".env")

    try:
        set_key(str(env_path), name, value)
    except Exception:
        logger.warning(
            "Failed to persist environment variable %s to %s", name, env_path, exc_info=True
        )


def _parse_env_admin_ids(env_value: Optional[str], env_name: str) -> set[int]:
    if not env_value:
        return set()
    try:
        return set(_parse_admin_ids(env_value, source=env_name))
    except ValueError:
        logger.warning(
            "Ignoring invalid %s value in environment: %s", env_name, env_value, exc_info=True
        )
        return set()


def _env_role_ids(role: str) -> set[int]:
    env_name = "SYSADMIN_IDS" if role == "sysadmin" else "ADMIN_IDS"
    return _parse_env_admin_ids(os.environ.get(env_name), env_name)


def _gather_role_ids(role: str, config: BotConfig, db: Optional[Database] = None) -> set[int]:
    ids: set[int] = set()
    env_ids: set[int] = set()
    config_admins = set(getattr(config, "admins", []) or [])
    config_sysadmins = set(getattr(config, "sysadmins", []) or [])

    db_admins: set[int] = set()
    db_sysadmins: set[int] = set()
    if db is not None:
        try:
            db_admins = {int(a) for a in db.list_admins()}
            db_sysadmins = {int(a) for a in db.list_sysadmins()}
        except Exception:
            db_admins = set()
            db_sysadmins = set()

    use_env = db is None or not db_sysadmins

    if role == "admin":
        ids.update(db_admins)
        ids.update(db_sysadmins)
        ids.update(config_admins)
        ids.update(config_sysadmins)
        if use_env:
            env_ids.update(_env_role_ids("admin"))
            env_ids.update(_env_role_ids("sysadmin"))
    else:
        ids.update(db_sysadmins)
        ids.update(config_sysadmins)
        if use_env:
            env_ids.update(_env_role_ids("sysadmin"))

    ids.update(env_ids)
    return ids


def _bootstrap_roles_from_env(config: BotConfig, db: Database) -> None:
    try:
        db_sysadmins = {int(uid) for uid in db.list_sysadmins()}
        db_admins = {int(uid) for uid in db.list_admins()}
    except Exception:
        return

    fallback_sysadmins: set[int] = set()
    fallback_sysadmins.update(getattr(config, "sysadmins", []) or [])
    fallback_sysadmins.update(_env_role_ids("sysadmin"))

    fallback_admins: set[int] = set()
    fallback_admins.update(getattr(config, "admins", []) or [])
    fallback_admins.update(_env_role_ids("admin"))

    if not db_sysadmins and fallback_sysadmins:
        for sysadmin_id in sorted(fallback_sysadmins):
            db.add_sysadmin(sysadmin_id)
        db_sysadmins = {int(uid) for uid in db.list_sysadmins()}

    if not db_admins and fallback_admins:
        for admin_id in sorted(fallback_admins):
            db.add_admin(admin_id)
def _sync_role_environment(role: str, config: BotConfig, db: Database) -> None:
    env_name = "SYSADMIN_IDS" if role == "sysadmin" else "ADMIN_IDS"
    ids: set[int] = set()
    if role == "admin":
        ids.update(getattr(config, "admins", []) or [])
        try:
            ids.update(int(a) for a in db.list_admins())
        except Exception:
            pass
    else:
        ids.update(getattr(config, "sysadmins", []) or [])
        try:
            ids.update(int(a) for a in db.list_sysadmins())
        except Exception:
            pass
    value = ",".join(str(uid) for uid in sorted(ids))
    os.environ[env_name] = value
    _persist_environment_variable(env_name, value)


async def _export_environment_variables(query, context, translate: Translator) -> None:
    included_keys = ("ADMIN_IDS", "SYSADMIN_IDS", "PC_MODE")
    env_lines: List[str] = []
    included_keys_display = ", ".join(included_keys)
    for key in included_keys:
        value = os.environ.get(key)
        if value is not None:
            env_lines.append(f"{key}={value}")
    if not env_lines:
        try:
            await query.edit_message_text(
                translate(
                    "sysadmin_panel",
                    "env_empty",
                    default="No admin configuration environment variables found.",
                ),
                reply_markup=_sysadmin_panel_markup(db, translate),
            )
        except (BadRequest, TelegramError):
            try:
                await query.answer()
            except TelegramError:
                pass
        return
    payload = "\n".join(env_lines)
    if len(payload) < 3500:
        try:
            await query.edit_message_text(
                translate(
                    "sysadmin_panel",
                    "env_heading",
                    default=(
                        "Admin environment configuration "
                        f"({included_keys_display}):"
                    ),
                )
                + f"\n<pre>{escape(payload)}</pre>",
                parse_mode=ParseMode.HTML,
                reply_markup=_sysadmin_panel_markup(db, translate),
            )
        except (BadRequest, TelegramError):
            try:
                await query.answer()
            except TelegramError:
                pass
        return
    buffer = io.BytesIO(payload.encode("utf-8"))
    buffer.name = "environment.txt"
    await context.bot.send_document(
        chat_id=query.message.chat_id if query.message else query.from_user.id,
        document=InputFile(buffer, filename="environment.txt"),
        caption=translate(
            "sysadmin_panel",
            "env_file",
            default=(
                "Admin environment variables export "
                f"({included_keys_display})"
            ),
        ),
    )


def _format_audit_log_lines(lines: List[str], translate: Translator) -> str:
    entries: List[str] = []

    def _format_mapping(label: str, value: Any) -> str:
        if value in (None, {}, []):
            return ""
        serialized = json.dumps(value, ensure_ascii=False)
        return f"{label}: <code>{escape(serialized)}</code>"

    def _format_actor(actor: Any) -> str:
        if not isinstance(actor, Mapping):
            return ""
        parts = []
        role = actor.get("type")
        if role:
            parts.append(str(role))
        for key in ("id", "username", "full_name"):
            value = actor.get(key)
            if value:
                parts.append(str(value))
        return ", ".join(parts)

    for line in lines:
        line = line.strip()
        if not line:
            continue
        try:
            payload = json.loads(line)
        except Exception:
            entries.append(f"• {escape(line)}")
            continue
        action = payload.get("action") or translate(
            "sysadmin_panel", "logs_unknown_action", default="Unknown action"
        )
        timestamp = payload.get("timestamp", "")
        actor = _format_actor(payload.get("actor"))
        header_bits = [escape(action)]
        if timestamp:
            header_bits.insert(0, escape(str(timestamp)))
        header = " – ".join(header_bits)
        details: List[str] = []
        if actor:
            details.append(
                translate(
                    "sysadmin_panel", "logs_actor", default="Actor: {actor}", actor=escape(actor)
                )
            )
        target_country = payload.get("target_country")
        if target_country:
            details.append(
                translate(
                    "sysadmin_panel",
                    "logs_country",
                    default="Country: {country}",
                    country=escape(str(target_country)),
                )
            )
        for key, label_key in (
            ("resources_before", "logs_before"),
            ("resources_after", "logs_after"),
            ("metadata", "logs_metadata"),
        ):
            formatted = _format_mapping(
                translate(
                    "sysadmin_panel",
                    label_key,
                    default=label_key.replace("_", " ").title(),
                ),
                payload.get(key),
            )
            if formatted:
                details.append(formatted)
        entry = f"• {header}"
        if details:
            entry = entry + "\n  " + "\n  ".join(details)
        entries.append(entry)

    if not entries:
        return translate("sysadmin_panel", "logs_empty", default="Log file is empty.")
    return "\n\n".join(entries)


async def _send_recent_logs(query, context, translate: Translator) -> None:
    log_path = DEFAULT_AUDIT_LOG_PATH
    if not log_path.exists():
        await query.edit_message_text(
            translate(
                "sysadmin_panel", "logs_missing", default="No audit log file found."
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    try:
        lines = log_path.read_text(encoding="utf-8").splitlines()
    except OSError as exc:  # pragma: no cover - IO failure
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "logs_error",
                default=f"Unable to read audit log: {exc}",
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    tail = lines[-30:] if lines else []
    payload = _format_audit_log_lines(tail, translate)
    if len(payload) < 3500:
        await query.edit_message_text(
            translate(
                "sysadmin_panel", "logs_heading", default="Recent audit log entries"
            )
            + f"\n{payload}",
            parse_mode=ParseMode.HTML,
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return
    buffer = io.BytesIO(payload.encode("utf-8"))
    buffer.name = "audit-log.txt"
    await context.bot.send_document(
        chat_id=query.message.chat_id if query.message else query.from_user.id,
        document=InputFile(buffer, filename="audit-log.txt"),
        caption=translate(
            "sysadmin_panel", "logs_file", default="Recent audit log entries"
        ),
    )


async def _send_application_logs(query, context, translate: Translator) -> None:
    log_path, lines = _read_application_logs()
    if log_path is None and not lines:
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "app_logs_missing",
                default="No application logs are available yet.",
            ),
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return

    try:
        tail = (lines or [])[-40:]
    except Exception:
        tail = []
    payload = "\n".join(tail) or translate(
        "sysadmin_panel", "app_logs_empty", default="No recent application log entries."
    )

    if len(payload) < 3500:
        heading_default = (
            "Recent application logs from {path}" if log_path else "Recent application logs"
        )
        await query.edit_message_text(
            translate(
                "sysadmin_panel",
                "app_logs_heading",
                default=heading_default,
                path=log_path,
            )
            + f"\n<pre>{escape(payload)}</pre>",
            parse_mode=ParseMode.HTML,
            reply_markup=_sysadmin_panel_markup(db, translate),
        )
        return

    buffer = io.BytesIO(payload.encode("utf-8"))
    filename = "application-log.txt"
    buffer.name = filename
    caption_default = (
        "Recent application logs from {path}" if log_path else "Recent application logs"
    )
    await context.bot.send_document(
        chat_id=query.message.chat_id if query.message else query.from_user.id,
        document=InputFile(buffer, filename=filename),
        caption=translate(
            "sysadmin_panel",
            "app_logs_file",
            default=caption_default,
            path=log_path,
        ),
    )


def _role_label(role: str, translate: Translator) -> str:
    defaults = {"admin": "Admin", "sysadmin": "SysAdmin"}
    return translate(
        "sysadmin_roles", f"{role}_label", default=defaults.get(role, role)
    )


def _role_locked_ids(role: str, config: BotConfig, db: Database) -> set[int]:
    locked: set[int] = set(_env_role_ids("sysadmin"))
    locked.update(getattr(config, "sysadmins", []) or [])
    if role == "admin":
        locked.update(getattr(config, "admins", []) or [])
        try:
            locked.update(int(a) for a in db.list_sysadmins())
        except Exception:
            pass
    return locked


def _role_active_ids(role: str, config: BotConfig, db: Database) -> set[int]:
    return _gather_role_ids(role, config, db)


def _role_assignment_keyboard(
    context,
    translate: Translator,
    players: List[Dict[str, Any]],
    role: str,
    *,
    page: int,
    active_ids: set[int],
    locked_ids: set[int],
) -> InlineKeyboardMarkup:
    rows: List[List[InlineKeyboardButton]] = []
    visible, total_pages, current_page = _paginate(players, page)
    for info in visible:
        try:
            user_id = int(info.get("user_id") or info.get("id"))
        except Exception:
            continue
        name = info.get("name") or str(user_id)
        country = info.get("country")
        suffix = f" – {country}" if country else ""
        prefix = "🔒" if user_id in locked_ids else ("✅" if user_id in active_ids else "⬜️")
        rows.append(
            [
                InlineKeyboardButton(
                    text=f"{prefix} {name}{suffix}",
                    callback_data=f"sysadmin:assign_roles:{role}:toggle:{user_id}",
                )
            ]
        )
    if total_pages > 1:
        rows.append(
            _build_pagination_row(
                f"sysadmin:assign_roles:{role}:page", current_page, total_pages, translate=translate
            )
        )
    manual_label = translate(
        "sysadmin_roles", "manual_entry", default="✍️ Enter ID"
    )
    back_label = translate("general", "back", default="⬅️ Back")
    rows.append(
        [
            InlineKeyboardButton(
                text=manual_label, callback_data=f"sysadmin:assign_roles:{role}:manual"
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(text=back_label, callback_data="sysadmin:assign_roles")
        ]
    )
    return InlineKeyboardMarkup(rows)


def _role_assignment_overview(
    role: str,
    translate: Translator,
    assigned_labels: List[str],
) -> str:
    role_label = _role_label(role, translate)
    heading = translate(
        "sysadmin_roles",
        "role_heading",
        default="Manage {role} assignments",
        role=role_label,
    )
    assignees = ", ".join(assigned_labels) if assigned_labels else translate(
        "general", "none", default="None"
    )
    summary = translate(
        "sysadmin_roles",
        "current_assignees",
        default="Currently assigned: {assignees}. Tap to toggle.",
        assignees=assignees,
    )
    return f"{heading}\n\n{summary}"


async def _render_role_assignment(
    context,
    translate: Translator,
    state: Dict[str, Any],
    config: BotConfig,
    db: Database,
    role: str,
    *,
    query=None,
    page: Optional[int] = None,
) -> None:
    snapshot = db.snapshot()
    players = _sorted_players(snapshot)
    active_ids = _role_active_ids(role, config, db)
    locked_ids = _role_locked_ids(role, config, db)
    known_ids = {int(info.get("user_id") or 0) for info in players if info.get("user_id")}
    for uid in active_ids:
        if uid not in known_ids:
            players.append({"user_id": uid, "name": str(uid)})

    current_page = state.get("page", 0) if page is None else page
    state.update({"page": current_page, "role": role, "flow": "assign_roles"})
    keyboard = _role_assignment_keyboard(
        context,
        translate,
        players,
        role,
        page=current_page,
        active_ids=active_ids,
        locked_ids=locked_ids,
    )
    player_lookup = snapshot.get("players", {}) if isinstance(snapshot, dict) else {}
    assigned_labels: List[str] = []
    for uid in sorted(active_ids):
        entry = player_lookup.get(str(uid))
        label = entry.get("name") if isinstance(entry, dict) else None
        assigned_labels.append(escape(label or str(uid)))
    text = _role_assignment_overview(role, translate, assigned_labels)
    message_context = state.get("message_context")
    if query is not None:
        _store_message_context(state, query)
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _role_menu_overview(
    query, context, translate: Translator, config: BotConfig, db: Database
) -> None:
    state = _sysadmin_state(context)
    active_admins = len(_role_active_ids("admin", config, db))
    active_sysadmins = len(_role_active_ids("sysadmin", config, db))
    overview = translate(
        "sysadmin_roles",
        "overview",
        default=(
            "Choose a role to manage.\n\n"
            "Admins: {admin_count}\nSysAdmins: {sysadmin_count}"
        ),
        admin_count=active_admins,
        sysadmin_count=active_sysadmins,
    )
    keyboard = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=_role_label("admin", translate),
                    callback_data="sysadmin:assign_roles:admin",
                ),
                InlineKeyboardButton(
                    text=_role_label("sysadmin", translate),
                    callback_data="sysadmin:assign_roles:sysadmin",
                ),
            ],
            [
                InlineKeyboardButton(
                    text=translate("general", "back", default="⬅️ Back"),
                    callback_data="sysadmin:panel",
                )
            ],
        ]
    )
    _store_message_context(state, query)
    await query.edit_message_text(
        overview, parse_mode=ParseMode.HTML, reply_markup=keyboard
    )


async def _update_role_membership(
    context,
    config: BotConfig,
    db: Database,
    role: str,
    target_id: int,
    *,
    actor_user=None,
) -> tuple[bool, str]:
    translate = _sysadmin_translator(context, getattr(actor_user, "id", None))
    locked_ids = _role_locked_ids(role, config, db)
    if target_id in locked_ids:
        return False, translate(
            "sysadmin_roles",
            "locked_role",
            default="This role assignment cannot be changed for this user.",
        )

    active_ids = _role_active_ids(role, config, db)
    enable = target_id not in active_ids
    action_key = "role_assigned" if enable else "role_removed"
    if role == "admin":
        if enable:
            db.add_admin(target_id)
        else:
            db.remove_admin(target_id)
    else:
        if enable:
            db.add_sysadmin(target_id)
        else:
            db.remove_sysadmin(target_id)

    _sync_role_environment(role, config, db)

    timestamp = time.time()
    actor = actor_from_user(actor_user, role="sysadmin")
    log_game_event(
        f"sysadmin_{role}_{'add' if enable else 'remove'}",
        actor=actor,
        target_country=None,
        resources_before={},
        resources_after={},
        metadata={
            "role": role,
            "target": target_id,
            "enabled": enable,
            "handler": "_update_role_membership",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    message = translate(
        "sysadmin_roles",
        action_key,
        default=(
            "Assigned {role} role to {user}."
            if enable
            else "Removed {role} role from {user}."
        ),
        role=_role_label(role, translate),
        user=target_id,
    )
    return enable, message


async def _sysadmin_assign_roles(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _sysadmin_state(context)
    translate = _sysadmin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        await _role_menu_overview(query, context, translate, config, db)
        return

    role = params[0]
    if role not in {"admin", "sysadmin"}:
        await query.answer()
        return

    if len(params) > 1:
        action = params[1]
        if action == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            await _render_role_assignment(
                context, translate, state, config, db, role, query=query, page=page
            )
            return
        if action == "toggle" and len(params) > 2:
            try:
                target_id = int(params[2])
            except ValueError:
                await query.answer()
                return
            _, message = await _update_role_membership(
                context, config, db, role, target_id, actor_user=query.from_user
            )
            await query.answer(message, show_alert=True)
            await _render_role_assignment(
                context,
                translate,
                state,
                config,
                db,
                role,
                query=query,
                page=state.get("page", 0),
            )
            return
        if action == "manual":
            header = translate(
                "sysadmin_roles",
                "manual_prompt",
                default="Enter the Telegram user ID to toggle {role} access.",
                role=_role_label(role, translate),
            )
            state.update(
                {
                    "flow": "assign_roles",
                    "role": role,
                    "input_header": header,
                    "input_back_callback": f"sysadmin:assign_roles:{role}",
                    "input_cancel_callback": "sysadmin:panel",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "sysadmin",
                    "handler": "assign_role_manual",
                    "input_type": "int",
                    "state_key": "sysadmin_state",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return

    await _render_role_assignment(
        context, translate, state, config, db, role, query=query, page=state.get("page", 0)
    )


async def handle_sysadmin_actions(
    query, action: str, context, config: BotConfig, db: Database
) -> None:
    user_id = query.from_user.id
    translate = _sysadmin_translator(context, user_id)
    if not is_sysadmin(user_id, config, db):
        await query.edit_message_text(
            translate("admin_panel", "not_admin", default="You are not an administrator.")
        )
        return

    state = _sysadmin_state(context)
    state["translator"] = translate
    parts = action.split(":") if action else []
    command = parts[0] if parts else "panel"
    if command in {"panel", ""}:
        _clear_sysadmin_state(context)
        _sysadmin_state(context)["translator"] = translate
        await _render_sysadmin_panel(query, translate, db)
        return

    if command == "change_password":
        await _sysadmin_change_password(query, context)
        return

    if command == "password_required":
        if len(parts) > 1 and parts[1] == "toggle":
            current_value = db.get_registration_password_required()
            new_value = db.set_registration_password_required(not current_value)
            status_key = (
                "password_required_status_on" if new_value else "password_required_status_off"
            )
            status_label = translate(
                "sysadmin_panel",
                status_key,
                default="On" if new_value else "Off",
            )
            confirmation = translate(
                "sysadmin_panel",
                "password_required_confirmation",
                default="Registration password requirement is now {status}.",
                status=status_label,
            )
            await query.answer(confirmation, show_alert=True)
            await _render_sysadmin_panel(query, translate, db)
            return
        await _render_sysadmin_panel(query, translate, db)
        return

    if command == "i18n":
        await _admin_i18n(
            query,
            parts[1:],
            context,
            config,
            db,
            prefix="sysadmin",
            state_key="sysadmin_state",
            translator_factory=_sysadmin_translator,
            back_callback="sysadmin:panel",
        )
        return

    if command == "announcement":
        if len(parts) > 1:
            subcommand = parts[1]
            if subcommand == "role" and len(parts) > 2:
                await _sysadmin_toggle_announcement_role(
                    query, context, translate, parts[2]
                )
                return
            if subcommand == "compose":
                await _sysadmin_prompt_announcement_input(query, context, translate)
                return
        await _sysadmin_announcement(query, context, translate)
        return

    if command == "database":
        await _send_database_export(query, context, db, translate)
        return

    if command == "database_delete":
        if len(parts) > 1 and parts[1] == "confirm":
            await _sysadmin_delete_database(query, context, config, db, translate)
            return
        await _sysadmin_confirm_database_delete(query, translate)
        return

    if command == "database_upload":
        await _sysadmin_prompt_database_upload(query, context, translate)
        return

    if command == "env":
        await _export_environment_variables(query, context, translate)
        return

    if command == "logs":
        await _send_recent_logs(query, context, translate)
        return

    if command == "app_logs":
        await _send_application_logs(query, context, translate)
        return

    if command == "assign_roles":
        await _sysadmin_assign_roles(query, parts[1:], context, config, db)
        return


async def handle_admin_actions(query, action: str, context, config: BotConfig, db: Database) -> None:
    user_id = query.from_user.id
    translate = _get_translator(context, user_id)
    if not (is_admin(user_id, config, db) or is_sysadmin(user_id, config, db)):
        await query.edit_message_text(
            translate("admin_panel", "not_admin", default="You are not an administrator.")
        )
        return

    state = _admin_state(context)
    state["translator"] = translate
    parts = action.split(":")
    command = parts[0]
    if command == "noop":
        return

    if command == "panel":
        _clear_admin_state(context)
        _admin_state(context)["translator"] = translate
        await query.edit_message_text(
            translate("admin_panel", "heading", default="Admin panel"),
            reply_markup=admin_panel_keyboard(translate),
            parse_mode=ParseMode.HTML,
        )
        return

    if command == "change_password":
        await _admin_change_password(query, context, config, db)
        return

    if command == "i18n":
        await _admin_i18n(
            query,
            parts[1:],
            context,
            config,
            db,
            prefix="admin",
            state_key="admin_state",
            translator_factory=_admin_translator,
            back_callback="admin:panel:back",
        )
        return

    if command == "announcement":
        prefix = "admin"
        state_key = "admin_state"
        back_callback = "admin:panel"
        if len(parts) > 1:
            subcommand = parts[1]
            if subcommand == "role" and len(parts) > 2:
                await _sysadmin_toggle_announcement_role(
                    query,
                    context,
                    translate,
                    parts[2],
                    prefix=prefix,
                    state_key=state_key,
                    back_callback=back_callback,
                )
                return
            if subcommand == "compose":
                await _sysadmin_prompt_announcement_input(
                    query,
                    context,
                    translate,
                    prefix=prefix,
                    state_key=state_key,
                    back_callback=back_callback,
                )
                return
        await _sysadmin_announcement(
            query,
            context,
            translate,
            prefix=prefix,
            state_key=state_key,
            back_callback=back_callback,
        )
        return

    if command == "globals":
        await _admin_global_variables(query, parts[1:], context, config, db)
        return

    if command == "create_country":
        await _admin_create_country(query, parts[1:], context, config, db)
        return

    if command == "remove_country":
        await _admin_remove_country(query, parts[1:], context, config, db)
        return

    if command == "add_player":
        await _admin_add_player(query, parts[1:], context, config, db)
        return

    if command == "remove_player":
        await _admin_remove_player(query, parts[1:], context, config, db)
        return

    if command == "control_decisions":
        await _admin_control_decisions(query, parts[1:], context, config, db)
        return

    if command == "edit_texts":
        await _admin_edit_texts(query, parts[1:], context, config, db)
        return

    if command in {"give_resources", "take_resources"}:
        mode = "give" if command == "give_resources" else "take"
        await _admin_resource_adjust(query, parts[1:], context, config, db, mode=mode, scope="single")
        return

    if command in {"give_all", "take_all"}:
        mode = "give" if command == "give_all" else "take"
        await _admin_resource_adjust(query, parts[1:], context, config, db, mode=mode, scope="all")
        return

    if command == "resource_adjust":
        state = _admin_state(context)
        mode = state.get("mode")
        scope = state.get("scope")
        if not mode or not scope:
            await query.answer(
                translate(
                    "admin_panel",
                    "resource_adjustment_expired",
                    default="Resource adjustment session expired",
                ),
                show_alert=True,
            )
            return
        await _admin_resource_adjust(query, parts[1:], context, config, db, mode=mode, scope=scope)
        return

    if command == "modifiers":
        await _admin_modifiers(query, parts[1:], context, config, db)
        return

    if command == "extra_resources":
        await _admin_extra_resources(query, parts[1:], context, config, db)
        return

    if command == "disabled_resources":
        await _admin_disabled_resources(query, parts[1:], context, config, db)
        return

    if command == "deals":
        await _admin_deals(query, parts[1:], context, config, db)
        return

    if command == "tradable_resources":
        await _admin_tradable_resources(query, parts[1:], context, config, db)
        return

    if command == "resource_caps":
        await _admin_resource_caps(query, parts[1:], context, config, db)
        return

    if command == "rules":
        await _admin_rules(query, parts[1:], context, config, db)
        return

    if command == "passive_effects":
        await _admin_passive_effects(query, parts[1:], context, config, db)
        return

    if command == "countries_table":
        await _admin_countries_table(query, config, db, context)
        return

    if command == "check_country":
        await _admin_check_country(query, parts[1:], context, config, db)
        return

    if command == "national_goal":
        await _admin_national_goal(query, parts[1:], context, config, db)
        return

    if command == "country_description":
        await _admin_country_description(query, parts[1:], context, config, db)
        return

    if command == "wars":
        await _admin_wars(query, parts[1:], context, config, db)
        return

    if command == "add_admin":
        await _admin_add_admin(query, parts[1:], context, config, db)
        return

    if command == "next_move":
        await _admin_next_move(query, context, config, db)
        return

    await query.answer()


async def _admin_create_country(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _get_translator(context, query.from_user.id)
    state["translator"] = translate

    if params and params[0] == "template" and len(params) > 1:
        token = params[1]
        country_name = _resolve_keyboard_token(
            context, "admin:create_country:template", token
        )
        if not country_name:
            await query.answer(
                translate("admin_panel", "template_not_found", default="Template not found"),
                show_alert=True,
            )
            return
        template = next((c for c in config.countries if c.name == country_name), None)
        if not template:
            await query.answer(
                translate("admin_panel", "template_not_found", default="Template not found"),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        if country_name in snapshot.get("countries", {}):
            await query.answer(
                translate("admin_panel", "country_exists", default="Country already exists"),
                show_alert=True,
            )
            return
        country_data = country_record_from_template(template, config.default_modifiers)
        actor = actor_from_user(query.from_user, role="admin")
        timestamp = time.time()
        db.create_country(template.name, country_data)
        log_game_event(
            "admin_country_create",
            actor=actor,
            target_country=template.name,
            resources_before={},
            resources_after=country_data.get("resources", {}),
            metadata={
                "mode": "template",
                "template": template.name,
                "handler": "_admin_create_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_panel",
                "country_created",
                default="Country <b>{country}</b> created.",
                country=escape(template.name),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
        return

    if params and params[0] == "blank":
        snapshot = db.snapshot()
        base_name = "New Country"
        candidate = base_name
        counter = 1
        while candidate in snapshot.get("countries", {}):
            counter += 1
            candidate = f"{base_name} {counter}"
        country_data = {
            "name": candidate,
            "flag": "🏳️",
            "resources": dict(config.default_country),
            "description": "",
            "extra_resources": {},
            "disabled_resources": [],
            "modifiers": config.default_modifiers.dict(),
            "national_goal": "",
            "players": [],
        }
        actor = actor_from_user(query.from_user, role="admin")
        timestamp = time.time()
        db.create_country(candidate, country_data)
        log_game_event(
            "admin_country_create",
            actor=actor,
            target_country=candidate,
            resources_before={},
            resources_after=country_data.get("resources", {}),
            metadata={
                "mode": "blank",
                "handler": "_admin_create_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_panel",
                "country_created_default",
                default="Country <b>{country}</b> created with default configuration.",
                country=escape(candidate),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
        return

    if params and params[0] == "custom":
        _clear_custom_country_state(state)
        state.update({"flow": "create_country", "custom_stage": "name", "custom_data": {}})
        message = query.message
        if message:
            state["custom_message"] = {"chat_id": message.chat_id, "message_id": message.message_id}
        prompt = translate(
            "admin_create_country",
            "prompt_name",
            default=(
                "✏️ <b>Custom country creation</b>\n\n"
                "Send the name for the new country as a text message."
            ),
        )
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=_custom_country_creation_keyboard(translate),
        )
        await query.answer(
            translate(
                "admin_create_country",
                "awaiting_name",
                default="Awaiting name input",
            )
        )
        return

    if params and params[0] == "cancel":
        _clear_custom_country_state(state)
        params = []

    page = 0
    if params and params[0] == "page" and len(params) > 1:
        try:
            page = int(params[1])
        except ValueError:
            page = 0
    _clear_custom_country_state(state)
    snapshot = db.snapshot()
    existing = set(snapshot.get("countries", {}).keys())
    templates = [c for c in config.countries if c.name not in existing]
    visible, total_pages, current_page = _paginate(templates, page)
    rows: List[List[InlineKeyboardButton]] = []
    namespace = "admin:create_country:template"
    _reset_keyboard_tokens(state, namespace)
    if visible:
        for template in visible:
            token = _register_keyboard_token(
                state, namespace, template.name, prefix="c"
            )
            rows.append(
                [
                    InlineKeyboardButton(
                        text=f"{template.flag} {template.name}",
                        callback_data=f"admin:create_country:template:{token}",
                    )
                ]
            )
        if total_pages > 1:
            rows.append(_build_pagination_row("admin:create_country", current_page, total_pages))
    else:
        rows.append(
            [
                InlineKeyboardButton(
                    text=translate(
                        "admin_create_country",
                        "template_list_empty",
                        default="All templates created",
                    ),
                    callback_data="admin:noop",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_create_country",
                    "default_country_button",
                    default="🆕 Default country",
                ),
                callback_data="admin:create_country:blank",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate(
                    "admin_create_country",
                    "custom_country_button",
                    default="✏️ Custom country",
                ),
                callback_data="admin:create_country:custom",
            )
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=translate("general", "back", default="⬅️ Back"),
                callback_data="admin:panel:back",
            )
        ]
    )
    state.update({"flow": "create_country"})
    await query.edit_message_text(
        translate(
            "admin_create_country",
            "prompt_template_selection",
            default="Select a configured template to create a country or use the default setup:",
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _admin_remove_country(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    translate = _admin_translator(context, query.from_user.id)
    if params and params[0] == "select" and len(params) > 1:
        token = params[1]
        country_name = _resolve_keyboard_token(context, "admin:remove_country", token)
        if not country_name:
            await query.answer(
                translate("admin_panel", "country_unavailable", default="Country not available"),
                show_alert=True,
            )
            return
        actor = actor_from_user(query.from_user, role="admin")
        timestamp = time.time()
        snapshot = db.snapshot()
        country_info = snapshot.get("countries", {}).get(country_name, {})
        resources_before = (
            dict(country_info.get("resources", {}))
            if isinstance(country_info, dict)
            else {}
        )
        db.delete_country(country_name)
        log_game_event(
            "admin_country_remove",
            actor=actor,
            target_country=country_name,
            resources_before=resources_before,
            resources_after={},
            metadata={
                "players_removed": country_info.get("players", []) if isinstance(country_info, dict) else [],
                "handler": "_admin_remove_country",
            },
            timestamp=timestamp,
            logger=game_logger,
        )
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_remove_country",
                "confirmation",
                default="Country <b>{country}</b> removed.",
                country=escape(country_name),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
        return

    page = 0
    if params and params[0] == "page" and len(params) > 1:
        try:
            page = int(params[1])
        except ValueError:
            page = 0
    snapshot = db.snapshot()
    countries = sorted(snapshot.get("countries", {}).values(), key=lambda item: item.get("name", ""))

    def label_builder(info: Dict) -> Tuple[str, str]:
        name = info.get("name") or next(iter(info.get("players", [])), "Unnamed")
        flag = info.get("flag", "🏳️")
        return f"{flag} {name}", name

    keyboard = _build_list_keyboard(
        context,
        countries,
        page,
        prefix="admin:remove_country",
        back_callback="admin:panel:back",
        label_builder=label_builder,
        empty_label=translate(
            "admin_remove_country",
            "empty_state",
            default="No countries available",
        ),
        token_prefix="c",
    )
    _admin_state(context).update({"flow": "remove_country"})
    await query.edit_message_text(
        translate(
            "admin_remove_country",
            "prompt",
            default=(
                "Select a country to remove (players and trades linked to it will also be removed):"
            ),
        ),
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _admin_add_player(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id)
    state["translator"] = translate
    back_label = translate(
        "admin_assign_player", "back_button", default="⬅️ Back"
    )
    country_prompt = translate(
        "admin_assign_player",
        "select_country_prompt",
        default="Select a country to assign a player to:",
    )

    if not params or not params[0]:
        state.clear()
        state.update({"flow": "add_player", "stage": "country", "country_page": 0})
        state["translator"] = translate
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:add_player:country",
            back_callback="admin:panel:back",
            prompt=country_prompt,
            back_label=back_label,
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state.update({"flow": "add_player", "stage": "country", "country_page": page})
            state["translator"] = translate
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:add_player:country",
                back_callback="admin:panel:back",
                prompt=country_prompt,
                back_label=back_label,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:add_player:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_assign_player",
                        "country_unavailable_alert",
                        default="Country not available",
                    ),
                    show_alert=True,
                )
                return
            state.update(
                {
                    "flow": "add_player",
                    "stage": "player",
                    "country": country,
                    "player_page": 0,
                }
            )
            state["translator"] = translate
            snapshot = db.snapshot()
            players = _sorted_players(snapshot)
            assign_prompt = translate(
                "admin_assign_player",
                "assign_player_prompt",
                default="Assign a player to <b>{country}</b>:",
                country=escape(country),
            )
            keyboard = _build_player_keyboard(
                players,
                page=0,
                prefix="admin:add_player:player",
                back_callback="admin:add_player:country:back",
                include_manual=True,
                manual_label=translate(
                    "admin_assign_player",
                    "manual_entry_button",
                    default="✍️ Enter ID",
                ),
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                assign_prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("player_page", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:add_player:country",
                back_callback="admin:panel:back",
                prompt=country_prompt,
                back_label=back_label,
            )
            return

        await query.answer()
        return

    if stage == "player":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_assign_player",
                    "select_country_first_alert",
                    default="Select a country first",
                ),
                show_alert=True,
            )
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            snapshot = db.snapshot()
            players = _sorted_players(snapshot)
            state["player_page"] = page
            assign_prompt = translate(
                "admin_assign_player",
                "assign_player_prompt",
                default="Assign a player to <b>{country}</b>:",
                country=escape(country),
            )
            keyboard = _build_player_keyboard(
                players,
                page=page,
                prefix="admin:add_player:player",
                back_callback="admin:add_player:country:back",
                include_manual=True,
                manual_label=translate(
                    "admin_assign_player",
                    "manual_entry_button",
                    default="✍️ Enter ID",
                ),
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                assign_prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            try:
                user_id = int(params[2])
            except ValueError:
                await query.answer(
                    translate(
                        "admin_assign_player",
                        "invalid_player_alert",
                        default="Invalid player",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            player_info = snapshot.get("players", {}).get(str(user_id))
            if player_info and player_info.get("country") == country:
                await query.answer(
                    translate(
                        "admin_assign_player",
                        "already_assigned_alert",
                        default="Player is already assigned to this country.",
                    ),
                    show_alert=True,
                )
                return
            try:
                chat = await context.bot.get_chat(user_id)
                name = chat.full_name
            except Exception:
                name = (player_info or {}).get("name") or str(user_id)
            db.assign_player(user_id, country, name=name)
            _clear_admin_state(context)
            await query.edit_message_text(
                translate(
                    "admin_panel",
                    "player_assigned",
                    default="Player <b>{player}</b> assigned to <b>{country}</b>.",
                    player=escape(name),
                    country=escape(country),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=admin_panel_keyboard(translate),
            )
            return
        if len(params) > 1 and params[1] == "manual":
            header = translate(
                "admin_assign_player",
                "manual_entry_header",
                default="Enter the Telegram user ID to assign to <b>{country}</b>.",
                country=escape(country),
            )
            state.update(
                {
                    "stage": "manual",
                    "input_header": header,
                    "input_back_callback": "admin:add_player:player:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            state["translator"] = translate
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "add_player_manual",
                    "input_type": "int",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            _clear_awaiting_input(context)
            state.pop("country", None)
            state.pop("player_page", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:add_player:country",
                back_callback="admin:panel:back",
                prompt=country_prompt,
                back_label=back_label,
            )
            return

    if stage == "manual":
        header = state.get("input_header")
        if not header:
            country = state.get("country", "")
            header = translate(
                "admin_assign_player",
                "manual_entry_header",
                default="Enter the Telegram user ID to assign to <b>{country}</b>.",
                country=escape(str(country)),
            )
            state["input_header"] = header
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_remove_player(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id)
    state["translator"] = translate
    prompt = translate(
        "admin_remove_player",
        "prompt",
        default="Select a player to unassign from their country:",
    )
    back_label = translate(
        "admin_remove_player", "back_button", default="⬅️ Back"
    )

    page = 0
    if params and params[0] == "page" and len(params) > 1:
        try:
            page = int(params[1])
        except ValueError:
            page = 0
    if params and params[0] == "select" and len(params) > 1:
        try:
            user_id = int(params[1])
        except ValueError:
            await query.answer(
                translate(
                    "admin_remove_player",
                    "errors.invalid_player",
                    default="Invalid player",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        player_info = snapshot.get("players", {}).get(str(user_id), {})
        name = player_info.get("name") or str(user_id)
        country = player_info.get("country") or translate(
            "admin_countries_table", "unknown_country", default="Unknown"
        )
        db.unassign_player(user_id)
        _clear_admin_state(context)
        await query.edit_message_text(
            translate(
                "admin_panel",
                "player_unassigned",
                default="Player <b>{player}</b> unassigned from <b>{country}</b>.",
                player=escape(str(name)),
                country=escape(str(country)),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
        return

    snapshot = db.snapshot()
    players = _sorted_players(snapshot)
    keyboard = _build_player_keyboard(
        players,
        page=page,
        prefix="admin:remove_player",
        back_callback="admin:panel:back",
        include_manual=False,
        back_label=back_label,
        translate=translate,
    )
    state.update({"flow": "remove_player"})
    await query.edit_message_text(
        prompt,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _admin_tradable_resources(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    state = _admin_state(context)
    _store_message_context(state, query)
    state.update({"flow": "tradable_resources"})
    translate = _admin_translator(context, query.from_user.id if query and query.from_user else None)

    snapshot = db.snapshot()
    available = _collect_tradable_resource_candidates(config, snapshot)
    current = db.list_tradable_resources()
    highlight: Optional[Tuple[str, bool]] = None

    if params and params[0] == "toggle" and len(params) > 1:
        token = params[1]
        resource = _resolve_keyboard_token(context, "admin:tradable_resources", token)
        if not resource:
            await query.answer(
                translate(
                    "admin_tradable_resources",
                    "resource_not_available",
                    default="Resource not available",
                ),
                show_alert=True,
            )
            return
        enabled_set = set(current)
        toggled_on = resource not in enabled_set
        if toggled_on:
            enabled_set.add(resource)
        else:
            enabled_set.discard(resource)
        ordered = [res for res in available if res in enabled_set]
        for res in enabled_set:
            if res not in ordered:
                ordered.append(res)
        current = db.set_tradable_resources(ordered)
        if context.application:
            context.application.bot_data["tradable_resources"] = list(current)
        highlight = (resource, toggled_on)
        snapshot = db.snapshot()
        available = _collect_tradable_resource_candidates(config, snapshot)

    resource_emojis = _resource_emojis(context)
    overview = _tradable_resources_overview(
        list(current),
        highlight=highlight,
        resource_emojis=resource_emojis,
        translate=translate,
    )
    keyboard = _build_tradable_resource_keyboard(
        context,
        available,
        current,
        resource_emojis=resource_emojis,
        translate=translate,
    )
    await query.edit_message_text(
        overview,
        parse_mode=ParseMode.HTML,
        reply_markup=keyboard,
    )


async def _admin_resource_adjust(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
    mode: str,
    scope: str,
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    _store_message_context(state, query)
    verb_default = "give" if mode == "give" else "take"
    verb = translate(
        "admin_resource_adjust",
        f"verb_{mode}",
        default=verb_default,
    )

    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        _store_message_context(state, query)
        state.update({"flow": "resource_adjust", "mode": mode, "scope": scope})
        if scope == "single":
            state.update({"stage": "country", "country_page": 0})
            prompt = translate(
                "admin_resource_adjust",
                "prompt_country_single",
                default=(
                    "Select a country to {verb} resources (extras can only be adjusted per country):"
                ),
                verb=verb,
            )
            await _show_country_list(
                query,
                context,
                db,
                page=0,
                prefix="admin:resource_adjust:country",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
        else:
            snapshot = db.snapshot()
            resources = _shared_base_resources(snapshot)
            state.update(
                {
                    "stage": "resource",
                    "resource_page": 0,
                    "resources": resources,
                    "skip_disabled": True,
                }
            )
            prompt = translate(
                "admin_resource_adjust",
                "prompt_resource_global",
                default=(
                    "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
                ),
                verb=verb,
            )
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback="admin:panel:back",
                prompt=prompt,
                page=0,
                translate=translate,
            )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            prompt = translate(
                "admin_resource_adjust",
                "prompt_country",
                default="Select a country to {verb} resources:",
                verb=verb,
            )
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:resource_adjust:country",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:resource_adjust:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_resource_adjust",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            resources = resource_list_for_country(snapshot, country)
            state.update(
                {
                    "country": country,
                    "stage": "resource",
                    "resource_page": 0,
                    "resources": resources,
                }
            )
            prompt = translate(
                "admin_resource_adjust",
                "prompt_resource_single",
                default="Select a resource (base or extra) to {verb} for <b>{country}</b>:",
                verb=verb,
                country=escape(country),
            )
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback="admin:resource_adjust:country:back",
                prompt=prompt,
                page=0,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("resources", None)
            state.pop("resource", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            prompt = translate(
                "admin_resource_adjust",
                "prompt_country",
                default="Select a country to {verb} resources:",
                verb=verb,
            )
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:resource_adjust:country",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        return

    if stage == "resource":
        resources = state.get("resources", [])
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["resource_page"] = page
            back_target = (
                "admin:resource_adjust:country:back"
                if scope == "single"
                else "admin:panel:back"
            )
            country_name = state.get("country")
            prompt = (
                translate(
                    "admin_resource_adjust",
                    "prompt_resource_single",
                    default=(
                        "Select a resource (base or extra) to {verb} for <b>{country}</b>:"
                    ),
                    verb=verb,
                    country=escape(country_name or ""),
                )
                if scope == "single"
                else translate(
                    "admin_resource_adjust",
                    "prompt_resource_global",
                    default=(
                        "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
                    ),
                    verb=verb,
                )
            )
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback=back_target,
                prompt=prompt,
                page=page,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            resource = _resolve_keyboard_token(
                context, "admin:resource_adjust:resource", token
            )
            if not resource:
                await query.answer(
                    translate(
                        "admin_resource_adjust",
                        "resource_unavailable",
                        default="Resource not available.",
                    ),
                    show_alert=True,
                )
                return
            state.update({"resource": resource, "stage": "amount"})
            country_name = state.get("country")
            header = (
                translate(
                    "admin_resource_adjust",
                    "prompt_input_single",
                    default=(
                        "Enter the amount to {verb} for <b>{country}</b> (<code>{resource}</code>)."
                        " Extras are managed per country."
                    ),
                    verb=verb,
                    country=escape(country_name or ""),
                    resource=escape(resource),
                )
                if scope == "single"
                else translate(
                    "admin_resource_adjust",
                    "prompt_input_global",
                    default=(
                        "Enter the amount to {verb} across eligible countries (<code>{resource}</code>)."
                        " Disabled countries will be skipped."
                    ),
                    verb=verb,
                    resource=escape(resource),
                )
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:resource_adjust:resource:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            input_type = "int" if scope == "single" else "string"
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "resource_adjust",
                    "input_type": input_type,
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            back_target = (
                "admin:resource_adjust:country:back"
                if scope == "single"
                else "admin:panel:back"
            )
            country_name = state.get("country")
            prompt = (
                translate(
                    "admin_resource_adjust",
                    "prompt_resource_single",
                    default=(
                        "Select a resource (base or extra) to {verb} for <b>{country}</b>:"
                    ),
                    verb=verb,
                    country=escape(country_name or ""),
                )
                if scope == "single"
                else translate(
                    "admin_resource_adjust",
                    "prompt_resource_global",
                    default=(
                        "Select a base resource to {verb} across eligible countries (disabled entries are skipped):"
                    ),
                    verb=verb,
                )
            )
            page = state.get("resource_page", 0)
            state.pop("resource", None)
            state["stage"] = "resource"
            _clear_awaiting_input(context)
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:resource_adjust:resource",
                back_callback=back_target,
                prompt=prompt,
                page=page,
                translate=translate,
            )
            return
        return

    if stage == "amount":
        header = state.get(
            "input_header",
            translate(
                "admin_resource_adjust",
                "prompt_input_default",
                default="Enter the amount.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_global_variables(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    user_id = query.from_user.id if query else state.get("user_id")
    translate = _admin_translator(context, user_id)
    state["translator"] = translate
    if user_id is not None:
        state["user_id"] = user_id
    if not params or not params[0]:
        state.clear()
        state.update(
            {
                "translator": translate,
                "user_id": user_id,
                "flow": "global_variables",
                "stage": "list",
            }
        )
        await _render_global_variable_menu(context, state, db, query=query)
        return

    if params[0] == "back":
        state.update({"flow": "global_variables", "stage": "list"})
        state.pop("variable", None)
        state.pop("input_header", None)
        state.pop("input_back_callback", None)
        state.pop("input_cancel_callback", None)
        _clear_awaiting_input(context)
        await _render_global_variable_menu(context, state, db, query=query)
        return

    stage = state.get("stage", "list")

    if params[0] == "select" and len(params) > 1:
        token = params[1]
        variable = _resolve_keyboard_token(context, "admin:globals:select", token)
        if not variable:
            await query.answer(
                translate(
                    "admin_globals",
                    "variable_unavailable",
                    default="Variable not available",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        values = snapshot.get("global_variables", {})
        current_value = values.get(variable)
        if current_value is not None:
            display_value = _format_global_variable_value(current_value, translate)
            value_html = f"<code>{escape(display_value)}</code>"
            header = translate(
                "admin_globals",
                "set_value_existing",
                default=(
                    f"Set the value for <b>{escape(variable)}</b> "
                    f"(current: {value_html})."
                ),
                name=escape(variable),
                value=value_html,
            )
        else:
            header = translate(
                "admin_globals",
                "set_value_new",
                default=f"Set the value for new variable <b>{escape(variable)}</b>.",
                name=escape(variable),
            )
        state.update(
            {
                "flow": "global_variables",
                "stage": "value",
                "variable": variable,
                "input_header": header,
                "input_back_callback": "admin:globals:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        state["localize_back_callback"] = "admin:globals:back"
        _reset_keyboard_tokens(state, "admin:globals:localize")
        localize_token = _register_keyboard_token(
            state, "admin:globals:localize", variable, prefix="l"
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "global_variable_value",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                ),
            },
        )
        action_keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "set_value_button",
                            default="✏️ Set value",
                        ),
                        callback_data="admin:globals:value",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "set_localized_button",
                            default="🌐 Set localized name",
                        ),
                        callback_data=f"admin:extra_resources:localize:global:select:{localize_token}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals", "delete_button", default="🗑️ Delete"
                        ),
                        callback_data="admin:globals:delete",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate("general", "back", default="⬅️ Back"),
                        callback_data="admin:globals:back",
                    )
                ],
            ]
        )
        await query.edit_message_text(
            header, parse_mode=ParseMode.HTML, reply_markup=action_keyboard
        )
        return

    if params[0] == "add":
        header = translate(
            "admin_globals",
            "enter_name",
            default="Enter the name for the global variable.",
        )
        state.update(
            {
                "flow": "global_variables",
                "stage": "name",
                "variable": None,
                "input_header": header,
                "input_back_callback": "admin:globals:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "global_variable_name",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "variable_name_required",
                    default="Please provide a variable name.",
                ),
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if params[0] == "value":
        variable = state.get("variable")
        if not variable:
            await query.answer(
                translate(
                    "admin_globals",
                    "variable_unavailable",
                    default="Variable not available",
                ),
                show_alert=True,
            )
            return
        header = state.get(
            "input_header",
            translate(
                "admin_globals",
                "enter_value",
                default="Enter the value for the global variable.",
            ),
        )
        state.update({"stage": "value", "input_header": header})
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "global_variable_value",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "value_required",
                    default="Value cannot be empty.",
                ),
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "name":
        header = state.get(
            "input_header",
            translate(
                "admin_globals",
                "enter_name",
                default="Enter the name for the global variable.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if params[0] == "delete":
        variable = state.get("variable")
        if variable:
            db.delete_global(variable)
            highlight = (variable, translate("general", "none", default="None"))
            state.pop("variable", None)
            state.pop("input_header", None)
            state["stage"] = "list"
            await _render_global_variable_menu(
                context, state, db, query=query, highlight=highlight
            )
        else:
            await query.answer(
                translate(
                    "admin_globals",
                    "variable_unavailable",
                    default="Variable not available",
                ),
                show_alert=True,
            )
        return

    if stage == "value":
        header = state.get(
            "input_header",
            translate(
                "admin_globals",
                "enter_value",
                default="Enter the value for the global variable.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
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


async def _admin_modifiers(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "modifiers", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:modifiers:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_modifiers",
                "prompt_country",
                default="Select a country to adjust modifiers:",
            ),
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:modifiers:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_modifiers",
                    "prompt_country",
                    default="Select a country to adjust modifiers:",
                ),
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:modifiers:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_modifiers",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            names = _modifier_names(snapshot, country, config)
            values = snapshot.get("countries", {}).get(country, {}).get("modifiers", {})
            state.update(
                {
                    "country": country,
                    "stage": "modifier",
                    "modifier_page": 0,
                    "modifiers": names,
                    "modifier_values": values,
                }
            )
            keyboard = _build_modifier_keyboard(
                context,
                names,
                values,
                prefix="admin:modifiers:modifier",
                back_callback="admin:modifiers:country:back",
                page=0,
                translate=translate,
            )
            await query.edit_message_text(
                translate(
                    "admin_modifiers",
                    "prompt_modifier",
                    default="Select a modifier for <b>{country}</b>:",
                    country=escape(str(country)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("modifiers", None)
            state.pop("modifier_values", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:modifiers:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_modifiers",
                    "prompt_country",
                    default="Select a country to adjust modifiers:",
                ),
                translate=translate,
            )
            return
        return

    if stage == "modifier":
        modifiers = state.get("modifiers", [])
        values = state.get("modifier_values", {})
        country = state.get("country")
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["modifier_page"] = page
            keyboard = _build_modifier_keyboard(
                context,
                modifiers,
                values,
                prefix="admin:modifiers:modifier",
                back_callback="admin:modifiers:country:back",
                page=page,
                translate=translate,
            )
            await query.edit_message_text(
                translate(
                    "admin_modifiers",
                    "prompt_modifier",
                    default="Select a modifier for <b>{country}</b>:",
                    country=escape(str(country)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            modifier = _resolve_keyboard_token(
                context, "admin:modifiers:modifier", token
            )
            if not modifier:
                await query.answer(
                    translate(
                        "admin_modifiers",
                        "modifier_unavailable",
                        default="Modifier not available.",
                    ),
                    show_alert=True,
                )
                return
            current_value = _modifier_value(
                values, modifier, config.default_modifiers.dict()
            )
            header = translate(
                "admin_modifiers",
                "input_header_value",
                default="Set the value for <b>{modifier}</b> in <b>{country}</b> (current: {current}).",
                modifier=escape(str(modifier)),
                country=escape(str(country)),
                current=escape(_format_global_variable_value(current_value)),
            )
            state.update(
                {
                    "stage": "value",
                    "modifier": modifier,
                    "input_header": header,
                    "input_back_callback": "admin:modifiers:modifier:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "modifier_value",
                    "input_type": "float",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "manual":
            header = translate(
                "admin_modifiers",
                "input_header_manual",
                default="Type the modifier key to adjust for <b>{country}</b>.",
                country=escape(str(country)),
            )
            state.update(
                {
                    "stage": "manual",
                    "input_header": header,
                    "input_back_callback": "admin:modifiers:modifier:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "modifier_key",
                    "input_type": "string",
                    "error_message": translate(
                        "validation",
                        "modifier_key_required",
                        default="Please enter a modifier key.",
                    ),
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            _clear_awaiting_input(context)
            keyboard = _build_modifier_keyboard(
                context,
                modifiers,
                values,
                prefix="admin:modifiers:modifier",
                back_callback="admin:modifiers:country:back",
                page=state.get("modifier_page", 0),
                translate=translate,
            )
            await query.edit_message_text(
                translate(
                    "admin_modifiers",
                    "prompt_modifier",
                    default="Select a modifier for <b>{country}</b>:",
                    country=escape(str(country)),
                ),
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        return

    if stage == "manual":
        header = state.get("input_header") or translate(
            "admin_modifiers",
            "input_header_manual_default",
            default="Enter the modifier key",
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "value":
        header = state.get("input_header") or translate(
            "admin_modifiers",
            "input_header_value_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_deals(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate

    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        state.update({"flow": "deals", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:deals:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_deals",
                "prompt_country",
                default="Select a country to manage deals:",
            ),
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:deals:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_deals",
                    "prompt_country",
                    default="Select a country to manage deals:",
                ),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(context, "admin:deals:country", token)
            if not country:
                await query.answer(
                    translate(
                        "admin_deals",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if country not in snapshot.get("countries", {}):
                await query.answer(
                    translate(
                        "admin_deals",
                        "country_missing",
                        default="Country not found.",
                    ),
                    show_alert=True,
                )
                return
            state.update(
                {
                    "country": country,
                    "stage": "menu",
                    "deal_action": None,
                    "deal_id": None,
                    "deal_pending": {},
                }
            )
            await _render_deals_menu(
                query, context, db, country=country, translate=translate
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:deals:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_deals",
                    "prompt_country",
                    default="Select a country to manage deals:",
                ),
            )
            return
        return

    if stage == "menu":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        await _render_deals_menu(
            query, context, db, country=country, translate=translate
        )
        return

    if stage in {"add", "edit", "delete"}:
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        if stage == "add":
            deal_id = uuid4().hex
            state.update(
                {
                    "deal_action": "add",
                    "deal_id": deal_id,
                    "deal_pending": {"id": deal_id},
                }
            )
            header = translate(
                "admin_deals",
                "label_prompt",
                default="Enter a label for the new deal.",
            )
            state.update(
                {
                    "stage": "input",
                    "input_header": header,
                    "input_back_callback": "admin:deals:menu",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "deal_label",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        action = "edit" if stage == "edit" else "delete"
        state.update({"deal_action": action, "stage": "deal", "deal_page": 0})
        await _show_deal_list(
            query,
            context,
            db,
            country=country,
            page=0,
            back_callback="admin:deals:menu",
            translate=translate,
            prompt_key="select_prompt_delete" if action == "delete" else "select_prompt_edit",
        )
        return

    if stage == "deal":
        country = state.get("country")
        action = state.get("deal_action")
        if not country or action not in {"edit", "delete"}:
            await query.answer(
                translate(
                    "admin_deals",
                    "selection_expired",
                    default="Deal selection expired.",
                ),
                show_alert=True,
            )
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["deal_page"] = page
            await _show_deal_list(
                query,
                context,
                db,
                country=country,
                page=page,
                back_callback="admin:deals:menu",
                translate=translate,
                prompt_key="select_prompt_delete" if action == "delete" else "select_prompt_edit",
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            deal_id = _resolve_keyboard_token(context, "admin:deals:deal", token)
            if not deal_id:
                await query.answer(
                    translate(
                        "admin_deals",
                        "selection_expired",
                        default="Deal selection expired.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            info = snapshot.get("countries", {}).get(country, {})
            raw_deals = info.get("deals", []) if isinstance(info, dict) else []
            deals = [
                entry
                for entry in (_normalise_deal_entry(item) for item in raw_deals)
                if entry
            ]
            selected = next((entry for entry in deals if entry["id"] == deal_id), None)
            if not selected:
                await query.answer(
                    translate(
                        "admin_deals",
                        "selection_missing",
                        default="Deal not found.",
                    ),
                    show_alert=True,
                )
                return
            if action == "delete":
                def mutator(data: Dict[str, Dict]) -> None:
                    country_data = data.get("countries", {}).get(country)
                    if not country_data:
                        return
                    deals_list = country_data.get("deals", [])
                    if not isinstance(deals_list, list):
                        deals_list = []
                    country_data["deals"] = [
                        entry
                        for entry in deals_list
                        if not isinstance(entry, dict)
                        or str(entry.get("id", "")) != deal_id
                    ]

                db.update(mutator)
                await query.answer(
                    translate(
                        "admin_deals",
                        "deleted",
                        default="Deal removed.",
                    )
                )
                await _render_deals_menu(
                    query, context, db, country=country, translate=translate
                )
                return
            state.update(
                {
                    "deal_action": "edit",
                    "deal_id": deal_id,
                    "deal_pending": dict(selected),
                }
            )
            header = translate(
                "admin_deals",
                "label_prompt_edit",
                default="Update the label (current: {current}).",
                current=escape(selected["label"]),
            )
            state.update(
                {
                    "stage": "input",
                    "input_header": header,
                    "input_back_callback": "admin:deals:menu",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "deal_label",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        return

    await query.answer()


async def _admin_extra_resources(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    state.setdefault("localize_back_callback", "admin:panel:back")
    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        state.update({"flow": "extra_resources", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:extra_resources:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_extra_resources",
                "prompt_country",
                default="Select a country to manage extra resources:",
            ),
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:extra_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_extra_resources",
                    "prompt_country",
                    default="Select a country to manage extra resources:",
                ),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:extra_resources:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_extra_resources",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if country not in snapshot.get("countries", {}):
                await query.answer(
                    translate(
                        "admin_extra_resources",
                        "country_missing",
                        default="Country not found.",
                    ),
                    show_alert=True,
                )
                return
            emoji_map = _resource_emojis(context)
            header = _extra_resources_menu_text(country, snapshot, emoji_map, translate)
            state.update(
                {
                    "country": country,
                    "stage": "menu",
                    "localize_back_callback": "admin:extra_resources:menu",
                }
            )
            await query.edit_message_text(
                header,
                parse_mode=ParseMode.HTML,
                reply_markup=_extra_resources_menu_keyboard(translate),
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:extra_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_extra_resources",
                    "prompt_country",
                    default="Select a country to manage extra resources:",
                ),
            )
            return
        return

    if stage == "menu":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_extra_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        emoji_map = _resource_emojis(context)
        header = _extra_resources_menu_text(country, snapshot, emoji_map, translate)
        await query.edit_message_text(
            header,
            parse_mode=ParseMode.HTML,
            reply_markup=_extra_resources_menu_keyboard(translate),
        )
        return

    if stage == "edit":
        country = state.get("country")
        if not country:
            await query.answer(
                translate(
                    "admin_extra_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        emoji_map = _resource_emojis(context)
        header = _extra_resource_prompt(country, snapshot, emoji_map, translate)
        state.update(
            {
                "stage": "input",
                "input_header": header,
                "input_back_callback": "admin:extra_resources:menu",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "extra_resources",
                "input_type": "string",
                "error_message": translate(
                    "validation",
                    "resource_entry_format",
                    default="Provide entries like 'uranium 5' or 'aluminium:3'.",
                ),
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "localize":
        substage = params[1] if len(params) > 1 else "type"
        back_callback = state.get("localize_back_callback", "admin:panel:back")
        if substage in {"type", ""}:
            header = translate(
                "admin_extra_resources",
                "localize_header",
                default="Select what you want to localize:",
            )
            keyboard = _build_localize_type_keyboard(
                translate, back_callback=back_callback
            )
            await query.edit_message_text(
                header,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if substage == "resource":
            snapshot = db.snapshot()
            resources = sorted(
                set(_all_resource_names(snapshot))
                | set(db.get_resource_caps().keys())
                | set(BASE_RESOURCES)
            )
            if len(params) > 2 and params[2] == "page" and len(params) > 3:
                try:
                    page = int(params[3])
                except ValueError:
                    page = 0
                state["localize_resource_page"] = page
                await _show_resource_list(
                    query,
                    context,
                    resources,
                    prefix="admin:extra_resources:localize:resource",
                    back_callback="admin:extra_resources:localize:type",
                    prompt=translate(
                        "admin_extra_resources",
                        "localize_prompt_resource",
                        default="Select a resource to localize:",
                    ),
                    page=page,
                    translate=translate,
                )
                return
            if len(params) > 2 and params[2] == "select" and len(params) > 3:
                token = params[3]
                resource = _resolve_localize_resource_token(context, token)
                if not resource:
                    await query.answer(
                        translate(
                            "admin_extra_resources",
                            "resource_unavailable",
                            default="Resource not available.",
                        ),
                        show_alert=True,
                    )
                    return
                state["localize_context"] = "resources"
                state["localize_key"] = resource
                await _render_localize_language_picker(
                    query,
                    context,
                    config,
                    state,
                    translate,
                    back_callback="admin:extra_resources:localize:resource:back",
                )
                return
            if len(params) > 2 and params[2] == "back":
                await _show_resource_list(
                    query,
                    context,
                    resources,
                    prefix="admin:extra_resources:localize:resource",
                    back_callback="admin:extra_resources:localize:type",
                    prompt=translate(
                        "admin_extra_resources",
                        "localize_prompt_resource",
                        default="Select a resource to localize:",
                    ),
                    page=state.get("localize_resource_page", 0),
                    translate=translate,
                )
                return
            state["localize_resource_page"] = 0
            await _show_resource_list(
                query,
                context,
                resources,
                prefix="admin:extra_resources:localize:resource",
                back_callback="admin:extra_resources:localize:type",
                prompt=translate(
                    "admin_extra_resources",
                    "localize_prompt_resource",
                    default="Select a resource to localize:",
                ),
                page=0,
                translate=translate,
            )
            return
        if substage == "global":
            snapshot = db.snapshot()
            globals_list = sorted(snapshot.get("global_variables", {}).keys())
            if len(params) > 2 and params[2] == "page" and len(params) > 3:
                try:
                    page = int(params[3])
                except ValueError:
                    page = 0
                state["localize_global_page"] = page
                keyboard = _build_localize_global_keyboard(
                    context,
                    globals_list,
                    prefix="admin:extra_resources:localize:global",
                    back_callback="admin:extra_resources:localize:type",
                    page=page,
                    translate=translate,
                )
                prompt = translate(
                    "admin_extra_resources",
                    "localize_prompt_global",
                    default="Select a global variable to localize:",
                )
                await query.edit_message_text(
                    prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard
                )
                return
            if len(params) > 2 and params[2] == "select" and len(params) > 3:
                token = params[3]
                variable = _resolve_localize_global_token(context, token)
                if not variable:
                    await query.answer(
                        translate(
                            "admin_globals",
                            "variable_unavailable",
                            default="Variable not available",
                        ),
                        show_alert=True,
                    )
                    return
                state["localize_context"] = "global_variables"
                state["localize_key"] = variable
                await _render_localize_language_picker(
                    query,
                    context,
                    config,
                    state,
                    translate,
                    back_callback="admin:extra_resources:localize:global:back",
                )
                return
            if len(params) > 2 and params[2] == "back":
                keyboard = _build_localize_global_keyboard(
                    context,
                    globals_list,
                    prefix="admin:extra_resources:localize:global",
                    back_callback="admin:extra_resources:localize:type",
                    page=state.get("localize_global_page", 0),
                    translate=translate,
                )
                prompt = translate(
                    "admin_extra_resources",
                    "localize_prompt_global",
                    default="Select a global variable to localize:",
                )
                await query.edit_message_text(
                    prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard
                )
                return
            state["localize_global_page"] = 0
            keyboard = _build_localize_global_keyboard(
                context,
                globals_list,
                prefix="admin:extra_resources:localize:global",
                back_callback="admin:extra_resources:localize:type",
                page=0,
                translate=translate,
            )
            prompt = translate(
                "admin_extra_resources",
                "localize_prompt_global",
                default="Select a global variable to localize:",
            )
            await query.edit_message_text(
                prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard
            )
            return
        if substage == "language":
            if len(params) > 2 and params[2] == "set" and len(params) > 3:
                language = params[3]
                if language not in (config.languages or {}):
                    await query.answer(
                        translate(
                            "admin_extra_resources",
                            "localize_language_missing",
                            default="No languages are configured.",
                        ),
                        show_alert=True,
                    )
                    return
                state["localize_language"] = language
                key = state.get("localize_key")
                if not key:
                    await query.answer(
                        translate(
                            "admin_extra_resources",
                            "localize_missing_selection",
                            default="Selection expired. Please start again.",
                        ),
                        show_alert=True,
                    )
                    return
                header = translate(
                    "admin_extra_resources",
                    "localize_prompt_value",
                    default="Enter the localized name for <b>{resource_key}</b> in <b>{lang_label}</b>.",
                    resource_key=escape(key),
                    lang_label=escape(_format_language_label(language, config)),
                )
                state["input_header"] = header
                state["input_back_callback"] = "admin:extra_resources:localize:language:back"
                state["input_cancel_callback"] = "admin:panel:back"
                _set_awaiting_input(
                    context,
                    {
                        "flow": "admin",
                        "handler": "locale_override_name",
                        "input_type": "string",
                        "error_message": translate(
                            "validation",
                            "value_required",
                            default="Value cannot be empty.",
                        ),
                    },
                )
                await _display_input_prompt(context, state, header, query=query)
                return
            if len(params) > 2 and params[2] == "back":
                context_key = state.get("localize_context")
                back_target = (
                    "admin:extra_resources:localize:resource:back"
                    if context_key == "resources"
                    else "admin:extra_resources:localize:global:back"
                )
                await _render_localize_language_picker(
                    query,
                    context,
                    config,
                    state,
                    translate,
                    back_callback=back_target,
                )
                return
        return

    if stage == "input":
        header = state.get(
            "input_header",
            translate(
                "admin_extra_resources",
                "input_header_default",
                default="Enter resource updates.",
            ),
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_disabled_resources(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    if not params or not params[0]:
        state.clear()
        state["translator"] = translate
        state.update({"flow": "disabled_resources", "stage": "country", "country_page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:disabled_resources:country",
            back_callback="admin:panel:back",
            prompt=translate(
                "admin_disabled_resources",
                "prompt_country",
                default="Select a country to manage disabled resources:",
            ),
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country = _resolve_keyboard_token(
                context, "admin:disabled_resources:country", token
            )
            if not country:
                await query.answer(
                    translate(
                        "admin_disabled_resources",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            if country not in snapshot.get("countries", {}):
                await query.answer(
                    translate(
                        "admin_disabled_resources",
                        "country_missing",
                        default="Country not found.",
                    ),
                    show_alert=True,
                )
                return
            state.update(
                {
                    "country": country,
                    "stage": "resource",
                    "page": 0,
                }
            )
            await _render_disabled_resource_selector(
                context, config, translate, state, db, query=query, page=0
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            _clear_awaiting_input(context)
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        if len(params) == 1:
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        return

    if stage == "resource":
        country = state.get("country")
        if not country:
            await _admin_disabled_resources(query, ["country"], context, config, db)
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _render_disabled_resource_selector(
                context, config, translate, state, db, query=query, page=page
            )
            return
        if len(params) > 1 and params[1] == "toggle" and len(params) > 2:
            token = params[2]
            resource = _resolve_keyboard_token(
                context, f"admin:disabled_resources:{country}", token
            )
            if not resource:
                await query.answer(
                    translate(
                        "admin_disabled_resources",
                        "resource_unavailable",
                        default="Resource not available.",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            info = snapshot.get("countries", {}).get(country)
            if not info:
                await _admin_disabled_resources(query, ["country"], context, config, db)
                return
            before_disabled = list(info.get("disabled_resources", []))
            disabled_set = set(before_disabled)
            toggled_on = resource not in disabled_set
            if toggled_on:
                disabled_set.add(resource)
            else:
                disabled_set.discard(resource)

            def mutator(data: Dict[str, Dict]) -> None:
                country_data = data.get("countries", {}).get(country)
                if country_data is None:
                    return
                country_data["disabled_resources"] = sorted(disabled_set)

            db.update(mutator)
            snapshot_after = db.snapshot()
            updated_info = snapshot_after.get("countries", {}).get(country, {})
            disabled_after = set(updated_info.get("disabled_resources", []))
            emoji_map = _resource_emojis(context)
            disabled_text = _format_resource_names(
                disabled_after, emoji_map, translate=translate
            )
            await query.answer(
                translate(
                    "admin_disabled_resources",
                    "update_success",
                    default="Disabled resources for <b>{country}</b> updated: {disabled}.",
                    country=escape(country),
                    disabled=disabled_text,
                ),
                show_alert=True,
            )
            actor = actor_from_user(query.from_user, role="admin")
            timestamp = time.time()
            log_game_event(
                "admin_disabled_resources_update",
                actor=actor,
                target_country=country,
                resources_before={name: True for name in before_disabled},
                resources_after={name: True for name in disabled_after},
                metadata={
                    "resource": resource,
                    "disabled": toggled_on,
                    "handler": "_admin_disabled_resources",
                },
                timestamp=timestamp,
                logger=game_logger,
            )
            await _render_disabled_resource_selector(
                context,
                config,
                translate,
                state,
                db,
                query=query,
                page=state.get("page", 0),
            )
            return
        if len(params) > 1 and params[1] == "back":
            state.pop("country", None)
            state.pop("input_header", None)
            state["stage"] = "country"
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:disabled_resources:country",
                back_callback="admin:panel:back",
                prompt=translate(
                    "admin_disabled_resources",
                    "prompt_country",
                    default="Select a country to manage disabled resources:",
                ),
            )
            return
        await _render_disabled_resource_selector(
            context,
            config,
            translate,
            state,
            db,
            query=query,
            page=state.get("page", 0),
        )
        return

    await query.answer()


async def _admin_countries_table(
    query, config: BotConfig, db: Database, context=None
) -> None:
    snapshot = db.snapshot()
    countries = _sorted_countries(snapshot)
    translator: Optional[Translator]
    if context is not None:
        user_id = getattr(getattr(query, "from_user", None), "id", None) if query else None
        translator = _admin_translator(context, user_id)
    else:
        translator = _get_translator(context)

    def _translate(context_key: str, key: str, default: str, **kwargs: Any) -> str:
        if translator is not None:
            text = translator(context_key, key, default=default, **kwargs)
        else:
            text = default
        if text:
            return text
        if kwargs:
            try:
                return default.format(**kwargs)
            except Exception:
                return default
        return default

    empty_state = _translate(
        "admin_countries_table",
        "empty",
        "No countries are currently registered.",
    )
    back_label = _translate("general", "back", "⬅️ Back")
    if not countries:
        await query.edit_message_text(
            empty_state,
            reply_markup=InlineKeyboardMarkup(
                [[InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")]]
            ),
        )
        return

    if context is not None:
        emoji_map = _resource_emojis(context)
    else:
        emoji_map = dict(config.resource_emojis)
    wars = snapshot.get("wars", {})
    war_flags = {
        name: info.get("flag", "🏳️")
        for name, info in snapshot.get("countries", {}).items()
        if isinstance(info, dict)
    }

    title = _translate(
        "admin_countries_table", "title", "<b>Countries overview</b>"
    )
    lines = [title or "<b>Countries overview</b>"]
    for info in countries:
        name = info.get(
            "name",
            _translate("admin_countries_table", "unknown_country", "Unknown"),
        )
        flag = info.get("flag", "🏳️")
        resources = info.get("resources", {})
        lines.append(f"{flag} <b>{name}</b>")
        summary_parts = [
            f"{escape(format_resource_label(res, emoji_map, translator=translator))}: {resources.get(res, 0)}"
            for res in resources
        ]
        lines.append(" • ".join(summary_parts))
        disabled = set(info.get("disabled_resources", []))
        extra = {
            key: value
            for key, value in info.get("extra_resources", {}).items()
            if key not in disabled
        }
        if extra:
            extras = _format_extra_mapping(extra, emoji_map, translate=translator)
            lines.append(
                _translate(
                    "admin_countries_table",
                    "extras_label",
                    "Extra: {extras}",
                    extras=extras,
                )
            )
        if disabled:
            disabled_text = _format_resource_names(
                disabled, emoji_map, translate=translator
            )
            lines.append(
                _translate(
                    "admin_countries_table",
                    "disabled_label",
                    "Disabled: {resources}",
                    resources=disabled_text,
                )
            )
        active_wars = _format_war_lines(
            [entry for entry in wars.values() if entry.get("ended_at") is None],
            name,
            translator,
            country_flags=war_flags,
        )
        if active_wars:
            lines.append(
                _translate(
                    "admin_countries_table",
                    "wars_label",
                    "Wars: {wars}",
                    wars="; ".join(active_wars),
                )
            )
    text = "\n".join(lines)
    await query.edit_message_text(
        text,
        parse_mode=ParseMode.HTML,
        reply_markup=InlineKeyboardMarkup(
            [[InlineKeyboardButton(text=back_label, callback_data="admin:panel:back")]]
        ),
    )


async def _admin_check_country(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    prompt = translate(
        "admin_check_country",
        "prompt_select",
        default="Choose a country to inspect:",
    )
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "check_country", "stage": "list", "page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:check_country:list",
            back_callback="admin:panel:back",
            prompt=prompt,
        )
        return

    stage = params[0]
    if stage == "list":
        if len(params) == 1:
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:check_country:list",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:check_country:list",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:check_country:list",
                back_callback="admin:panel:back",
                prompt=prompt,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:check_country:list", token
            )
            if not country_name:
                await query.answer(
                    translate(
                        "admin_check_country",
                        "country_unavailable",
                        default="Country not available",
                    ),
                    show_alert=True,
                )
                return
            snapshot = db.snapshot()
            record = snapshot.get("countries", {}).get(country_name)
            if not record:
                await query.answer(
                    translate(
                        "admin_check_country",
                        "country_missing",
                        default="Country not found",
                    ),
                    show_alert=True,
                )
                return
            country = build_country(record)
            admin_translate = _admin_translator(context, query.from_user.id)
            description = country.describe(
                snapshot.get("global_variables", {}),
                resource_emojis=_resource_emojis(context),
                translator=admin_translate,
            )
            war_lines = _format_war_lines(
                snapshot.get("wars", {}).values(),
                country_name,
                admin_translate,
                country_flags={
                    name: info.get("flag", "🏳️")
                    for name, info in snapshot.get("countries", {}).items()
                    if isinstance(info, dict)
                },
            )
            if war_lines:
                wars_heading = admin_translate(
                    "country_view", "wars_heading", default="⚔️ War status"
                )
                description = f"{description}\n\n{wars_heading}\n" + "\n".join(
                    war_lines
                )
            players_lookup = _collect_player_names(snapshot)
            roster_ids = record.get("players") or []
            players_heading = admin_translate(
                "admin_check_country",
                "players_heading",
                default="<b>Players</b>",
            )
            no_players_text = admin_translate(
                "admin_check_country",
                "no_players",
                default="No players assigned.",
            )
            roster_lines = []
            for raw_player_id in roster_ids:
                if isinstance(raw_player_id, int):
                    player_name = players_lookup.get(raw_player_id)
                elif isinstance(raw_player_id, str):
                    try:
                        player_name = players_lookup.get(int(raw_player_id))
                    except ValueError:
                        player_name = None
                else:
                    player_name = None

                if not player_name:
                    player_name = str(raw_player_id)

                roster_lines.append(
                    admin_translate(
                        "admin_check_country",
                        "player_entry",
                        name=escape(str(player_name)),
                        default="• {name}",
                    )
                )

            roster_text = "\n".join(roster_lines) if roster_lines else no_players_text
            if players_heading:
                description = f"{description}\n\n{players_heading}\n{roster_text}"
            else:
                description = f"{description}\n\n{roster_text}"
            state.update({"stage": "detail", "country": country_name})
            back_text = admin_translate(
                "country_view",
                "back_button",
                default="⬅️ Back",
            )
            admin_button_text = admin_translate(
                "country_view",
                "admin_button",
                default="🏠 Admin",
            )
            reply_markup = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=back_text,
                            callback_data="admin:check_country:list:back",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=admin_button_text,
                            callback_data="admin:panel:back",
                        )
                    ],
                ]
            )
            await query.edit_message_text(
                description,
                parse_mode=ParseMode.HTML,
                reply_markup=reply_markup,
            )
            return
        return

    if stage == "detail":
        state.update({"stage": "list"})
        page = state.get("page", 0)
        await _show_country_list(
            query,
            context,
            db,
            page=page,
            prefix="admin:check_country:list",
            back_callback="admin:panel:back",
            prompt=prompt,
        )
        return

    await query.answer()


def _war_admin_state(context) -> Dict[str, Any]:
    state = _admin_state(context)
    return state.setdefault("wars_state", {})


async def _render_wars_overview(
    query, translate: Translator, db: Database, message_prefix: str = ""
) -> None:
    wars = db.list_wars()
    active = [war for war in wars if war.get("ended_at") is None]
    ended = [war for war in wars if war.get("ended_at") is not None]
    lines = [translate("wars", "overview_title", default="<b>Wars</b>")]
    if message_prefix:
        lines.append(message_prefix)
    if active:
        lines.append(translate("wars", "active_heading", default="Active:"))
        for war in active:
            label, _ = _war_label_builder(war, translate)
            start = _format_timestamp(war.get("started_at"))
            suffix = f" ({start})" if start else ""
            lines.append(f"{label}{suffix}")
    else:
        lines.append(translate("wars", "no_active", default="No active wars."))
    if ended:
        lines.append(translate("wars", "ended_heading", default="Ended:"))
        for war in ended[-5:]:
            label, _ = _war_label_builder(war, translate)
            end_time = _format_timestamp(war.get("ended_at"))
            suffix = f" ({end_time})" if end_time else ""
            lines.append(f"{label}{suffix}")
    await query.edit_message_text(
        "\n".join(lines),
        parse_mode=ParseMode.HTML,
        reply_markup=wars_admin_keyboard(translate),
    )


def _war_label_builder(entry: Mapping[str, Any], translate: Optional[Translator] = None) -> Tuple[str, str]:
    countries = entry.get("countries", []) if isinstance(entry, Mapping) else []
    label = " vs ".join(countries) if countries else (
        translate("wars", "unknown", default="Unknown") if translate else "Unknown"
    )
    prefix = "🕊️" if entry.get("ended_at") else "⚔️"
    key = entry.get("key") or "|".join(sorted(countries))
    return f"{prefix} {label}", key


async def _show_active_war_list(
    query,
    context,
    db: Database,
    *,
    page: int,
    prefix: str,
    back_callback: str,
    prompt: str,
    translate: Translator,
) -> None:
    active_wars = [war for war in db.list_wars(include_inactive=False)]
    keyboard = _build_list_keyboard(
        context,
        active_wars,
        page,
        prefix=prefix,
        back_callback=back_callback,
        label_builder=lambda war: _war_label_builder(war, translate),
        empty_label=translate("wars", "no_active", default="No active wars."),
        token_prefix="w",
        translate=translate,
    )
    await query.edit_message_text(prompt, parse_mode=ParseMode.HTML, reply_markup=keyboard)


async def _admin_wars_start(
    query, params: List[str], context, db: Database, translate: Translator
) -> None:
    wars_state = _war_admin_state(context)
    wars_state["translator"] = translate
    prefix_first = "admin:wars:start:first"
    prefix_second = "admin:wars:start:second"
    prompt_first = translate("wars", "select_first", default="Choose the first belligerent:")
    prompt_second = translate(
        "wars", "select_second", default="Choose the opposing country:"
    )
    if not params:
        wars_state.clear()
        wars_state.update({"stage": "first", "page_first": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix=prefix_first,
            back_callback="admin:wars",
            prompt=prompt_first,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "first":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            wars_state["page_first"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix_first,
                back_callback="admin:wars",
                prompt=prompt_first,
                translate=translate,
            )
            return
        if len(params) > 2 and params[1] == "select":
            token = params[2]
            country_name = _resolve_keyboard_token(context, prefix_first, token)
            if not country_name:
                await query.answer(
                    translate("wars", "country_unavailable", default="Country unavailable"),
                    show_alert=True,
                )
                return
            wars_state["first"] = country_name
            wars_state["page_second"] = 0
            snapshot = db.snapshot()
            available = [
                entry
                for entry in _sorted_countries(snapshot)
                if entry.get("name") != country_name
            ]
            wars_state["available_second"] = available
            await _show_country_list(
                query,
                context,
                db,
                page=0,
                prefix=prefix_second,
                back_callback="admin:wars:start:first",
                prompt=prompt_second,
                translate=translate,
                countries_override=available,
            )
            return

    if stage == "second":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            wars_state["page_second"] = page
            available = wars_state.get("available_second")
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix_second,
                back_callback="admin:wars:start:first",
                prompt=prompt_second,
                translate=translate,
                countries_override=available,
            )
            return
        if len(params) > 2 and params[1] == "select":
            token = params[2]
            country_name = _resolve_keyboard_token(context, prefix_second, token)
            if not country_name:
                await query.answer(
                    translate("wars", "country_unavailable", default="Country unavailable"),
                    show_alert=True,
                )
                return
            wars_state["second"] = country_name
            first = wars_state.get("first")
            if not first:
                await query.answer()
                return
            prompt = translate(
                "wars",
                "confirm_start",
                default="Start war between {a} and {b}?",
                a=first,
                b=country_name,
            )
            decisions_label = translate(
                "wars",
                "include_decisions",
                default="Start and record current control decisions",
            )
            plain_label = translate(
                "wars",
                "without_decisions",
                default="Start without decision markers",
            )
            keyboard = InlineKeyboardMarkup(
                [
                    [
                        InlineKeyboardButton(
                            text=decisions_label,
                            callback_data="admin:wars:start:confirm:decisions",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=plain_label,
                            callback_data="admin:wars:start:confirm:plain",
                        )
                    ],
                    [
                        InlineKeyboardButton(
                            text=translate("general", "back", default="⬅️ Back"),
                            callback_data="admin:wars:start:first",
                        )
                    ],
                ]
            )
            await query.edit_message_text(prompt, reply_markup=keyboard)
            return

    if stage == "confirm" and len(params) > 1:
        first = wars_state.get("first")
        second = wars_state.get("second")
        if not first or not second:
            await query.answer(
                translate("wars", "selection_missing", default="Selection missing."),
                show_alert=True,
            )
            return
        include_decisions = params[1] == "decisions"
        markers: Optional[Dict[str, Dict[str, Any]]] = None
        if include_decisions:
            choices = db.get_control_decision_choices()
            markers = {
                country: choice
                for country, choice in choices.items()
                if country in {first, second}
            }
        db.start_war(
            first,
            second,
            started_by=query.from_user.id if query and query.from_user else None,
            start_decisions=markers,
        )
        wars_state.clear()
        await _render_wars_overview(
            query,
            translate,
            db,
            message_prefix=translate(
                "wars", "started_success", default="War started successfully."
            ),
        )
        return

    await query.answer()


async def _admin_wars_end(
    query, params: List[str], context, db: Database, translate: Translator
) -> None:
    wars_state = _war_admin_state(context)
    wars_state["translator"] = translate
    prefix = "admin:wars:end:list"
    prompt = translate("wars", "select_end", default="Select a war to end:")
    stage = params[0] if params else "list"
    tail = params[1:] if params else []
    if stage == "list":
        if tail and tail[0] == "page" and len(tail) > 1:
            try:
                page = int(tail[1])
            except ValueError:
                page = 0
            wars_state["page"] = page
            await _show_active_war_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix,
                back_callback="admin:wars",
                prompt=prompt,
                translate=translate,
            )
            return
        if tail and tail[0] == "select" and len(tail) > 1:
            token = tail[1]
        else:
            page = wars_state.get("page", 0)
            await _show_active_war_list(
                query,
                context,
                db,
                page=page,
                prefix=prefix,
                back_callback="admin:wars",
                prompt=prompt,
                translate=translate,
            )
            return
    elif stage == "select" and tail:
        token = tail[0]
    else:
        token = None

    if token:
        war_key = _resolve_keyboard_token(context, prefix, token)
        if not war_key:
            await query.answer(
                translate("wars", "war_unavailable", default="War unavailable."),
                show_alert=True,
            )
            return
        wars_state["selected_war"] = war_key
        war_entry = db.get_war_by_key(war_key)
        countries = war_entry.get("countries", []) if war_entry else []
        if len(countries) != 2:
            await query.answer(
                translate("wars", "war_unavailable", default="War unavailable."),
                show_alert=True,
            )
            return
        prompt = translate(
            "wars",
            "confirm_end",
            default="End war between {a} and {b}?",
            a=countries[0],
            b=countries[1],
        )
        keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate(
                            "wars",
                            "end_with_decisions",
                            default="End and record control decisions",
                        ),
                        callback_data=f"admin:wars:end:confirm:{war_key}:decisions",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate("wars", "end_plain", default="End without markers"),
                        callback_data=f"admin:wars:end:confirm:{war_key}:plain",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate("general", "back", default="⬅️ Back"),
                        callback_data="admin:wars:end:list",
                    )
                ],
            ]
        )
        await query.edit_message_text(prompt, reply_markup=keyboard)
        return

    if params[0] == "confirm" and len(params) > 2:
        war_key = params[1]
        mode = params[2]
        war_entry = db.get_war_by_key(war_key)
        if not war_entry:
            await query.answer(
                translate("wars", "war_unavailable", default="War unavailable."),
                show_alert=True,
            )
            return
        markers: Optional[Dict[str, Dict[str, Any]]] = None
        if mode == "decisions":
            choices = db.get_control_decision_choices()
            countries = war_entry.get("countries", [])
            markers = {
                country: choice
                for country, choice in choices.items()
                if country in countries
            }
        db.end_war(
            war_entry["countries"][0],
            war_entry["countries"][1],
            ended_by=query.from_user.id if query and query.from_user else None,
            end_decisions=markers,
            reason="admin_panel",
        )
        wars_state.clear()
        await _render_wars_overview(
            query,
            translate,
            db,
            message_prefix=translate(
                "wars", "ended_success", default="War ended successfully."
            ),
        )
        return

    await query.answer()


async def _admin_wars(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    translate = _admin_translator(context, query.from_user.id if query else None)
    wars_state = _war_admin_state(context)
    wars_state["translator"] = translate
    if not params:
        wars_state.clear()
        await _render_wars_overview(query, translate, db)
        return

    action = params[0]
    if action == "start":
        await _admin_wars_start(query, params[1:], context, db, translate)
        return
    if action == "end":
        await _admin_wars_end(query, params[1:], context, db, translate)
        return
    await query.answer()


async def _render_national_goal_detail(
    context,
    translate: Translator,
    db: Database,
    country: str,
    *,
    query=None,
    message_context: Optional[Dict[str, int]] = None,
    user_message=None,
) -> None:
    snapshot = db.snapshot()
    record = snapshot.get("countries", {}).get(country)
    if not isinstance(record, dict):
        if query:
            await query.answer(
                translate(
                    "admin_national_goal",
                    "country_unavailable",
                    default="Country no longer available.",
                ),
                show_alert=True,
            )
        return

    flag = record.get("flag", "🏳️")
    goal_heading = translate(
        "country", "national_goal_heading", default="National Goal"
    )
    none_label = translate("general", "none", default="None")
    goal_value = record.get("national_goal") or ""
    goal_text = _render_stored_text(goal_value) if goal_value else none_label
    detail_text = translate(
        "admin_national_goal",
        "detail_text",
        default=(
            "{flag} <b>{country}</b>\n\n<b>{goal_heading}</b>: {goal}"
        ),
        flag=escape(flag),
        country=escape(country),
        goal_heading=goal_heading,
        goal=goal_text,
    )
    edit_label = translate(
        "admin_national_goal", "edit_button", default="✏️ Edit goal"
    )
    back_label = translate("general", "back", default="⬅️ Back")
    admin_label = translate("country_view", "admin_button", default="🏠 Admin")
    markup = InlineKeyboardMarkup(
        [
            [InlineKeyboardButton(text=edit_label, callback_data="admin:national_goal:edit")],
            [
                InlineKeyboardButton(
                    text=back_label, callback_data="admin:national_goal:country:back"
                )
            ],
            [InlineKeyboardButton(text=admin_label, callback_data="admin:panel:back")],
        ]
    )

    if query is not None:
        await query.edit_message_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context.get("chat_id"),
            message_id=message_context.get("message_id"),
            text=detail_text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if user_message is not None:
        await user_message.reply_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )


async def _render_country_description_detail(
    context,
    translate: Translator,
    db: Database,
    country: str,
    *,
    query=None,
    message_context: Optional[Dict[str, int]] = None,
    user_message=None,
) -> None:
    snapshot = db.snapshot()
    record = snapshot.get("countries", {}).get(country)
    if not isinstance(record, dict):
        if query:
            await query.answer(
                translate(
                    "admin_country_description",
                    "country_unavailable",
                    default="Country no longer available.",
                ),
                show_alert=True,
            )
        return

    flag = record.get("flag", "🏳️")
    description_heading = translate(
        "country", "description_heading", default="Description"
    )
    none_label = translate("general", "none", default="None")
    description_value = record.get("description") or ""
    description_text = (
        _render_stored_text(description_value, allow_markdown=True)
        if description_value
        else none_label
    )
    detail_text = translate(
        "admin_country_description",
        "detail_text",
        default=(
            "{flag} <b>{country}</b>\n\n<b>{description_heading}</b>:\n{description}"
        ),
        flag=escape(flag),
        country=escape(country),
        description_heading=description_heading,
        description=description_text,
    )
    edit_label = translate(
        "admin_country_description", "edit_button", default="✏️ Edit description"
    )
    back_label = translate("general", "back", default="⬅️ Back")
    admin_label = translate("country_view", "admin_button", default="🏠 Admin")
    markup = InlineKeyboardMarkup(
        [
            [
                InlineKeyboardButton(
                    text=edit_label, callback_data="admin:country_description:edit"
                )
            ],
            [
                InlineKeyboardButton(
                    text=back_label,
                    callback_data="admin:country_description:country:back",
                )
            ],
            [InlineKeyboardButton(text=admin_label, callback_data="admin:panel:back")],
        ]
    )

    if query is not None:
        await query.edit_message_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )
        return
    if message_context:
        await context.bot.edit_message_text(
            chat_id=message_context.get("chat_id"),
            message_id=message_context.get("message_id"),
            text=detail_text,
            parse_mode=ParseMode.HTML,
            reply_markup=markup,
        )
        return
    if user_message is not None:
        await user_message.reply_text(
            detail_text, parse_mode=ParseMode.HTML, reply_markup=markup
        )


async def _admin_national_goal(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    prompt = translate(
        "admin_national_goal",
        "prompt_country",
        default="Select a country to view or edit its national goal:",
    )
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "national_goal", "stage": "country", "page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:national_goal:country",
            back_callback="admin:panel:back",
            prompt=prompt,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:national_goal:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:national_goal:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:national_goal:country", token
            )
            if not country_name:
                await query.answer(
                    translate(
                        "admin_national_goal",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            state.update({"stage": "detail", "country": country_name})
            _store_message_context(state, query)
            await _render_national_goal_detail(
                context, translate, db, country_name, query=query
            )
            return
        return

    if stage == "edit":
        country_name = state.get("country")
        if not country_name:
            await query.answer(
                translate(
                    "admin_national_goal",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        current_goal = (
            snapshot.get("countries", {})
            .get(country_name, {})
            .get("national_goal", "")
        )
        current_display = (
            escape(current_goal)
            if current_goal
            else translate("general", "none", default="None")
        )
        header = translate(
            "admin_national_goal",
            "input_header",
            default=(
                "Enter a national goal for <b>{country}</b> (current: {current}).\n"
                "Send an empty message to clear the goal."
            ),
            country=escape(country_name),
            current=current_display,
        )
        state.update(
            {
                "stage": "detail",
                "input_header": header,
                "input_back_callback": "admin:national_goal:country:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "national_goal", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_country_description(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    prompt = translate(
        "admin_country_description",
        "prompt",
        default="Select a country to view or edit its description:",
    )
    if not params or not params[0]:
        state.clear()
        state.update({"flow": "country_description", "stage": "country", "page": 0})
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:country_description:country",
            back_callback="admin:panel:back",
            prompt=prompt,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:country_description:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:country_description:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:country_description:country", token
            )
            if not country_name:
                await query.answer(
                    translate(
                        "admin_country_description",
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            state.update({"stage": "detail", "country": country_name})
            _store_message_context(state, query)
            await _render_country_description_detail(
                context, translate, db, country_name, query=query
            )
            return
        return

    if stage == "edit":
        country_name = state.get("country")
        if not country_name:
            await query.answer(
                translate(
                    "admin_country_description",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        current_description = (
            snapshot.get("countries", {})
            .get(country_name, {})
            .get("description", "")
        )
        current_display = (
            escape(current_description)
            if current_description
            else translate("general", "none", default="None")
        )
        header = translate(
            "admin_country_description",
            "input_header",
            default=(
                "Enter a description for <b>{country}</b> (current: {current}).\n"
                "Send an empty message to clear the description."
            ),
            country=escape(country_name),
            current=current_display,
        )
        state.update(
            {
                "stage": "detail",
                "input_header": header,
                "input_back_callback": "admin:country_description:country:back",
                "input_cancel_callback": "admin:panel:back",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "country_description", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_add_admin(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id)
    state["translator"] = translate
    existing_admins = _role_active_ids("admin", config, db)
    locked_admins = _role_locked_ids("admin", config, db)
    prompt = translate(
        "admin_add_admin",
        "prompt",
        default=(
            "Manage admin access (🛡️ = admin). Tap a player to add or remove admin rights."
        ),
    )
    manual_label = translate(
        "admin_add_admin", "manual_entry_button", default="✍️ Enter ID"
    )
    back_label = translate(
        "admin_add_admin", "back_button", default="⬅️ Back"
    )

    if not params or not params[0]:
        state.clear()
        state.update({"flow": "add_admin", "page": 0})
        state["translator"] = translate
        snapshot = db.snapshot()
        players = _sorted_players(snapshot)
        keyboard = _build_player_keyboard(
            players,
            page=0,
            prefix="admin:add_admin:list",
            back_callback="admin:panel:back",
            include_manual=True,
            highlight_ids=existing_admins,
            manual_label=manual_label,
            back_label=back_label,
            translate=translate,
        )
        await query.edit_message_text(
            prompt,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )
        return

    stage = params[0]
    if stage == "list":
        snapshot = db.snapshot()
        players = _sorted_players(snapshot)
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["page"] = page
            keyboard = _build_player_keyboard(
                players,
                page=page,
                prefix="admin:add_admin:list",
                back_callback="admin:panel:back",
                include_manual=True,
                highlight_ids=existing_admins,
                manual_label=manual_label,
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            try:
                user_id = int(params[2])
            except ValueError:
                await query.answer(
                    translate(
                        "admin_add_admin",
                        "invalid_player_alert",
                        default="Invalid player",
                    ),
                    show_alert=True,
                )
                return
            if user_id in locked_admins:
                await query.answer(
                    translate(
                        "admin_add_admin",
                        "locked_admin_alert",
                        default="This admin entry cannot be removed.",
                    ),
                    show_alert=True,
                )
                return
            await _apply_admin_promotion(
                context, config, db, user_id, query=query, toggle=True
            )
            return
        if len(params) > 1 and params[1] == "manual":
            header = translate(
                "admin_add_admin",
                "manual_entry_header",
                default="Enter the Telegram user ID to toggle admin rights.",
            )
            state.update(
                {
                    "stage": "manual",
                    "input_header": header,
                    "input_back_callback": "admin:add_admin:list:back",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            state["translator"] = translate
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "add_admin_manual",
                    "input_type": "int",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if len(params) > 1 and params[1] == "back":
            state["stage"] = "list"
            state["translator"] = translate
            _clear_awaiting_input(context)
            keyboard = _build_player_keyboard(
                players,
                page=state.get("page", 0),
                prefix="admin:add_admin:list",
                back_callback="admin:panel:back",
                include_manual=True,
                highlight_ids=existing_admins,
                manual_label=manual_label,
                back_label=back_label,
                translate=translate,
            )
            await query.edit_message_text(
                prompt,
                parse_mode=ParseMode.HTML,
                reply_markup=keyboard,
            )
            return
        return

    if stage == "manual":
        header = state.get("input_header")
        if not header:
            header = translate(
                "admin_add_admin",
                "manual_entry_header",
                default="Enter the Telegram user ID to grant admin rights.",
            )
            state["input_header"] = header
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_next_move(query, context, config: BotConfig, db: Database) -> None:
    await perform_next_move(context, config, db)
    message = query.message
    chat_id = message.chat_id if message else query.from_user.id
    translate = _get_translator(context, query.from_user.id)
    sysadmin_user = is_sysadmin(query.from_user.id, config, db)
    try:
        if message:
            await message.delete()
    except Exception:
        pass
    await context.bot.send_message(
        chat_id=chat_id,
        text=translate(
            "admin",
            "next_move_executed",
            default="Next move executed for all countries.",
        ),
    )
    await context.bot.send_message(
        chat_id=chat_id,
        text=_welcome_intro_text(translate),
        parse_mode=ParseMode.HTML,
        reply_markup=main_menu(
            is_admin(query.from_user.id, config, db),
            translate,
            is_sysadmin=sysadmin_user,
        ),
    )


async def _render_control_decision_list(
    context,
    state: Dict,
    db: Database,
    country: str,
    *,
    highlight: Optional[str] = None,
    query=None,
) -> None:
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    snapshot = db.snapshot()
    emoji_map = _resource_emojis(context)
    decisions = db.list_control_decisions(country)
    move_number = _current_move_number(snapshot)
    selection = snapshot.get("control_decision_choices", {}).get(country)
    history_entry = snapshot.get("control_decision_history", {}).get(country, {})
    usage_counts = _control_decision_usage_counts(history_entry)
    selected_number: Optional[int] = None
    if selection and int(selection.get("move", 0)) == move_number:
        try:
            selected_number = int(selection.get("number"))
        except (TypeError, ValueError):
            selected_number = None

    lines: List[str] = []
    if decisions:
        for entry in decisions:
            number = entry.get("number")
            name = escape(str(entry.get("name", number)))
            description = _render_stored_text(entry.get("description", ""))
            status = translate(
                "control_decisions",
                "status_enabled" if entry.get("enabled", True) else "status_disabled",
                default="Enabled" if entry.get("enabled", True) else "Disabled",
            )
            status_line = translate(
                "control_decisions",
                "status_line",
                default="Status: {status}",
                status=escape(status),
            )
            remaining = _control_decision_uses_remaining(entry, usage_counts)
            if remaining is None:
                uses_text = translate(
                    "control_decisions",
                    "uses_unlimited",
                    default="Unlimited",
                )
                uses_line = translate(
                    "control_decisions",
                    "uses_line_unlimited",
                    default="Uses: {uses}",
                    uses=escape(uses_text),
                )
            else:
                try:
                    number_value = int(number)
                except (TypeError, ValueError):
                    number_value = None
                used_count = usage_counts.get(number_value, 0) if number_value is not None else 0
                max_uses = _control_decision_max_uses(entry)
                uses_line = translate(
                    "control_decisions",
                    "uses_line",
                    default="Uses: {used}/{max}",
                    used=used_count,
                    max=max_uses,
                )
            changes_text = escape(
                _format_decision_changes(
                    entry.get("resource_changes", {}),
                    entry.get("global_changes", {}),
                    _normalise_country_resource_changes(
                        entry.get("country_resource_changes")
                    ),
                    emoji_map,
                    translate,
                )
            )
            selected_flag = (
                f" {_control_decision_player_status_icon(translate, 'selected')}"
                if selected_number == number
                else ""
            )
            lines.append(
                (
                    f"<b>#{number}</b> {name}{selected_flag}\n{description}\n"
                    f"{status_line}\n{uses_line}\n<code>{changes_text}</code>"
                )
            )
    else:
        lines.append(
            translate(
                "control_decisions",
                "none_available",
                default="No control decisions configured for this country.",
            )
        )

    header = translate(
        "control_decisions",
        "admin_header",
        default="Control decisions for <b>{country}</b> (move {move}).",
        country=escape(country),
        move=move_number,
    )
    text = header
    if highlight:
        text += f"\n\n{highlight}"
    text += "\n\n" + "\n\n".join(lines)
    keyboard = control_decision_admin_keyboard(
        decisions,
        back_callback="admin:panel:back",
        country_callback="admin:control_decisions:country:back",
        translate=translate,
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
            chat_id=message_context.get("chat_id"),
            message_id=message_context.get("message_id"),
            text=text,
            parse_mode=ParseMode.HTML,
            reply_markup=keyboard,
        )


async def _admin_control_decisions(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "control_decisions", key, default=default, **kwargs
    )

    prompt = tr(
        "prompt_country_admin",
        default="Select a country to manage control decisions:",
    )

    if not params or not params[0]:
        state.clear()
        state.update(
            {"flow": "control_decisions", "stage": "country", "country_page": 0}
        )
        await _show_country_list(
            query,
            context,
            db,
            page=0,
            prefix="admin:control_decisions:country",
            back_callback="admin:panel:back",
            prompt=prompt,
            translate=translate,
        )
        return

    stage = params[0]
    if stage == "country":
        state.setdefault("flow", "control_decisions")
        if len(params) > 1 and params[1] == "page" and len(params) > 2:
            try:
                page = int(params[2])
            except ValueError:
                page = 0
            state["country_page"] = page
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:control_decisions:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "back":
            page = state.get("country_page", 0)
            await _show_country_list(
                query,
                context,
                db,
                page=page,
                prefix="admin:control_decisions:country",
                back_callback="admin:panel:back",
                prompt=prompt,
                translate=translate,
            )
            return
        if len(params) > 1 and params[1] == "select" and len(params) > 2:
            token = params[2]
            country_name = _resolve_keyboard_token(
                context, "admin:control_decisions:country", token
            )
            if not country_name:
                await query.answer(
                    tr(
                        "country_unavailable",
                        default="Country not available.",
                    ),
                    show_alert=True,
                )
                return
            state.update({"flow": "control_decisions", "stage": "list", "country": country_name})
            await _render_control_decision_list(context, state, db, country_name, query=query)
            return
        return

    country = state.get("country")
    if not country:
        await query.answer(
            tr("country_missing", default="Country selection expired."), show_alert=True
        )
        state.clear()
        await _admin_control_decisions(query, [], context, config, db)
        return

    if stage == "add":
        number = db.next_control_decision_number(country)
        state["pending_decision"] = {"number": number}
        header = tr(
            "prompt_name",
            default="Enter a name for decision #{number}.",
            number=number,
        )
        state.update(
            {
                "input_header": header,
                "input_back_callback": "admin:control_decisions:country:back",
                "input_cancel_callback": "admin:panel:back",
                "flow": "control_decisions",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "control_decision_name", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "edit" and len(params) > 1:
        try:
            number = int(params[1])
        except ValueError:
            number = None
        decisions = db.list_control_decisions(country)
        decision = next(
            (entry for entry in decisions if int(entry.get("number", -1)) == number),
            None,
        )
        if decision is None:
            await query.answer(
                tr("selection_failed", default="Decision not available."),
                show_alert=True,
            )
            return
        state["pending_decision"] = dict(decision)
        header = tr(
            "prompt_name_edit",
            default="Update the name for decision #{number} (current: {name}).",
            number=decision.get("number"),
            name=escape(str(decision.get("name", ""))),
        )
        state.update(
            {
                "input_header": header,
                "input_back_callback": "admin:control_decisions:country:back",
                "input_cancel_callback": "admin:panel:back",
                "flow": "control_decisions",
            }
        )
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "control_decision_name", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if stage == "changes":
        action = params[1] if len(params) > 1 else "editor"
        pending = state.get("pending_decision") or {}
        pending.setdefault("resource_changes", {})
        pending.setdefault("global_changes", {})
        pending.setdefault("country_resource_changes", {})
        pending.setdefault("conditions", [])
        state["pending_decision"] = pending
        if action in {"editor", "back"}:
            await _render_control_decision_changes_editor(context, state, db, query=query)
            return
        if action == "conditions":
            header = translate(
                "control_decisions",
                "prompt_conditions",
                default=(
                    "Enter conditions (one per line). Formatting rules: "
                    "operators <code>&gt;=</code>, <code>&lt;=</code>, <code>==</code>, "
                    "<code>!=</code>, <code>&gt;</code>, <code>&lt;</code>; globals use "
                    "<code>global.&lt;name&gt;</code>; country resources use "
                    "<code>&lt;country&gt;.&lt;resource&gt;</code> (country name must match "
                    "configured country names, case-insensitive); resource names are "
                    "case-insensitive and spaces/hyphens are treated as underscores by "
                    "<code>_normalise_condition_key</code> (e.g., <code>Heavy Industry</code>, "
                    "<code>heavy-industry</code>, <code>heavy_industry</code>). Examples: "
                    "<code>At war</code>, <code>At war with X</code>, "
                    "<code>global.tension &gt;= 3</code>, <code>oil &gt; 10</code>, "
                    "<code>country1.oil &gt; country2.oil</code>. "
                    "Send <code>none</code> to clear."
                ),
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:control_decisions:changes:editor",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "control_decision_conditions",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "resource":
            snapshot = db.snapshot()
            resources = sorted(_collect_tradable_resource_candidates(config, snapshot))
            await _render_control_decision_change_options(
                context,
                state,
                resources,
                scope="resource",
                back_callback="admin:control_decisions:changes:editor",
                query=query,
            )
            return
        if action == "global":
            snapshot = db.snapshot()
            globals_list = sorted(snapshot.get("global_variables", {}).keys())
            await _render_control_decision_change_options(
                context,
                state,
                globals_list,
                scope="global",
                back_callback="admin:control_decisions:changes:editor",
                query=query,
            )
            return
        if action == "country":
            snapshot = db.snapshot()
            countries = sorted(snapshot.get("countries", {}).keys())
            await _render_control_decision_change_options(
                context,
                state,
                countries,
                scope="country",
                back_callback="admin:control_decisions:changes:editor",
                query=query,
            )
            return
        if action in {"resource_select", "global_select"} and len(params) > 2:
            token = params[2]
            scope = "resource" if action == "resource_select" else "global"
            token_namespace = f"admin:control_decisions:changes:{scope}"
            target = _resolve_keyboard_token(context, token_namespace, token)
            if not target:
                await query.answer(
                    tr(
                        "changes_target_missing",
                        default="Selection expired.",
                    ),
                    show_alert=True,
                )
                return
            state["decision_change_scope"] = scope
            state["decision_change_target"] = target
            state["decision_change_country"] = None
            label = _decision_change_label(
                "global" if scope == "global" else "resource",
                target,
                _resource_emojis(context),
                translate,
            )
            highlight = translate(
                "control_decisions",
                "changes_selected_highlight",
                default="Selected {label}.",
                label=escape(label),
            )
            await _render_control_decision_changes_editor(
                context, state, db, query=query, highlight=highlight
            )
            return
        if action == "country_select" and len(params) > 2:
            token = params[2]
            scope = "country"
            token_namespace = f"admin:control_decisions:changes:{scope}"
            target_country = _resolve_keyboard_token(context, token_namespace, token)
            if not target_country:
                await query.answer(
                    tr(
                        "changes_target_missing",
                        default="Selection expired.",
                    ),
                    show_alert=True,
                )
                return
            state["decision_change_scope"] = "country_resource"
            state["decision_change_country"] = target_country
            state["decision_change_target"] = None
            snapshot = db.snapshot()
            resources = sorted(_collect_tradable_resource_candidates(config, snapshot))
            await _render_control_decision_change_options(
                context,
                state,
                resources,
                scope="country_resource",
                country=target_country,
                back_callback="admin:control_decisions:changes:country",
                query=query,
            )
            return
        if action == "country_resource_select" and len(params) > 2:
            token = params[2]
            scope = "country_resource"
            token_namespace = f"admin:control_decisions:changes:{scope}"
            target = _resolve_keyboard_token(context, token_namespace, token)
            if not target:
                await query.answer(
                    tr(
                        "changes_target_missing",
                        default="Selection expired.",
                    ),
                    show_alert=True,
                )
                return
            state["decision_change_scope"] = scope
            state["decision_change_target"] = target
            label = _decision_change_label(
                scope,
                target,
                _resource_emojis(context),
                translate,
                country=state.get("decision_change_country"),
            )
            highlight = translate(
                "control_decisions",
                "changes_selected_highlight",
                default="Selected {label}.",
                label=escape(label),
            )
            await _render_control_decision_changes_editor(
                context, state, db, query=query, highlight=highlight
            )
            return
        if action == "adjust" and len(params) > 2:
            delta_text = params[2]
            scope = state.get("decision_change_scope")
            target = state.get("decision_change_target")
            if scope not in {"resource", "global", "country_resource"} or not target:
                await query.answer(
                    tr(
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    ),
                    show_alert=True,
                )
                return
            try:
                delta_value = int(delta_text)
            except ValueError:
                await query.answer()
                return
            if scope == "country_resource":
                key = "country_resource_changes"
                target_country = state.get("decision_change_country")
                if not target_country:
                    await query.answer(
                        tr(
                            "changes_selection_required",
                            default="Select a resource, country resource, or global variable first.",
                        ),
                        show_alert=True,
                    )
                    return
                changes = pending.get(key, {}).get(target_country, {})
            else:
                key = "resource_changes" if scope == "resource" else "global_changes"
                changes = pending.get(key, {})
            current_value = int(changes.get(target, 0))
            new_value = current_value + delta_value
            if new_value == 0:
                changes.pop(target, None)
            else:
                changes[target] = new_value
            if scope == "country_resource":
                country_changes = pending.get(key, {})
                if changes:
                    country_changes[target_country] = changes
                else:
                    country_changes.pop(target_country, None)
                pending[key] = country_changes
            else:
                pending[key] = changes
            state["pending_decision"] = pending
            await _render_control_decision_changes_editor(context, state, db, query=query)
            return
        if action == "set":
            scope = state.get("decision_change_scope")
            target = state.get("decision_change_target")
            if scope not in {"resource", "global", "country_resource"} or not target:
                await query.answer(
                    tr(
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    ),
                    show_alert=True,
                )
                return
            if scope == "country_resource":
                key = "country_resource_changes"
                target_country = state.get("decision_change_country")
                if not target_country:
                    await query.answer(
                        tr(
                            "changes_selection_required",
                            default="Select a resource, country resource, or global variable first.",
                        ),
                        show_alert=True,
                    )
                    return
                changes = pending.get(key, {}).get(target_country, {})
            else:
                key = "resource_changes" if scope == "resource" else "global_changes"
                changes = pending.get(key, {})
            current_value = int(changes.get(target, 0))
            label = _decision_change_label(
                scope,
                target,
                _resource_emojis(context),
                translate,
                country=state.get("decision_change_country"),
            )
            header = translate(
                "control_decisions",
                "changes_set_prompt",
                default="Set the delta for {label} (current: {delta}).",
                label=escape(label),
                delta=_decision_change_delta_text(current_value),
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:control_decisions:changes:editor",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "control_decision_change_value",
                    "input_type": "int",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "remove":
            scope = state.get("decision_change_scope")
            target = state.get("decision_change_target")
            if scope not in {"resource", "global", "country_resource"} or not target:
                await query.answer(
                    tr(
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    ),
                    show_alert=True,
                )
                return
            if scope == "country_resource":
                key = "country_resource_changes"
                target_country = state.get("decision_change_country")
                if not target_country:
                    await query.answer(
                        tr(
                            "changes_selection_required",
                            default="Select a resource, country resource, or global variable first.",
                        ),
                        show_alert=True,
                    )
                    return
                changes = pending.get(key, {}).get(target_country, {})
                changes.pop(target, None)
                country_changes = pending.get(key, {})
                if changes:
                    country_changes[target_country] = changes
                else:
                    country_changes.pop(target_country, None)
                pending[key] = country_changes
            else:
                key = "resource_changes" if scope == "resource" else "global_changes"
                changes = pending.get(key, {})
                changes.pop(target, None)
                pending[key] = changes
            state["pending_decision"] = pending
            await _render_control_decision_changes_editor(context, state, db, query=query)
            return
        if action == "text":
            header = state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_changes",
                    default="Enter changes for resources and global variables.",
                ),
            )
            state.update(
                {
                    "input_header": header,
                    "input_back_callback": "admin:control_decisions:changes:editor",
                    "input_cancel_callback": "admin:panel:back",
                }
            )
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "control_decision_changes",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "done":
            state.update({"flow": "control_decisions", "stage": "uses"})
            await _prompt_control_decision_uses(context, state, query=query)
            return
        await query.answer()
        return

    if stage == "toggle" and len(params) > 1:
        try:
            number = int(params[1])
        except ValueError:
            number = None
        decisions = db.list_control_decisions(country)
        decision = next(
            (entry for entry in decisions if int(entry.get("number", -1)) == number),
            None,
        )
        if decision is None:
            await query.answer(
                tr("selection_failed", default="Decision not available."),
                show_alert=True,
            )
            return
        updated = dict(decision)
        updated["enabled"] = not bool(decision.get("enabled", True))
        saved = db.upsert_control_decision(country, updated)
        highlight = tr(
            "toggle_enabled" if saved.get("enabled", True) else "toggle_disabled",
            default=(
                "<i>Decision #{number} enabled.</i>"
                if saved.get("enabled", True)
                else "<i>Decision #{number} disabled.</i>"
            ),
            number=saved.get("number"),
        )
        state.update({"flow": "control_decisions", "stage": "list"})
        await _render_control_decision_list(
            context, state, db, country, highlight=highlight, query=query
        )
        return

    if stage == "delete" and len(params) > 1:
        try:
            number = int(params[1])
        except ValueError:
            number = None
        if number is None:
            await query.answer(
                tr("invalid_selection", default="Invalid decision selection."),
                show_alert=True,
            )
            return
        removed = db.delete_control_decision(country, number)
        highlight = (
            tr("deleted", default="<i>Decision #{number} removed.</i>", number=number)
            if removed
            else tr("selection_failed", default="Unable to remove that decision.")
        )
        state["flow"] = "control_decisions"
        state["stage"] = "list"
        await _render_control_decision_list(
            context, state, db, country, highlight=highlight, query=query
        )
        return

    await query.answer()


async def _apply_control_decision_name(
    context, db: Database, name_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    name = name_text.strip()
    if not name:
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
            state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_name",
                    default="Enter a name for the decision.",
                ),
            ),
        )
        return

    pending = state.setdefault("pending_decision", {})
    pending["name"] = name
    description_header = translate(
        "control_decisions",
        "prompt_description",
        default="Enter a description for decision #{number}.",
        number=pending.get("number") or "?",
    )
    state.update(
        {
            "pending_decision": pending,
            "input_header": description_header,
            "input_back_callback": "admin:control_decisions:country:back",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "control_decision_description",
            "input_type": "string",
        },
    )
    await _display_input_prompt(context, state, description_header)


async def _apply_control_decision_description(
    context, db: Database, description_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    pending = state.setdefault("pending_decision", {})
    pending["description"] = description_text.strip()
    state["pending_decision"] = pending
    changes_header = translate(
        "control_decisions",
        "prompt_changes",
        default=(
            "Enter changes as <code>resource:amount</code> or "
            "<code>global.variable:amount</code> pairs separated by commas or new lines."
        ),
    )
    state.update(
        {
            "input_header": changes_header,
            "input_back_callback": "admin:control_decisions:country:back",
            "input_cancel_callback": "admin:panel:back",
            "flow": "control_decisions",
            "stage": "changes",
            "decision_change_scope": None,
            "decision_change_target": None,
        }
    )
    pending.setdefault("resource_changes", {})
    pending.setdefault("global_changes", {})
    pending.setdefault("conditions", [])
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


def _decision_change_label(
    scope: str,
    name: str,
    emoji_map: Optional[Dict[str, str]],
    translate: Optional[Translator],
    *,
    country: Optional[str] = None,
) -> str:
    if scope == "global":
        return f"🌐 {name}"
    if scope == "country_resource":
        country_name = country or "?"
        resource_label = format_resource_label(name, emoji_map, translator=translate)
        return f"{country_name}: {resource_label}"
    return format_resource_label(name, emoji_map, translator=translate)


def _decision_change_delta_text(value: int) -> str:
    prefix = "+" if int(value) >= 0 else ""
    return f"{prefix}{int(value)}"


async def _render_control_decision_changes_editor(
    context,
    state: Dict,
    db: Database,
    *,
    query=None,
    user_message=None,
    highlight: Optional[str] = None,
) -> None:
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if query is not None and getattr(query, "from_user", None):
            user_id = query.from_user.id
        elif user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    pending = state.get("pending_decision") or {}
    pending.setdefault("resource_changes", {})
    pending.setdefault("global_changes", {})
    pending.setdefault("country_resource_changes", {})
    pending.setdefault("conditions", [])
    emoji_map = _resource_emojis(context)
    resource_changes = pending.get("resource_changes", {})
    global_changes = pending.get("global_changes", {})
    country_resource_changes = _normalise_country_resource_changes(
        pending.get("country_resource_changes")
    )
    pending["country_resource_changes"] = country_resource_changes
    state["pending_decision"] = pending
    conditions = _normalise_condition_entries(pending.get("conditions"))
    number = pending.get("number") or "?"
    scope = state.get("decision_change_scope")
    target = state.get("decision_change_target")
    target_country = state.get("decision_change_country")
    selection_line = None
    if scope and target:
        if scope == "country_resource":
            changes = country_resource_changes.get(target_country or "", {})
        else:
            changes = resource_changes if scope == "resource" else global_changes
        current_value = int(changes.get(target, 0))
        label = _decision_change_label(
            scope, target, emoji_map, translate, country=target_country
        )
        selection_line = translate(
            "control_decisions",
            "changes_selected",
            default="Selected: {label} ({delta}).",
            label=escape(label),
            delta=_decision_change_delta_text(current_value),
        )
    header = translate(
        "control_decisions",
        "changes_editor_header",
        default="Edit changes for decision #{number}.",
        number=number,
    )
    instructions = translate(
        "control_decisions",
        "changes_editor_instructions",
        default="Select a resource, country resource, or global variable, then adjust its delta.",
    )
    changes_text = _format_decision_changes(
        resource_changes,
        global_changes,
        country_resource_changes,
        emoji_map,
        translate,
    )
    if conditions:
        condition_labels = [
            _format_control_decision_condition(condition, translate)
            for condition in conditions
        ]
        conditions_summary = ", ".join(escape(condition) for condition in condition_labels)
    else:
        conditions_summary = translate(
            "control_decisions",
            "conditions_none",
            default="None",
        )
    conditions_line = translate(
        "control_decisions",
        "conditions_line",
        default="Conditions: {conditions}",
        conditions=conditions_summary,
    )
    lines = [header]
    if highlight:
        lines.extend(["", highlight])
    if selection_line:
        lines.extend(["", selection_line])
    lines.extend(
        ["", instructions, "", f"<code>{escape(changes_text)}</code>", "", conditions_line]
    )
    text = "\n".join(lines)
    keyboard = control_decision_changes_editor_keyboard(
        has_selection=bool(scope and target),
        translate=translate,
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
    if user_message is not None:
        message = await user_message.reply_text(
            text, parse_mode=ParseMode.HTML, reply_markup=keyboard
        )
        state["message_context"] = {
            "chat_id": message.chat_id,
            "message_id": message.message_id,
        }


async def _render_control_decision_change_options(
    context,
    state: Dict,
    options: Iterable[str],
    *,
    scope: str,
    back_callback: str,
    country: Optional[str] = None,
    query=None,
) -> None:
    translate = state.get("translator") or _admin_translator(
        context, query.from_user.id if query else None
    )
    state["translator"] = translate
    emoji_map = _resource_emojis(context)
    pending = state.get("pending_decision") or {}
    resource_changes = pending.get("resource_changes", {})
    global_changes = pending.get("global_changes", {})
    country_resource_changes = _normalise_country_resource_changes(
        pending.get("country_resource_changes")
    )
    if scope == "resource":
        changes = resource_changes
    elif scope == "global":
        changes = global_changes
    elif scope == "country_resource":
        changes = country_resource_changes.get(country or "", {})
    else:
        changes = {}
    namespace = f"admin:control_decisions:changes:{scope}"
    _reset_keyboard_tokens(state, namespace)
    option_entries: List[Tuple[str, str]] = []
    for name in options:
        if not name:
            continue
        token = _register_keyboard_token(state, namespace, name, prefix="d")
        if scope == "country":
            label = str(name)
        else:
            label = _decision_change_label(
                scope, name, emoji_map, translate, country=country
            )
        delta = changes.get(name)
        if delta is not None:
            label = f"{label} ({_decision_change_delta_text(int(delta))})"
        if (
            (
                scope == "country"
                and state.get("decision_change_country") == name
            )
            or (
                state.get("decision_change_scope") == scope
                and state.get("decision_change_target") == name
                and (scope != "country_resource" or state.get("decision_change_country") == country)
            )
        ):
            label = f"✅ {label}"
        callback_data = f"admin:control_decisions:changes:{scope}_select:{token}"
        option_entries.append((label, callback_data))
    keyboard = control_decision_change_options_keyboard(
        option_entries, back_callback=back_callback, translate=translate
    )
    if scope == "country":
        prompt_key = "changes_select_country_prompt"
        prompt_default = "Select a country to edit."
        text = translate("control_decisions", prompt_key, default=prompt_default)
    elif scope == "country_resource":
        country_label = escape(country or "?")
        text = translate(
            "control_decisions",
            "changes_select_country_resource_prompt",
            default="Select a resource for {country}.",
            country=country_label,
        )
    else:
        text = translate(
            "control_decisions",
            "changes_select_prompt",
            default="Select a {scope} to edit.",
            scope="resource" if scope == "resource" else "global variable",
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


async def _apply_control_decision_change_value(
    context,
    db: Database,
    value: int,
    user_message=None,
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(
        context, user_message.from_user.id if user_message else None
    )
    state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    scope = state.get("decision_change_scope")
    target = state.get("decision_change_target")
    if scope not in {"resource", "global", "country_resource"} or not target:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "changes_selection_required",
                    default="Select a resource, country resource, or global variable first.",
                )
            )
        _clear_awaiting_input(context)
        await _render_control_decision_changes_editor(
            context, state, db, user_message=user_message
        )
        return
    pending = state.get("pending_decision") or {}
    if scope == "country_resource":
        key = "country_resource_changes"
        target_country = state.get("decision_change_country")
        if not target_country:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "control_decisions",
                        "changes_selection_required",
                        default="Select a resource, country resource, or global variable first.",
                    )
                )
            _clear_awaiting_input(context)
            await _render_control_decision_changes_editor(
                context, state, db, user_message=user_message
            )
            return
        country_changes = pending.setdefault(key, {})
        changes = country_changes.setdefault(target_country, {})
        if value == 0:
            changes.pop(target, None)
        else:
            changes[target] = int(value)
        if changes:
            country_changes[target_country] = changes
        else:
            country_changes.pop(target_country, None)
        pending[key] = country_changes
    else:
        key = "resource_changes" if scope == "resource" else "global_changes"
        changes = pending.setdefault(key, {})
        if value == 0:
            changes.pop(target, None)
        else:
            changes[target] = int(value)
        pending[key] = changes
    state["pending_decision"] = pending
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


async def _apply_control_decision_changes(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    pending = state.get("pending_decision") or {}
    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "country_missing",
                    default="Country selection expired.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    parsed = _parse_resource_changes(value_text.strip())
    if parsed is None:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "changes_invalid",
                    default=(
                        "Use the format <code>resource:amount</code> or "
                        "<code>global.variable:amount</code> separated by commas or new lines."
                    ),
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_changes",
                    default="Enter changes for resources and global variables.",
                ),
            ),
        )
        return

    pending["resource_changes"] = parsed.get("resources", {})
    pending["global_changes"] = parsed.get("globals", {})
    number = pending.get("number") or db.next_control_decision_number(country)
    pending["number"] = number
    pending.setdefault("max_uses", 1)
    pending.setdefault("enabled", True)
    state["pending_decision"] = pending
    state.update({"flow": "control_decisions", "stage": "uses"})
    _clear_awaiting_input(context)
    await _prompt_control_decision_uses(
        context, state, query=None, user_message=user_message
    )


async def _apply_control_decision_conditions(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    pending = state.get("pending_decision") or {}
    raw = value_text.strip()
    if raw.lower() in {"none", "clear"}:
        conditions: List[str] = []
    else:
        conditions = [
            entry.strip()
            for entry in re.split(r"[,\n]+", raw)
            if entry.strip()
        ]
    pending["conditions"] = conditions
    state["pending_decision"] = pending
    _clear_awaiting_input(context)
    await _render_control_decision_changes_editor(
        context, state, db, user_message=user_message
    )


async def _apply_control_decision_uses(
    context, db: Database, value: int, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if state.get("flow") != "control_decisions":
        _clear_awaiting_input(context)
        return
    if value < 0:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "uses_invalid",
                    default="Please provide a non-negative integer.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "control_decisions",
                    "prompt_uses",
                    default=(
                        "How many uses should this decision have? "
                        "(current: {uses}, 0 for unlimited)"
                    ),
                    uses=(state.get("pending_decision") or {}).get("max_uses", 1),
                ),
            ),
        )
        return
    pending = state.get("pending_decision") or {}
    pending["max_uses"] = int(value)
    pending.setdefault("enabled", True)
    state["pending_decision"] = pending
    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "control_decisions",
                    "country_missing",
                    default="Country selection expired.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return
    saved = db.upsert_control_decision(country, pending)
    highlight = translate(
        "control_decisions",
        "saved",
        default="<i>Decision #{number} saved.</i>",
        number=saved.get("number"),
    )
    state.update({"flow": "control_decisions", "stage": "list"})
    state.pop("pending_decision", None)
    _clear_awaiting_input(context)
    await _render_control_decision_list(
        context, state, db, country, highlight=highlight, query=None
    )


async def _prompt_control_decision_uses(
    context,
    state: Dict,
    *,
    query=None,
    user_message=None,
) -> None:
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if query is not None and getattr(query, "from_user", None):
            user_id = query.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    pending = state.get("pending_decision") or {}
    if "max_uses" not in pending:
        pending["max_uses"] = 1
    if "enabled" not in pending:
        pending["enabled"] = True
    state["pending_decision"] = pending
    current_uses = pending.get("max_uses", 1)
    header = translate(
        "control_decisions",
        "prompt_uses",
        default=(
            "How many uses should decision #{number} have? "
            "(current: {uses}, 0 for unlimited)"
        ),
        number=pending.get("number") or "?",
        uses=current_uses,
    )
    state.update(
        {
            "input_header": header,
            "input_back_callback": "admin:control_decisions:changes:editor",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "control_decision_uses",
            "input_type": "int",
        },
    )
    if query is not None:
        await _display_input_prompt(context, state, header, query=query)
        return
    await _display_input_prompt(context, state, header, user_message=user_message)

async def _handle_global_variable_name_input(
    context, db: Database, name_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    name = name_text.strip()
    if not name:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "validation",
                    "variable_name_required",
                    default="Please provide a variable name.",
                )
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                translate(
                    "admin_globals",
                    "enter_name",
                    default="Enter the name for the global variable.",
                ),
            ),
        )
        return

    snapshot = db.snapshot()
    current_value = snapshot.get("global_variables", {}).get(name)
    if current_value is not None:
        display_value = _format_global_variable_value(current_value, translate)
        value_html = f"<code>{escape(display_value)}</code>"
        header = translate(
            "admin_globals",
            "set_value_existing",
            default=(
                f"Set the value for <b>{escape(name)}</b> (current: {value_html})."
            ),
            name=escape(name),
            value=value_html,
        )
    else:
        header = translate(
            "admin_globals",
            "set_value_new",
            default=f"Set the value for new variable <b>{escape(name)}</b>.",
            name=escape(name),
        )
    state.update(
        {
            "flow": "global_variables",
            "stage": "value",
            "variable": name,
            "input_header": header,
            "input_back_callback": "admin:globals:back",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "global_variable_value",
            "input_type": "string",
            "error_message": translate(
                "validation",
                "value_required",
                default="Value cannot be empty.",
            ),
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_global_variable_value(
    context, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    variable = state.get("variable")
    if not variable:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_globals",
                    "selection_expired",
                    default="Global variable selection expired. Please reopen the admin menu.",
                ),
                parse_mode=ParseMode.HTML,
        )
        _clear_admin_state(context)
        return

    snapshot = db.snapshot()
    was_existing = variable in snapshot.get("global_variables", {})
    if not value_text.strip():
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
            state.get(
                "input_header",
                translate(
                    "admin_globals",
                    "enter_value",
                    default="Enter the value for the global variable.",
                ),
            ),
        )
        return

    parsed_value = _parse_global_value(value_text)
    db.update_global({variable: parsed_value})
    highlight = (variable, parsed_value)
    display_value = _format_global_variable_value(parsed_value, translate)
    value_html = f"<code>{escape(display_value)}</code>"
    confirmation = translate(
        "admin_globals",
        "value_updated",
        default=(
            f"Global variable <b>{escape(variable)}</b> set to {value_html}."
        ),
        name=escape(variable),
        value=value_html,
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)
    state.update({"flow": "global_variables", "stage": "list"})
    state.pop("input_header", None)
    state.pop("input_back_callback", None)
    state.pop("input_cancel_callback", None)
    state.pop("variable", None)
    _clear_awaiting_input(context)
    await _render_global_variable_menu(context, state, db, highlight=highlight)
    if not was_existing and user_message is not None:
        state["localize_back_callback"] = "admin:globals:back"
        _reset_keyboard_tokens(state, "admin:globals:localize")
        localize_token = _register_keyboard_token(
            state, "admin:globals:localize", variable, prefix="l"
        )
        localize_keyboard = InlineKeyboardMarkup(
            [
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "set_localized_button",
                            default="🌐 Set localized name",
                        ),
                        callback_data=f"admin:extra_resources:localize:global:select:{localize_token}",
                    )
                ],
                [
                    InlineKeyboardButton(
                        text=translate(
                            "admin_globals",
                            "back_button",
                            default="⬅️ Back",
                        ),
                        callback_data="admin:globals:back",
                    )
                ],
            ]
        )
        await user_message.reply_text(
            translate(
                "admin_globals",
                "set_localized_prompt",
                default="Set a localized name for <b>{name}</b>?",
                name=escape(variable),
            ),
            parse_mode=ParseMode.HTML,
            reply_markup=localize_keyboard,
        )


async def _apply_national_goal(context, db: Database, goal_text: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate

    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_national_goal",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    snapshot = db.snapshot()
    if country not in snapshot.get("countries", {}):
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_national_goal",
                    "country_unavailable",
                    default="Country not available.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    normalized = db.set_national_goal(country, goal_text)
    goal_display = (
        _render_stored_text(normalized)
        if normalized
        else translate("general", "none", default="None")
    )
    confirmation = translate(
        "admin_national_goal",
        "updated",
        default="National goal updated for <b>{country}</b>. Current goal: {goal}.",
        country=escape(country),
        goal=goal_display,
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)

    state.update({"stage": "detail", "country": country})
    _clear_awaiting_input(context)
    await _render_national_goal_detail(
        context,
        translate,
        db,
        country,
        message_context=state.get("message_context"),
    )


async def _apply_country_description(
    context, db: Database, description_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate

    country = state.get("country")
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_country_description",
                    "selection_expired",
                    default="Country selection expired. Please start again.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    snapshot = db.snapshot()
    if country not in snapshot.get("countries", {}):
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_country_description",
                    "country_unavailable",
                    default="Country not available.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_admin_state(context)
        return

    normalized = db.set_country_description(country, description_text)
    description_display = (
        _render_stored_text(normalized, allow_markdown=True)
        if normalized
        else translate("general", "none", default="None")
    )
    confirmation = translate(
        "admin_country_description",
        "updated",
        default=(
            "Description updated for <b>{country}</b>. Current description: {description}."
        ),
        country=escape(country),
        description=description_display,
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)

    state.update({"stage": "detail", "country": country})
    _clear_awaiting_input(context)
    await _render_country_description_detail(
        context,
        translate,
        db,
        country,
        message_context=state.get("message_context"),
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
            "input_cancel_callback": "admin:edit_texts",
        }
    )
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
        text_context=escape(state.get("edit_texts_context") or category),
        text_key=escape(key),
    )
    state.update(
        {
            "input_header": header,
            "input_back_callback": "admin:edit_texts",
            "input_cancel_callback": "admin:edit_texts",
        }
    )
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
    db.set_locale_override(language, resolved_context, key, value)
    _refresh_locale_overrides_cache(context, db)
    _clear_awaiting_input(context)
    highlight = translate(
        "edit_texts",
        "updated",
        default="Updated <b>{text_context}.{text_key}</b>.",
        text_context=escape(resolved_context),
        text_key=escape(key),
        value=escape(value),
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
    db.set_locale_override(language, resolved_context, key, value)
    _refresh_locale_overrides_cache(context, db)
    _clear_awaiting_input(context)
    highlight = translate(
        "edit_texts",
        "added",
        default="Added <b>{text_context}.{text_key}</b>.\n\n<pre>{value}</pre>",
        text_context=escape(resolved_context),
        text_key=escape(key),
        value=escape(value),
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
    if context.application:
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
            reply_markup=admin_panel_keyboard(translate),
        )


def _coerce_expression_number(value: Any) -> Optional[float]:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _resource_expression_identifiers(
    snapshot: Dict[str, Dict],
) -> Tuple[set[str], Dict[str, float]]:
    resource_names = set(BASE_RESOURCES)
    resource_names.update(_all_resource_names(snapshot))
    numeric_globals: Dict[str, float] = {}
    for name, value in snapshot.get("global_variables", {}).items():
        if name in resource_names:
            continue
        numeric_value = _coerce_expression_number(value)
        if numeric_value is None:
            continue
        numeric_globals[name] = numeric_value
    allowed = set(resource_names)
    allowed.update(numeric_globals.keys())
    return allowed, numeric_globals


def _resource_expression_variables(
    country_data: Dict[str, Any],
    allowed_identifiers: Iterable[str],
    global_values: Mapping[str, float],
) -> Dict[str, float]:
    variables = {name: 0.0 for name in allowed_identifiers}
    resources = country_data.get("resources", {})
    extra_resources = country_data.get("extra_resources", {})
    resources_map = resources if isinstance(resources, dict) else {}
    extra_resources_map = extra_resources if isinstance(extra_resources, dict) else {}
    for name, value in resources_map.items():
        numeric_value = _coerce_expression_number(value)
        variables[name] = numeric_value if numeric_value is not None else 0.0
    for name, value in extra_resources_map.items():
        numeric_value = _coerce_expression_number(value)
        variables[name] = numeric_value if numeric_value is not None else 0.0
    for name, value in global_values.items():
        if name in resources_map or name in extra_resources_map:
            continue
        variables[name] = value
    return variables


def _normalize_expression_result(value: float) -> int:
    if not math.isfinite(value):
        raise ValueError("Expression result is not finite.")
    rounded = round(value)
    if not math.isclose(value, rounded, abs_tol=1e-9):
        raise ValueError("Expression must evaluate to an integer.")
    return int(rounded)


def _evaluate_resource_expression(
    expression: str,
    variables: Mapping[str, float],
    allowed_identifiers: set[str],
) -> float:
    try:
        parsed = ast.parse(expression, mode="eval")
    except SyntaxError as exc:
        raise ValueError("Invalid expression syntax.") from exc

    def _eval_node(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _eval_node(node.body)
        if isinstance(node, ast.Constant):
            if isinstance(node.value, (int, float)) and not isinstance(node.value, bool):
                return float(node.value)
            raise ValueError("Only numeric literals are allowed.")
        if isinstance(node, ast.Name):
            if node.id not in allowed_identifiers:
                raise ValueError(f"Unknown identifier: {node.id}")
            return float(variables.get(node.id, 0.0))
        if isinstance(node, ast.BinOp):
            left = _eval_node(node.left)
            right = _eval_node(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ValueError("Division by zero.")
                return left / right
            raise ValueError("Unsupported operator.")
        if isinstance(node, ast.UnaryOp):
            operand = _eval_node(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise ValueError("Unsupported unary operator.")
        raise ValueError("Unsupported expression element.")

    return _eval_node(parsed)


class _ConditionParseError(ValueError):
    pass


def _split_adjustment_input(value: str) -> Tuple[str, Optional[str]]:
    expression_text, separator, condition_text = value.partition(";")
    expression = expression_text.strip()
    if not expression:
        raise ValueError("Missing expression.")
    if not separator:
        return expression, None
    condition = condition_text.strip()
    if condition.lower().startswith("if "):
        condition = condition[3:].strip()
    if not condition:
        raise _ConditionParseError("Missing condition.")
    return expression, condition


def _tokenize_condition_expression(expression: str) -> List[Tuple[str, str]]:
    pattern = re.compile(
        r"\s*(?:(?P<number>\d+(?:\.\d+)?)|(?P<ident>[A-Za-z_][A-Za-z0-9_]*)|"
        r"(?P<op><=|>=|==|!=|<|>)|(?P<lparen>\()|(?P<rparen>\)))"
    )
    tokens: List[Tuple[str, str]] = []
    index = 0
    while index < len(expression):
        match = pattern.match(expression, index)
        if not match:
            raise _ConditionParseError("Invalid token.")
        index = match.end()
        if match.group("number"):
            tokens.append(("NUMBER", match.group("number")))
            continue
        if match.group("ident"):
            ident = match.group("ident")
            lowered = ident.lower()
            if lowered == "and":
                tokens.append(("AND", lowered))
            elif lowered == "or":
                tokens.append(("OR", lowered))
            else:
                tokens.append(("IDENT", ident))
            continue
        if match.group("op"):
            tokens.append(("OP", match.group("op")))
            continue
        if match.group("lparen"):
            tokens.append(("LPAREN", "("))
            continue
        if match.group("rparen"):
            tokens.append(("RPAREN", ")"))
            continue
    return tokens


def _parse_condition_expression(
    expression: str, allowed_identifiers: set[str]
) -> Tuple[str, Any]:
    tokens = _tokenize_condition_expression(expression)
    if not tokens:
        raise _ConditionParseError("Empty condition.")
    index = 0

    def peek() -> Optional[Tuple[str, str]]:
        if index < len(tokens):
            return tokens[index]
        return None

    def consume(expected: Optional[str] = None) -> Tuple[str, str]:
        nonlocal index
        if index >= len(tokens):
            raise _ConditionParseError("Unexpected end of condition.")
        token = tokens[index]
        if expected and token[0] != expected:
            raise _ConditionParseError("Unexpected token.")
        index += 1
        return token

    def parse_expression() -> Tuple[str, Any]:
        node = parse_or()
        if index != len(tokens):
            raise _ConditionParseError("Unexpected token at end of condition.")
        return node

    def parse_or() -> Tuple[str, Any]:
        node = parse_and()
        while True:
            current = peek()
            if current and current[0] == "OR":
                consume("OR")
                node = ("or", node, parse_and())
            else:
                break
        return node

    def parse_and() -> Tuple[str, Any]:
        node = parse_term()
        while True:
            current = peek()
            if current and current[0] == "AND":
                consume("AND")
                node = ("and", node, parse_term())
            else:
                break
        return node

    def parse_term() -> Tuple[str, Any]:
        current = peek()
        if current and current[0] == "LPAREN":
            consume("LPAREN")
            node = parse_or()
            if not peek() or peek()[0] != "RPAREN":
                raise _ConditionParseError("Missing closing parenthesis.")
            consume("RPAREN")
            return node
        return parse_comparison()

    def parse_comparison() -> Tuple[str, Any]:
        token_type, token_value = consume("IDENT")
        if token_value not in allowed_identifiers:
            raise _ConditionParseError("Unknown identifier.")
        op_token = consume("OP")
        number_token = consume("NUMBER")
        try:
            number_value = float(number_token[1])
        except ValueError as exc:
            raise _ConditionParseError("Invalid number.") from exc
        return ("cmp", token_value, op_token[1], number_value)

    return parse_expression()


def _evaluate_condition_expression(
    node: Tuple[str, Any], variables: Mapping[str, float]
) -> bool:
    kind = node[0]
    if kind == "cmp":
        _, identifier, operator, right = node
        left = float(variables.get(identifier, 0.0))
        if operator == "<":
            return left < right
        if operator == "<=":
            return left <= right
        if operator == ">":
            return left > right
        if operator == ">=":
            return left >= right
        if operator == "==":
            return left == right
        if operator == "!=":
            return left != right
        raise _ConditionParseError("Unsupported operator.")
    if kind == "and":
        return _evaluate_condition_expression(node[1], variables) and _evaluate_condition_expression(
            node[2], variables
        )
    if kind == "or":
        return _evaluate_condition_expression(node[1], variables) or _evaluate_condition_expression(
            node[2], variables
        )
    raise _ConditionParseError("Unsupported condition.")


async def _apply_resource_adjustment(
    context, config: BotConfig, db: Database, amount: int | str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    resource = state.get("resource")
    scope = state.get("scope")
    mode = state.get("mode")
    if not resource or not scope or not mode:
        return
    expression: Optional[str] = None
    condition_text: Optional[str] = None
    condition_expr: Optional[Tuple[str, Any]] = None
    delta: Optional[int] = None
    if scope == "single":
        amount_value: Optional[int] = None
        if isinstance(amount, str):
            try:
                amount_value = int(amount)
            except ValueError:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "validation",
                            "invalid_integer",
                            default="Please provide a valid integer.",
                        )
                    )
                default_header = translate(
                    "admin_resource_adjust",
                    "prompt_value_default",
                    default="Enter a value.",
                )
                await _display_input_prompt(
                    context,
                    state,
                    state.get("input_header", default_header),
                )
                return
        else:
            amount_value = amount
        magnitude = abs(amount_value)
        delta = magnitude if mode == "give" else -magnitude
        if delta == 0:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_resource_adjust",
                        "nothing_to_change",
                        default="Nothing to change.",
                    )
                )
            default_header = translate(
                "admin_resource_adjust",
                "prompt_value_default",
                default="Enter a value.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
    else:
        if isinstance(amount, str):
            try:
                expression, condition_text = _split_adjustment_input(amount.strip())
            except _ConditionParseError:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "admin_resource_adjust",
                            "condition_invalid",
                            default=(
                                "Couldn't parse that condition. Use comparisons like "
                                "<code>factories &gt;= 2</code> combined with <code>and</code>/<code>or</code>."
                            ),
                        ),
                        parse_mode=ParseMode.HTML,
                    )
                default_header = translate(
                    "admin_resource_adjust",
                    "prompt_value_default",
                    default="Enter a value.",
                )
                await _display_input_prompt(
                    context,
                    state,
                    state.get("input_header", default_header),
                )
                return
            except ValueError:
                expression = ""
        else:
            magnitude = abs(amount)
            delta = magnitude if mode == "give" else -magnitude
            if delta == 0:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "admin_resource_adjust",
                            "nothing_to_change",
                            default="Nothing to change.",
                        )
                    )
                default_header = translate(
                    "admin_resource_adjust",
                    "prompt_value_default",
                    default="Enter a value.",
                )
                await _display_input_prompt(
                    context,
                    state,
                    state.get("input_header", default_header),
                )
                return

    if scope != "single" and isinstance(amount, str) and not expression:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_resource_adjust",
                    "expression_invalid",
                    default=(
                        "Couldn't evaluate that expression. Use numbers, + - * /, "
                        "parentheses, and resource names."
                    ),
                )
            )
        default_header = translate(
            "admin_resource_adjust",
            "prompt_value_default",
            default="Enter a value.",
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", default_header),
        )
        return

    caps = _runtime_resource_caps(context, config, db)
    caps_active = bool(caps)
    changes: Dict[str, Tuple[int, int]] = {}
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()

    if scope == "single":
        country = state.get("country")
        if not country:
            return

        def mutator(data: Dict[str, Dict]) -> None:
            country_data = data.get("countries", {}).get(country)
            if not country_data:
                return
            resources = resource_storage_for_country(country_data, resource)
            try:
                before_value = int(resources.get(resource, 0))
            except (TypeError, ValueError):
                before_value = 0
            resources[resource] = before_value + delta
            if caps_active:
                payload = dict(country_data)
                payload.setdefault("name", country)
                country_obj = build_country(payload)
                enforce_caps(country_obj, caps)
                country_data.setdefault("resources", {}).update(country_obj.resources)
            try:
                after_value = int(resources.get(resource, 0))
            except (TypeError, ValueError):
                after_value = before_value + delta
            changes[country] = (before_value, after_value)

        db.update(mutator)
        action_key = "action_added" if delta > 0 else "action_removed"
        action_text = translate(
            "admin_resource_adjust",
            action_key,
            default="added to" if delta > 0 else "removed from",
        )
        result_text = translate(
            "admin_resource_adjust",
            "result_single",
            default="{amount} {resource} {action} <b>{country}</b>.",
            amount=abs(delta),
            resource=escape(resource),
            action=action_text,
            country=escape(country),
        )
    else:
        skip_disabled = state.get("skip_disabled", True)
        if resource not in BASE_RESOURCES:
            warning = translate(
                "admin_resource_adjust",
                "global_base_only",
                default=(
                    "Global adjustments are limited to base resources. "
                    "Please start over and pick a base resource."
                ),
            )
            if user_message is not None:
                await user_message.reply_text(warning, parse_mode=ParseMode.HTML)
            default_header = translate(
                "admin_resource_adjust",
                "prompt_value_default",
                default="Enter a value.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return

        applied = 0
        total_countries = 0
        eligible_countries = 0
        expression_deltas: Dict[str, int] = {}
        expression_used = expression is not None
        do_update = True

        if expression_used:
            snapshot = db.snapshot()
            countries = snapshot.get("countries", {})
            total_countries = len(countries)
            allowed_identifiers, global_values = _resource_expression_identifiers(snapshot)
            if condition_text:
                try:
                    condition_expr = _parse_condition_expression(
                        condition_text, allowed_identifiers
                    )
                except _ConditionParseError:
                    if user_message is not None:
                        await user_message.reply_text(
                            translate(
                                "admin_resource_adjust",
                                "condition_invalid",
                                default=(
                                    "Couldn't parse that condition. Use comparisons like "
                                    "<code>factories &gt;= 2</code> combined with <code>and</code>/<code>or</code>."
                                ),
                            ),
                            parse_mode=ParseMode.HTML,
                        )
                    default_header = translate(
                        "admin_resource_adjust",
                        "prompt_value_default",
                        default="Enter a value.",
                    )
                    await _display_input_prompt(
                        context,
                        state,
                        state.get("input_header", default_header),
                    )
                    return
            for country_name, country_data in countries.items():
                disabled = set(country_data.get("disabled_resources", []))
                if skip_disabled and resource in disabled:
                    continue
                eligible_countries += 1
                variables = _resource_expression_variables(
                    country_data, allowed_identifiers, global_values
                )
                if condition_expr and not _evaluate_condition_expression(
                    condition_expr, variables
                ):
                    continue
                try:
                    value = _evaluate_resource_expression(
                        expression, variables, allowed_identifiers
                    )
                    amount_value = abs(_normalize_expression_result(value))
                except ValueError:
                    if user_message is not None:
                        await user_message.reply_text(
                            translate(
                                "admin_resource_adjust",
                                "expression_invalid",
                                default=(
                                    "Couldn't evaluate that expression. Use numbers, + - * /, "
                                    "parentheses, and resource names."
                                ),
                            )
                        )
                    default_header = translate(
                        "admin_resource_adjust",
                        "prompt_value_default",
                        default="Enter a value.",
                    )
                    await _display_input_prompt(
                        context,
                        state,
                        state.get("input_header", default_header),
                    )
                    return
                country_delta = amount_value if mode == "give" else -amount_value
                if country_delta != 0:
                    expression_deltas[country_name] = country_delta

            if total_countries == 0:
                result_text = translate(
                    "admin_resource_adjust",
                    "no_countries",
                    default="No countries registered to adjust.",
                )
                do_update = False
            elif skip_disabled and eligible_countries == 0:
                result_text = translate(
                    "admin_resource_adjust",
                    "result_global_disabled",
                    default=(
                        "No eligible countries to adjust — <b>{resource}</b> is disabled everywhere."
                    ),
                    resource=escape(resource),
                )
                do_update = False
            elif not expression_deltas:
                result_text = translate(
                    "admin_resource_adjust",
                    "nothing_to_change",
                    default="Nothing to change.",
                )
                do_update = False

        if do_update:
            condition_used = False
            allowed_identifiers: Optional[set[str]] = None
            global_values: Optional[Dict[str, float]] = None
            if not expression_used and condition_text:
                snapshot = db.snapshot()
                allowed_identifiers, global_values = _resource_expression_identifiers(
                    snapshot
                )
                try:
                    condition_expr = _parse_condition_expression(
                        condition_text, allowed_identifiers
                    )
                except _ConditionParseError:
                    if user_message is not None:
                        await user_message.reply_text(
                            translate(
                                "admin_resource_adjust",
                                "condition_invalid",
                                default=(
                                    "Couldn't parse that condition. Use comparisons like "
                                    "<code>factories &gt;= 2</code> combined with <code>and</code>/<code>or</code>."
                                ),
                            ),
                            parse_mode=ParseMode.HTML,
                        )
                    default_header = translate(
                        "admin_resource_adjust",
                        "prompt_value_default",
                        default="Enter a value.",
                    )
                    await _display_input_prompt(
                        context,
                        state,
                        state.get("input_header", default_header),
                    )
                    return
                condition_used = True

            def mutator(data: Dict[str, Dict]) -> None:
                nonlocal applied, total_countries
                for country_name, country_data in data.get("countries", {}).items():
                    if not expression_used:
                        total_countries += 1
                    disabled = set(country_data.get("disabled_resources", []))
                    if skip_disabled and resource in disabled:
                        continue
                    if condition_expr and not expression_used:
                        variables = _resource_expression_variables(
                            country_data,
                            allowed_identifiers or set(),
                            global_values or {},
                        )
                        if not _evaluate_condition_expression(
                            condition_expr, variables
                        ):
                            continue
                    country_delta = delta
                    if expression_used:
                        country_delta = expression_deltas.get(country_name)
                    if not country_delta:
                        continue
                    resources = country_data.setdefault("resources", {})
                    try:
                        before_value = int(resources.get(resource, 0))
                    except (TypeError, ValueError):
                        before_value = 0
                    resources[resource] = before_value + country_delta
                    if caps_active:
                        payload = dict(country_data)
                        payload.setdefault("name", country_name)
                        country_obj = build_country(payload)
                        enforce_caps(country_obj, caps)
                        resources.update(country_obj.resources)
                    try:
                        after_value = int(resources.get(resource, 0))
                    except (TypeError, ValueError):
                        after_value = before_value + country_delta
                    if before_value != after_value:
                        changes[country_name] = (before_value, after_value)
                    applied += 1

            db.update(mutator)

            if expression_used and applied == 0:
                result_text = translate(
                    "admin_resource_adjust",
                    "nothing_to_change",
                    default="Nothing to change.",
                )
            elif expression_used:
                noun_key = "noun_country" if applied == 1 else "noun_countries"
                noun = translate(
                    "admin_resource_adjust",
                    noun_key,
                    default="country" if applied == 1 else "countries",
                )
                result_text = translate(
                    "admin_resource_adjust",
                    "result_global_expression_limited" if skip_disabled else "result_global_expression",
                    default=(
                        "Expression applied to {count} eligible {noun}."
                        if skip_disabled
                        else "Expression applied to {count} {noun}."
                    ),
                    count=applied,
                    noun=noun,
                )
            else:
                action_key = "action_added" if delta > 0 else "action_removed"
                action_text = translate(
                    "admin_resource_adjust",
                    action_key,
                    default="added to" if delta > 0 else "removed from",
                )
                if skip_disabled:
                    if total_countries == 0:
                        result_text = translate(
                            "admin_resource_adjust",
                            "no_countries",
                            default="No countries registered to adjust.",
                        )
                    elif applied:
                        noun_key = "noun_country" if applied == 1 else "noun_countries"
                        noun = translate(
                            "admin_resource_adjust",
                            noun_key,
                            default="country" if applied == 1 else "countries",
                        )
                        result_text = translate(
                            "admin_resource_adjust",
                            "result_global_limited",
                            default="{amount} {resource} {action} {count} eligible {noun}.",
                            amount=abs(delta),
                            resource=escape(resource),
                            action=action_text,
                            count=applied,
                            noun=noun,
                        )
                    else:
                        result_text = translate(
                            "admin_resource_adjust",
                            "nothing_to_change" if condition_used else "result_global_disabled",
                            default=(
                                "Nothing to change."
                                if condition_used
                                else "No eligible countries to adjust — <b>{resource}</b> is disabled everywhere."
                            ),
                            resource=escape(resource),
                        )
                else:
                    result_text = translate(
                        "admin_resource_adjust",
                        "result_global",
                        default="{amount} {resource} {action} all countries.",
                        amount=abs(delta),
                        resource=escape(resource),
                        action=action_text,
                    )

    message_context = state.get("message_context")
    translate = translate or _admin_translator(context)
    _clear_admin_state(context)

    bot = getattr(context, "bot", None)
    notifications: List[Tuple[int, str]] = []
    if bot is not None and changes:
        emoji_map = _resource_emojis(context)
        for country_name, change in changes.items():
            before_value, after_value = change
            if before_value == after_value:
                continue
            try:
                player_ids = db.list_players_for_country(country_name)
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning(
                    "Failed to list players for country %s: %s", country_name, exc
                )
                continue
            if not player_ids:
                continue
            delta_display = f"{after_value - before_value:+d}"
            escaped_country = escape(country_name)
            for player_id in player_ids:
                player_translator = _get_translator(context, player_id)
                resource_label = format_resource_label(
                    resource,
                    emoji_map,
                    translator=player_translator,
                )
                message_text = player_translator(
                    "admin_resource_adjust",
                    "notification_player",
                    default="📢 <b>{country}</b>: {resource} {before} → {after} ({delta}).",
                    country=escaped_country,
                    resource=escape(resource_label),
                    before=before_value,
                    after=after_value,
                    delta=delta_display,
                )
                notifications.append((player_id, message_text))

    if bot is not None and notifications:
        for player_id, text in notifications:
            try:
                await bot.send_message(
                    chat_id=player_id,
                    text=text,
                    parse_mode=ParseMode.HTML,
                )
            except Exception as exc:  # pragma: no cover - defensive
                logger.warning(
                    "Failed to notify player %s about resource adjustment: %s",
                    player_id,
                    exc,
                )
    if changes:
        for country_name, change in changes.items():
            before_value, after_value = change
            delta_value = after_value - before_value
            metadata = {
                "mode": mode,
                "scope": scope,
                "resource": resource,
                "delta": delta_value,
                "skip_disabled": state.get("skip_disabled", False),
                "handler": "_apply_resource_adjustment",
            }
            if expression is not None:
                metadata["expression"] = expression
            log_game_event(
                "admin_resource_adjustment",
                actor=actor,
                target_country=country_name,
                resources_before={resource: before_value},
                resources_after={resource: after_value},
                metadata=metadata,
                timestamp=timestamp,
                logger=game_logger,
            )
    if message_context:
        await context.bot.edit_message_text(
            result_text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
    elif user_message is not None:
        await user_message.reply_text(result_text, parse_mode=ParseMode.HTML)


async def _apply_extra_resources(
    context, config: BotConfig, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    before_snapshot = db.snapshot()
    before_info = before_snapshot.get("countries", {}).get(country, {})
    before_disabled = list(before_info.get("disabled_resources", [])) if isinstance(before_info, dict) else []
    tokens = [chunk.strip() for chunk in re.split(r"[\n,]+", text_value) if chunk.strip()]
    if not tokens:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "parse_missing",
                    default="Provide at least one resource and amount, e.g. <code>uranium 5</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        default_header = translate(
            "admin_extra_resources",
            "input_header_default",
            default="Enter resource updates.",
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", default_header),
        )
        return

    updates: List[Tuple[str, int]] = []
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    before_snapshot = db.snapshot()
    before_info = before_snapshot.get("countries", {}).get(country, {})
    before_extras = dict(before_info.get("extra_resources", {})) if isinstance(before_info, dict) else {}
    for token in tokens:
        normalized = re.sub(r"[:=]", " ", token)
        parts = [segment for segment in normalized.split() if segment]
        if len(parts) != 2:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_extra_resources",
                        "parse_invalid_entry",
                        default="Couldn't parse entry <code>{token}</code>. Use 'resource amount'.",
                        token=escape(token),
                    ),
                    parse_mode=ParseMode.HTML,
                )
            default_header = translate(
                "admin_extra_resources",
                "input_header_default",
                default="Enter resource updates.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
        resource_name = parts[0].strip().lower().replace(" ", "_")
        try:
            amount = int(parts[1])
        except ValueError:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_extra_resources",
                        "parse_invalid_amount",
                        default="Amounts must be integers. Example: <code>aluminium 3</code>.",
                    ),
                    parse_mode=ParseMode.HTML,
                )
            default_header = translate(
                "admin_extra_resources",
                "input_header_default",
                default="Enter resource updates.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
        updates.append((resource_name, amount))

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        extras = country_data.setdefault("extra_resources", {})
        for resource_name, amount in updates:
            if amount <= 0:
                extras.pop(resource_name, None)
            else:
                extras[resource_name] = int(amount)
        cleaned: Dict[str, int] = {}
        for key, value in extras.items():
            try:
                amount_int = int(value)
            except (TypeError, ValueError):
                continue
            if amount_int > 0:
                cleaned[key] = amount_int
        country_data["extra_resources"] = cleaned

    db.update(mutator)
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_extra_resources",
                    "country_removed",
                    default="Country no longer exists. Returning to the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    emoji_map = _resource_emojis(context)
    header = _extra_resource_prompt(country, snapshot, emoji_map, translate)
    state["input_header"] = header
    extras_text = _format_extra_mapping(
        info.get("extra_resources", {}), emoji_map, translate=translate
    )
    if user_message is not None:
        await user_message.reply_text(
            translate(
                "admin_extra_resources",
                "update_success",
                default="Extra resources for <b>{country}</b> updated. Current extras: {extras}.",
                country=escape(country),
                extras=extras_text,
            ),
            parse_mode=ParseMode.HTML,
        )
    after_extras = {}
    try:
        for key, value in info.get("extra_resources", {}).items():
            after_extras[key] = int(value)
    except Exception:
        after_extras = {
            key: value
            for key, value in info.get("extra_resources", {}).items()
        }
    before_payload: Dict[str, int] = {}
    for key, value in before_extras.items():
        try:
            before_payload[key] = int(value)
        except (TypeError, ValueError):
            continue
    log_game_event(
        "admin_extra_resources_update",
        actor=actor,
        target_country=country,
        resources_before=before_payload,
        resources_after=after_extras,
        metadata={
            "updates": updates,
            "handler": "_apply_extra_resources",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    await _display_input_prompt(context, state, header)


async def _apply_disabled_resources(
    context, config: BotConfig, db: Database, text_value: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    tokens = [chunk.strip() for chunk in re.split(r"[\n,]+", text_value) if chunk.strip()]
    clear_requested = False
    actions: List[Tuple[str, str]] = []
    for token in tokens:
        lowered = token.lower()
        if lowered in {"clear", "reset", "none"}:
            clear_requested = True
            continue
        action = "add"
        name_token = token
        if name_token[0] in "+-":
            action = "remove" if name_token[0] == "-" else "add"
            name_token = name_token[1:]
        resource_name = name_token.strip().lower().replace(" ", "_")
        if not resource_name:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_disabled_resources",
                        "parse_missing_name",
                        default="Please specify resource names to disable or enable.",
                    ),
                    parse_mode=ParseMode.HTML,
                )
            default_header = translate(
                "admin_disabled_resources",
                "input_header_default",
                default="Enter resource names.",
            )
            await _display_input_prompt(
                context,
                state,
                state.get("input_header", default_header),
            )
            return
        actions.append((action, resource_name))

    if not actions and not clear_requested:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "parse_missing_entries",
                    default="Provide resource names separated by commas or use 'clear' to remove all.",
                ),
                parse_mode=ParseMode.HTML,
            )
        default_header = translate(
            "admin_disabled_resources",
            "input_header_default",
            default="Enter resource names.",
        )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header", default_header),
        )
        return

    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "country_removed",
                    default="Country no longer exists. Returning to the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    before_disabled = list(info.get("disabled_resources", []))
    disabled_set = set(info.get("disabled_resources", []))
    if clear_requested:
        disabled_set.clear()
    for action, resource_name in actions:
        if action == "add":
            disabled_set.add(resource_name)
        else:
            disabled_set.discard(resource_name)

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        country_data["disabled_resources"] = sorted(disabled_set)

    db.update(mutator)
    snapshot = db.snapshot()
    info = snapshot.get("countries", {}).get(country)
    if not info:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_disabled_resources",
                    "country_removed",
                    default="Country no longer exists. Returning to the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    emoji_map = _resource_emojis(context)
    header = _disabled_resource_prompt(country, snapshot, emoji_map, translate)
    state["input_header"] = header
    disabled_text = _format_resource_names(
        info.get("disabled_resources", []), emoji_map, translate=translate
    )
    if user_message is not None:
        await user_message.reply_text(
            translate(
                "admin_disabled_resources",
                "update_success",
                default="Disabled resources for <b>{country}</b> updated: {disabled}.",
                country=escape(country),
                disabled=disabled_text,
            ),
            parse_mode=ParseMode.HTML,
        )
    after_disabled = list(info.get("disabled_resources", []))
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    log_game_event(
        "admin_disabled_resources_update",
        actor=actor,
        target_country=country,
        resources_before={name: True for name in before_disabled},
        resources_after={name: True for name in after_disabled},
        metadata={
            "actions": actions,
            "cleared": clear_requested,
            "handler": "_apply_disabled_resources",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    await _display_input_prompt(context, state, header)


async def _apply_deal_label(context, db: Database, text_value: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return
    label = text_value.strip()
    if not label:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "label_required",
                    default="Please provide a label for the deal.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "label_prompt", default="Enter a label."),
        )
        return
    pending = state.setdefault("deal_pending", {})
    pending["label"] = label
    header = translate(
        "admin_deals",
        "resource_prompt",
        default="Enter the resource name for this deal.",
    )
    state.update(
        {
            "stage": "input",
            "input_header": header,
            "input_back_callback": "admin:deals:menu",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "deal_resource",
            "input_type": "string",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_deal_resource(context, db: Database, text_value: str, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    resource_name = _normalise_condition_key(text_value)
    if not resource_name:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "resource_required",
                    default="Please provide a resource name.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "resource_prompt", default="Enter a resource name."),
        )
        return
    pending = state.setdefault("deal_pending", {})
    pending["resource"] = resource_name
    header = translate(
        "admin_deals",
        "price_prompt",
        default="Enter the price per unit.",
    )
    state.update(
        {
            "stage": "input",
            "input_header": header,
            "input_back_callback": "admin:deals:menu",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "deal_price",
            "input_type": "int",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_deal_price(context, db: Database, value: int, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    if value <= 0:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "price_invalid",
                    default="Price must be a positive integer.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "price_prompt", default="Enter the price per unit."),
        )
        return
    pending = state.setdefault("deal_pending", {})
    pending["price_per_unit"] = int(value)
    header = translate(
        "admin_deals",
        "max_prompt",
        default="Enter the max per move.",
    )
    state.update(
        {
            "stage": "input",
            "input_header": header,
            "input_back_callback": "admin:deals:menu",
            "input_cancel_callback": "admin:panel:back",
        }
    )
    _set_awaiting_input(
        context,
        {
            "flow": "admin",
            "handler": "deal_max",
            "input_type": "int",
        },
    )
    await _display_input_prompt(context, state, header)


async def _apply_deal_max(context, db: Database, value: int, user_message=None) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    if translate is None:
        user_id = None
        if user_message is not None and getattr(user_message, "from_user", None):
            user_id = user_message.from_user.id
        translate = _admin_translator(context, user_id)
        state["translator"] = translate
    country = state.get("country")
    if not country:
        _clear_admin_state(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "country_expired",
                    default="Country selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return
    if value <= 0:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_deals",
                    "max_invalid",
                    default="Max per move must be a positive integer.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get("input_header")
            or translate("admin_deals", "max_prompt", default="Enter the max per move."),
        )
        return

    pending = state.setdefault("deal_pending", {})
    deal_id = pending.get("id") or state.get("deal_id") or uuid4().hex
    pending.update({"id": deal_id, "max_per_move": int(value)})
    deal_data = {
        "id": deal_id,
        "label": pending.get("label", ""),
        "resource": pending.get("resource", ""),
        "price_per_unit": int(pending.get("price_per_unit", 0)),
        "max_per_move": int(pending.get("max_per_move", 0)),
    }
    action = state.get("deal_action", "add")

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        deals_list = country_data.get("deals", [])
        if not isinstance(deals_list, list):
            deals_list = []
        updated = False
        if action == "edit":
            for index, entry in enumerate(deals_list):
                if isinstance(entry, dict) and str(entry.get("id", "")) == deal_id:
                    deals_list[index] = dict(deal_data)
                    updated = True
                    break
        if not updated:
            deals_list.append(dict(deal_data))
        country_data["deals"] = deals_list

    db.update(mutator)
    state.update({"deal_pending": {}, "deal_id": None})
    if user_message is not None:
        await user_message.reply_text(
            translate(
                "admin_deals",
                "saved",
                default="Deal saved for <b>{country}</b>.",
                country=escape(country),
            ),
            parse_mode=ParseMode.HTML,
        )
    await _render_deals_menu(
        None, context, db, country=country, translate=translate
    )


async def _admin_resource_caps(
    query, params: List[str], context, config: BotConfig, db: Database
) -> None:
    state = _admin_state(context)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    state["flow"] = "resource_caps"
    emoji_map = _resource_emojis(context)

    if not params:
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query)
        return

    command = params[0]

    if command == "back":
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query)
        return

    if command == "detail":
        resource = state.get("resource")
        if not resource:
            await query.answer(
                tr("alerts.selection_expired", "Resource selection expired"),
                show_alert=True,
            )
            await _render_resource_caps_menu(context, state, db, query=query)
            return
        state["stage"] = "detail"
        await _render_resource_cap_detail(context, state, db, resource, query=query)
        return

    if command == "select" and len(params) > 1:
        token = params[1]
        resource = _resolve_keyboard_token(context, "admin:resource_caps", token)
        if not resource:
            await query.answer(
                tr("alerts.not_available", "Resource cap not available"),
                show_alert=True,
            )
            return
        state["stage"] = "detail"
        state["resource"] = resource
        state.pop("ratio_base", None)
        await _render_resource_cap_detail(context, state, db, resource, query=query)
        return

    if command == "add":
        header = tr(
            "inputs.add_header",
            (
                "Enter the resource name to configure caps for:\n"
                "Use lowercase words separated by spaces or underscores."
            ),
        )
        state["stage"] = "add"
        state["input_header"] = header
        state["input_back_callback"] = "admin:resource_caps:back"
        state["input_cancel_callback"] = "admin:panel:back"
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": "resource_caps_add", "input_type": "string"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    resource = state.get("resource")
    if command != "ratio" and not resource:
        await query.answer(
            tr("alerts.select_first", "Select a resource first"), show_alert=True
        )
        return

    if command == "delete":
        if not db.delete_resource_cap(resource):
            await query.answer(
                tr("alerts.already_removed", "Resource cap already removed"),
                show_alert=True,
            )
            await _render_resource_caps_menu(context, state, db, query=query)
            return
        _refresh_resource_caps_cache(context, db)
        caps_snapshot = _runtime_resource_caps(context, config, db)
        _apply_caps_to_all_countries(db, caps_snapshot)
        highlight = (
            tr(
                "highlights.cap_removed",
                "<i>{label} cap removed.</i>",
                label=escape(
                    format_resource_label(
                        resource, emoji_map, translator=translate
                    )
                ),
            )
        )
        state["stage"] = "list"
        state.pop("resource", None)
        state.pop("ratio_base", None)
        await _render_resource_caps_menu(context, state, db, query=query, highlight=highlight)
        return

    if command in {"set_min", "set_max"}:
        label = format_resource_label(resource, emoji_map, translator=translate)
        header_key = (
            "inputs.set_min_header" if command == "set_min" else "inputs.set_max_header"
        )
        header = tr(
            header_key,
            (
                "Enter a minimum value for <b>{label}</b>:"
                if command == "set_min"
                else "Enter a maximum value for <b>{label}</b>:"
            ),
            label=escape(label),
        )
        state["stage"] = "detail"
        state["input_header"] = header
        state["input_back_callback"] = "admin:resource_caps:detail"
        state["input_cancel_callback"] = "admin:panel:back"
        handler = "resource_caps_set_min" if command == "set_min" else "resource_caps_set_max"
        _set_awaiting_input(
            context,
            {"flow": "admin", "handler": handler, "input_type": "int"},
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    if command in {"clear_min", "clear_max"}:
        caps = db.get_resource_caps()
        entry = caps.get(resource)
        if not isinstance(entry, dict) or command == "clear_min" and "min" not in entry:
            await query.answer(
                tr("alerts.minimum_not_set", "Minimum not set"), show_alert=True
            )
            return
        if command == "clear_max" and (not isinstance(entry, dict) or "max" not in entry):
            await query.answer(
                tr("alerts.maximum_not_set", "Maximum not set"), show_alert=True
            )
            return
        updated = dict(entry)
        key = "min" if command == "clear_min" else "max"
        updated.pop(key, None)
        if "per_resource" in updated and not updated["per_resource"]:
            updated.pop("per_resource")
        db.set_resource_cap(resource, updated)
        _refresh_resource_caps_cache(context, db)
        caps_snapshot = _runtime_resource_caps(context, config, db)
        _apply_caps_to_all_countries(db, caps_snapshot)
        action = "Minimum" if command == "clear_min" else "Maximum"
        highlight = tr(
            "highlights.minimum_cleared"
            if command == "clear_min"
            else "highlights.maximum_cleared",
            "<i>Minimum removed.</i>"
            if command == "clear_min"
            else "<i>Maximum removed.</i>",
        )
        await _render_resource_cap_detail(context, state, db, resource, query=query, highlight=highlight)
        return

    if command == "ratio":
        if not resource:
            await query.answer(
                tr("alerts.select_first", "Select a resource first"), show_alert=True
            )
            return
        if len(params) < 2:
            await query.answer()
            return
        action = params[1]
        if action == "add":
            header = tr(
                "inputs.ratio_add_header",
                "Enter the base resource and ratio (e.g. <code>steel 1.5</code>):",
            )
            state["stage"] = "detail"
            state["input_header"] = header
            state["input_back_callback"] = "admin:resource_caps:detail"
            state["input_cancel_callback"] = "admin:panel:back"
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "resource_caps_ratio_add",
                    "input_type": "string",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        if action == "select" and len(params) > 2:
            namespace = f"admin:resource_caps:ratio:{resource}"
            token = params[2]
            base_resource = _resolve_keyboard_token(context, namespace, token)
            if not base_resource:
                await query.answer(
                    tr("alerts.ratio_not_available", "Ratio not available"),
                    show_alert=True,
                )
                return
            state["stage"] = "ratio"
            state["ratio_base"] = base_resource
            await _render_resource_cap_ratio(context, state, db, resource, base_resource, query=query)
            return
        if action == "back":
            state["stage"] = "detail"
            state.pop("ratio_base", None)
            await _render_resource_cap_detail(context, state, db, resource, query=query)
            return
        if action == "remove":
            base_resource = state.get("ratio_base")
            if not base_resource:
                await query.answer(
                    tr("alerts.ratio_select_first", "Select a ratio first"),
                    show_alert=True,
                )
                return
            caps = db.get_resource_caps()
            entry = caps.get(resource)
            if not isinstance(entry, dict):
                await query.answer(
                    tr("alerts.ratio_not_found", "Ratio not found"), show_alert=True
                )
                return
            ratios = dict(entry.get("per_resource", {}))
            if base_resource not in ratios:
                await query.answer(
                    tr("alerts.ratio_not_found", "Ratio not found"), show_alert=True
                )
                return
            ratios.pop(base_resource, None)
            updated = dict(entry)
            if ratios:
                updated["per_resource"] = ratios
            else:
                updated.pop("per_resource", None)
            db.set_resource_cap(resource, updated)
            _refresh_resource_caps_cache(context, db)
            caps_snapshot = _runtime_resource_caps(context, config, db)
            _apply_caps_to_all_countries(db, caps_snapshot)
            state["stage"] = "detail"
            state.pop("ratio_base", None)
            highlight = (
                tr(
                    "highlights.ratio_removed",
                    "<i>Ratio for {base} removed.</i>",
                    base=escape(
                        format_resource_label(
                            base_resource, emoji_map, translator=translate
                        )
                    ),
                )
            )
            await _render_resource_cap_detail(context, state, db, resource, query=query, highlight=highlight)
            return
        if action == "edit":
            base_resource = state.get("ratio_base")
            if not base_resource:
                await query.answer(
                    tr("alerts.ratio_select_first", "Select a ratio first"),
                    show_alert=True,
                )
                return
            label = format_resource_label(resource, emoji_map, translator=translate)
            base_label = format_resource_label(
                base_resource, emoji_map, translator=translate
            )
            header = tr(
                "inputs.ratio_edit_header",
                "Enter a new ratio for <b>{target}</b> per <b>{base}</b>:",
                target=escape(label),
                base=escape(base_label),
            )
            state["stage"] = "ratio"
            state["input_header"] = header
            state["input_back_callback"] = "admin:resource_caps:ratio:back"
            state["input_cancel_callback"] = "admin:panel:back"
            _set_awaiting_input(
                context,
                {
                    "flow": "admin",
                    "handler": "resource_caps_ratio_update",
                    "input_type": "float",
                },
            )
            await _display_input_prompt(context, state, header, query=query)
            return
        await query.answer()
        return

    await query.answer()


async def _apply_resource_cap_add(
    context, config: BotConfig, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator")
    raw_name = value_text.strip().lower()
    normalized = re.sub(r"[^a-z0-9_\s-]", "", raw_name)
    normalized = normalized.replace("-", " ")
    normalized = re.sub(r"\s+", "_", normalized).strip("_")
    if not normalized:
        if user_message is not None:
            await user_message.reply_text(
                "Please provide a resource name using letters, numbers, or underscores.",
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(context, state, state.get("input_header", "Enter a resource name"))
        return

    emoji_map = _resource_emojis(context)
    existing = db.get_resource_caps()
    if normalized in existing:
        _clear_awaiting_input(context)
        state["resource"] = normalized
        state["stage"] = "detail"
        highlight = (
            "<i>"
            f"{escape(format_resource_label(normalized, emoji_map, translator=translate))}"
            " already exists.</i>"
        )
        await _render_resource_cap_detail(context, state, db, normalized, highlight=highlight)
        return

    db.set_resource_cap(normalized, {})
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
    _clear_awaiting_input(context)
    state["resource"] = normalized
    state["stage"] = "detail"
    highlight = (
        "<i>"
        f"{escape(format_resource_label(normalized, emoji_map, translator=translate))}"
        " cap created.</i>"
    )
    await _render_resource_cap_detail(context, state, db, normalized, highlight=highlight)


async def _apply_resource_cap_bound(
    context,
    config: BotConfig,
    db: Database,
    value: int,
    field: str,
    user_message=None,
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    resource = state.get("resource")
    if not resource:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_resource_caps",
                    "alerts.selection_invalid",
                    default=(
                        "Resource selection is no longer valid. Please reopen the admin panel."
                    ),
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    caps = db.get_resource_caps()
    entry = caps.get(resource)
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated[field] = int(value)
    db.set_resource_cap(resource, updated)
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
    _clear_awaiting_input(context)
    value_display = escape(str(int(value)))
    highlight = translate(
        "admin_resource_caps",
        "highlights.minimum_set" if field == "min" else "highlights.maximum_set",
        default=(
            "<i>Minimum set to <code>{value}</code>.</i>"
            if field == "min"
            else "<i>Maximum set to <code>{value}</code>.</i>"
        ),
        value=value_display,
    )
    await _render_resource_cap_detail(context, state, db, resource, highlight=highlight)


async def _apply_resource_cap_ratio_add(
    context, config: BotConfig, db: Database, value_text: str, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    resource = state.get("resource")
    if not resource:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "alerts.selection_invalid",
                    "Resource selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    tokens = [segment for segment in re.split(r"[\s,]+", value_text.strip()) if segment]
    if len(tokens) != 2:
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "ratio.instructions",
                    "Please provide a base resource and ratio, e.g. <code>steel 1.5</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                tr("ratio.input_prompt", "Enter the ratio"),
            ),
        )
        return

    base_token = re.sub(r"[^a-z0-9_\s-]", "", tokens[0].lower())
    base_token = base_token.replace("-", " ")
    base_token = re.sub(r"\s+", "_", base_token).strip("_")
    if not base_token:
        if user_message is not None:
            await user_message.reply_text(
                tr("ratio.base_required", "Please specify a valid base resource name."),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                tr("ratio.input_prompt", "Enter the ratio"),
            ),
        )
        return

    ratio_text = tokens[1].replace(",", ".")
    try:
        ratio_value = float(ratio_text)
    except ValueError:
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "ratio.number_required",
                    "Ratio must be a number, e.g. <code>1.25</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        await _display_input_prompt(
            context,
            state,
            state.get(
                "input_header",
                tr("ratio.input_prompt", "Enter the ratio"),
            ),
        )
        return

    caps = db.get_resource_caps()
    entry = caps.get(resource)
    ratios = dict(entry.get("per_resource", {})) if isinstance(entry, dict) else {}
    ratios[base_token] = ratio_value
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated["per_resource"] = ratios
    db.set_resource_cap(resource, updated)
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
    _clear_awaiting_input(context)
    emoji_map = _resource_emojis(context)
    highlight = tr(
        "highlights.ratio_set",
        "<i>Ratio for {base} set to <code>{value}</code>.</i>",
        base=escape(format_resource_label(base_token, emoji_map, translator=translate)),
        value=escape(_format_ratio_value(ratio_value)),
    )
    state["stage"] = "detail"
    state["ratio_base"] = base_token
    await _render_resource_cap_detail(context, state, db, resource, highlight=highlight)


async def _apply_resource_cap_ratio_update(
    context, config: BotConfig, db: Database, value: float, user_message=None
) -> None:
    state = _admin_state(context)
    translate = state.get("translator") or _admin_translator(context)
    state["translator"] = translate
    tr = lambda key, default, **kwargs: translate(
        "admin_resource_caps", key, default=default, **kwargs
    )
    resource = state.get("resource")
    base_resource = state.get("ratio_base")
    if not resource or not base_resource:
        _clear_awaiting_input(context)
        if user_message is not None:
            await user_message.reply_text(
                tr(
                    "alerts.ratio_selection_invalid",
                    "Ratio selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        return

    caps = db.get_resource_caps()
    entry = caps.get(resource)
    ratios = dict(entry.get("per_resource", {})) if isinstance(entry, dict) else {}
    ratios[base_resource] = float(value)
    updated = dict(entry) if isinstance(entry, dict) else {}
    updated["per_resource"] = ratios
    db.set_resource_cap(resource, updated)
    _refresh_resource_caps_cache(context, db)
    caps_snapshot = _runtime_resource_caps(context, config, db)
    _apply_caps_to_all_countries(db, caps_snapshot)
    _clear_awaiting_input(context)
    highlight = tr(
        "highlights.ratio_updated",
        "<i>Ratio updated to <code>{value}</code>.</i>",
        value=escape(_format_ratio_value(value)),
    )
    await _render_resource_cap_ratio(context, state, db, resource, base_resource, highlight=highlight)


async def _apply_modifier_update(
    context, config: BotConfig, db: Database, value: float, user_message=None
) -> None:
    state = _admin_state(context)
    country = state.get("country")
    modifier = state.get("modifier")
    translate = _admin_translator(context)
    if not country or not modifier:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_modifiers",
                    "selection_invalid",
                    default="Modifier selection is no longer valid. Please try again.",
                )
            )
        _clear_admin_state(context)
        return

    def mutator(data: Dict[str, Dict]) -> None:
        country_data = data.get("countries", {}).get(country)
        if not country_data:
            return
        modifiers = country_data.setdefault("modifiers", {})
        modifiers[_canonical_modifier_key(modifier)] = value

    db.update(mutator)
    message_context = state.get("message_context")
    value_display = f"{value:g}"
    text = translate(
        "admin_modifiers",
        "update_confirmation",
        default="Modifier <b>{modifier}</b> for <b>{country}</b> set to <b>{value}</b>.",
        modifier=escape(str(modifier)),
        country=escape(str(country)),
        value=escape(value_display),
    )
    _clear_admin_state(context)
    if message_context:
        await context.bot.edit_message_text(
            text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
    elif user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML)



async def _apply_rule_modifier_update(
    context,
    config: BotConfig,
    db: Database,
    value: float,
    user_message=None,
) -> None:
    state = _admin_state(context)
    rule_name = state.get("rule")
    modifier = state.get("modifier")
    translate = _admin_translator(context)
    if not rule_name or not modifier:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_rules",
                    "selection_invalid",
                    default="Rule selection is no longer valid. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_awaiting_input(context)
        return

    constraints = state.get("modifier_constraints", {})
    value_type = constraints.get("type", "float")
    numeric_value: Any
    if value_type == "int":
        numeric_value = int(value)
    else:
        numeric_value = float(value)

    min_value = constraints.get("min")
    max_value = constraints.get("max")
    error_prompt = state.get("modifier_error")

    if min_value is not None and numeric_value < min_value:
        if user_message is not None:
            await user_message.reply_text(
                error_prompt
                or translate(
                    "admin_rules",
                    "error_value_min",
                    default="Value must be at least {min}.",
                    min=escape(str(min_value)),
                ),
                parse_mode=ParseMode.HTML,
            )
        header = state.get("input_header") or translate(
            "admin_rules",
            "input_header_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header)
        return
    if max_value is not None and numeric_value > max_value:
        if user_message is not None:
            await user_message.reply_text(
                error_prompt
                or translate(
                    "admin_rules",
                    "error_value_max",
                    default="Value must be at most {max}.",
                    max=escape(str(max_value)),
                ),
                parse_mode=ParseMode.HTML,
            )
        header = state.get("input_header") or translate(
            "admin_rules",
            "input_header_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header)
        return

    result = {"status": "missing"}

    def mutator(data: Dict[str, Any]) -> None:
        entry = data.setdefault("rules", {}).get(rule_name)
        if not isinstance(entry, dict):
            return
        modifiers = entry.setdefault("modifiers", {})
        modifiers[modifier] = numeric_value
        result["status"] = "ok"

    db.update(mutator)
    if result["status"] != "ok":
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_rules",
                    "rule_missing_message",
                    default="Rule no longer exists. Please reopen the admin panel.",
                ),
                parse_mode=ParseMode.HTML,
            )
        _clear_awaiting_input(context)
        await _render_rules_menu(context, state, db)
        return

    _clear_awaiting_input(context)
    _refresh_rules_cache(context, db)
    display_value = _format_global_variable_value(numeric_value)
    rule_label = _rule_label(rule_name)
    modifier_label = _rule_modifier_label(rule_name, modifier)
    confirmation = translate(
        "admin_rules",
        "modifier_update_confirmation",
        default=(
            "<b>{modifier}</b> for <b>{rule}</b> set to <code>{value}</code>."
        ),
        modifier=escape(modifier_label),
        rule=escape(rule_label),
        value=escape(display_value),
    )
    if user_message is not None:
        await user_message.reply_text(confirmation, parse_mode=ParseMode.HTML)

    highlight = translate(
        "admin_rules",
        "modifier_update_highlight",
        default="<i>{modifier} updated to <code>{value}</code>.</i>",
        modifier=escape(modifier_label),
        value=escape(display_value),
    )
    state["stage"] = "detail"
    await _render_rule_detail(context, state, db, rule_name, highlight=highlight)


def _passive_effect_field_label(field: str, translate: Translator) -> str:
    return (
        translate(
            "admin_passive_effects",
            f"field_{field}",
            default=field.replace("_", " ").title(),
        )
        or field.replace("_", " ").title()
    )


def _update_passive_effect_entry(
    config: BotConfig,
    db: Database,
    effect_id: str,
    update_fn: Callable[[Dict[str, Any]], None],
) -> Optional[Dict[str, Any]]:
    result: Dict[str, Any] = {"updated": False, "entry": None}

    def mutator(data: Dict[str, Any]) -> None:
        effects = data.get("passive_effects")
        if not isinstance(effects, list) or not effects:
            effects = passive_effects_to_dict(config.passive_effects)
        else:
            effects = list(effects)
        for idx, entry in enumerate(effects):
            if not isinstance(entry, dict):
                continue
            if str(entry.get("id", "")).strip() != effect_id:
                continue
            updated = dict(entry)
            update_fn(updated)
            effects[idx] = updated
            result["updated"] = True
            break
        normalised = passive_effects_to_dict(parse_passive_effects(effects))
        data["passive_effects"] = normalised
        if result["updated"]:
            result["entry"] = next(
                (
                    entry
                    for entry in normalised
                    if str(entry.get("id", "")).strip() == effect_id
                ),
                None,
            )

    db.update(mutator)
    if result["updated"]:
        return result["entry"]
    return None


async def _apply_passive_effect_update(
    context,
    config: BotConfig,
    db: Database,
    value: Any,
    *,
    raw_text: Optional[str] = None,
    user_message=None,
) -> None:
    state = _admin_state(context)
    effect_id = state.get("passive_effect_id")
    field = state.get("passive_effect_field")
    translate = _admin_translator(context)
    if not effect_id or not field:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_passive_effects",
                    "selection_invalid",
                    default="Passive effect selection expired.",
                )
            )
        _clear_awaiting_input(context)
        return

    parsed_value = value
    if field in {"resource_changes", "global_changes"}:
        parsed_value = _parse_passive_effect_map(raw_text or "", value_type="int")
    elif field in {"per_resource", "per_building"}:
        parsed_value = _parse_passive_effect_map(raw_text or "", value_type="float")
    elif field == "countries":
        parsed_value = _parse_passive_effect_countries(raw_text)

    if parsed_value is None:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_passive_effects",
                    "map_invalid",
                    default="Please provide entries in the format <code>key: value</code>.",
                ),
                parse_mode=ParseMode.HTML,
            )
        header = state.get("input_header") or translate(
            "admin_passive_effects",
            "input_header_default",
            default="Enter a value",
        )
        await _display_input_prompt(context, state, header)
        return

    if field in {"interval", "start_move", "end_move"}:
        try:
            parsed_int = int(parsed_value)
        except (TypeError, ValueError):
            parsed_int = 0
        if parsed_int < 1:
            if user_message is not None:
                await user_message.reply_text(
                    translate(
                        "admin_passive_effects",
                        "error_positive_int",
                        default="Value must be a positive integer.",
                    )
                )
            header = state.get("input_header") or translate(
                "admin_passive_effects",
                "input_header_default",
                default="Enter a value",
            )
            await _display_input_prompt(context, state, header)
            return
        parsed_value = parsed_int

    if field == "end_move":
        snapshot = db.snapshot()
        effects = _resolve_passive_effects_snapshot(snapshot, config)
        current_entry = next(
            (entry for entry in effects if str(entry.get("id", "")).strip() == effect_id),
            None,
        )
        if isinstance(current_entry, dict):
            start_move = _coerce_passive_effect_int(current_entry, "start_move", 1)
            if parsed_value < start_move:
                if user_message is not None:
                    await user_message.reply_text(
                        translate(
                            "admin_passive_effects",
                            "error_end_before_start",
                            default="End move must be greater than or equal to the start move.",
                        )
                    )
                header = state.get("input_header") or translate(
                    "admin_passive_effects",
                    "input_header_default",
                    default="Enter a value",
                )
                await _display_input_prompt(context, state, header)
                return

    def updater(entry: Dict[str, Any]) -> None:
        if field in {"resource_changes", "global_changes", "per_resource", "per_building", "countries"}:
            if parsed_value:
                entry[field] = parsed_value
            else:
                entry.pop(field, None)
        else:
            entry[field] = parsed_value

    updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
    if updated_entry is None:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_passive_effects",
                    "effect_not_found",
                    default="Passive effect not found.",
                )
            )
        _clear_awaiting_input(context)
        await _render_passive_effects_menu(context, state, config, db)
        return

    _clear_awaiting_input(context)
    field_label = _passive_effect_field_label(field, translate)
    highlight = translate(
        "admin_passive_effects",
        "update_highlight",
        default="<i>{field} updated.</i>",
        field=escape(field_label),
    )
    await _render_passive_effect_detail(
        context,
        state,
        config,
        db,
        effect_id,
        highlight=highlight,
    )

async def _apply_player_assignment(
    context, config: BotConfig, db: Database, user_id: int, user_message=None
) -> None:
    state = _admin_state(context)
    country = state.get("country")
    translate = _admin_translator(context)
    if not country:
        if user_message is not None:
            await user_message.reply_text(
                translate(
                    "admin_assign_player",
                    "select_country_before_assign",
                    default="Select a country before assigning a player.",
                )
            )
        return
    actor = actor_from_user(getattr(user_message, "from_user", None), role="admin")
    timestamp = time.time()
    snapshot_before = db.snapshot()
    previous_entry = snapshot_before.get("players", {}).get(str(user_id), {})
    previous_country = previous_entry.get("country")
    try:
        chat = await context.bot.get_chat(user_id)
        name = chat.full_name
    except Exception:
        snapshot = db.snapshot()
        player_info = snapshot.get("players", {}).get(str(user_id))
        name = (player_info or {}).get("name") or str(user_id)
    db.assign_player(user_id, country, name=name)
    snapshot_after = db.snapshot()
    new_entry = snapshot_after.get("players", {}).get(str(user_id), {})
    log_game_event(
        "admin_player_assignment",
        actor=actor,
        target_country=country,
        resources_before={},
        resources_after={},
        metadata={
            "player_id": user_id,
            "player_name": name,
            "previous_country": previous_country,
            "new_country": new_entry.get("country"),
            "handler": "_apply_player_assignment",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    message_context = state.get("message_context")
    text = translate(
        "admin_panel",
        "player_assigned",
        default="Player <b>{player}</b> assigned to <b>{country}</b>.",
        player=escape(name),
        country=escape(country),
    )
    _clear_admin_state(context)
    if message_context:
        await context.bot.edit_message_text(
            text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
    elif user_message is not None:
        await user_message.reply_text(text, parse_mode=ParseMode.HTML)


async def _apply_admin_promotion(
    context,
    config: BotConfig,
    db: Database,
    user_id: int,
    *,
    query=None,
    message=None,
    toggle: bool = False,
    enable: Optional[bool] = None,
) -> None:
    existing_admins = _role_active_ids("admin", config, db)
    locked_admins = _role_locked_ids("admin", config, db)
    translate = _admin_translator(context)
    is_admin = user_id in existing_admins or user_id in locked_admins

    if toggle:
        enable = not is_admin
    if enable is None:
        enable = True

    if enable and is_admin:
        if query is not None:
            await query.answer(
                translate(
                    "admin_add_admin",
                    "already_admin_alert",
                    default="Already an admin",
                )
            )
        elif message is not None:
            await message.reply_text(
                translate(
                    "admin_add_admin",
                    "already_admin_reply",
                    default="User is already an admin.",
                )
            )
        return

    if not enable:
        if user_id in locked_admins:
            warning = translate(
                "admin_add_admin",
                "locked_admin_alert",
                default="This admin entry cannot be removed.",
            )
            if query is not None:
                await query.answer(warning, show_alert=True)
            elif message is not None:
                await message.reply_text(warning)
            return
        if user_id not in db.list_admins():
            warning = translate(
                "admin_add_admin",
                "not_admin_alert",
                default="User is not in the admin list.",
            )
            if query is not None:
                await query.answer(warning, show_alert=True)
            elif message is not None:
                await message.reply_text(warning)
            return

    initiator = getattr(query, "from_user", None) or getattr(message, "from_user", None)
    actor = actor_from_user(initiator, role="admin")
    timestamp = time.time()
    snapshot_before = db.snapshot()
    previous_admins = snapshot_before.get("admins", []) if isinstance(snapshot_before, dict) else []
    try:
        chat = await context.bot.get_chat(user_id)
        display = chat.full_name
    except Exception:
        display = str(user_id)

    if enable:
        db.add_admin(user_id)
    else:
        db.remove_admin(user_id)
    updated_admins = db.list_admins()
    _sync_role_environment("admin", config, db)

    event = "admin_promotion" if enable else "admin_removal"
    log_game_event(
        event,
        actor=actor,
        target_country=None,
        resources_before={},
        resources_after={},
        metadata={
            "promoted_user": user_id,
            "previous_admins": previous_admins,
            "updated_admins": updated_admins,
            "handler": "_apply_admin_promotion",
        },
        timestamp=timestamp,
        logger=game_logger,
    )
    text = translate(
        "admin_panel",
        "admin_added" if enable else "admin_removed",
        default=(
            "User <b>{user}</b> added to the admin list."
            if enable
            else "User <b>{user}</b> removed from the admin list."
        ),
        user=escape(display),
    )
    if query is not None and query.message is not None:
        await query.edit_message_text(
            text,
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
        _clear_admin_state(context)
        return

    state = _admin_state(context)
    message_context = state.get("message_context")
    _clear_admin_state(context)
    if message_context:
        await context.bot.edit_message_text(
            text,
            chat_id=message_context["chat_id"],
            message_id=message_context["message_id"],
            parse_mode=ParseMode.HTML,
            reply_markup=admin_panel_keyboard(translate),
        )
    elif message is not None:
        await message.reply_text(text, parse_mode=ParseMode.HTML)

async def _admin_rules(query, params: List[str], context, config: BotConfig, db: Database) -> None:
    state = _admin_state(context)
    state["flow"] = "rules"
    state.pop("modifier", None)
    state.pop("modifier_constraints", None)
    state.pop("modifier_error", None)
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate

    if not params:
        state["stage"] = "list"
        state.pop("rule", None)
        await _render_rules_menu(context, state, db, query=query)
        return

    command = params[0]

    if command == "back":
        state["stage"] = "list"
        state.pop("rule", None)
        await _render_rules_menu(context, state, db, query=query)
        return

    if command == "detail":
        rule_name = state.get("rule")
        if not rule_name:
            await query.answer(
                translate(
                    "admin_rules",
                    "selection_expired",
                    default="Rule selection expired",
                ),
                show_alert=True,
            )
            await _render_rules_menu(context, state, db, query=query)
            return
        await _render_rule_detail(context, state, db, rule_name, query=query)
        return

    if command == "select" and len(params) > 1:
        token = params[1]
        rule_name = _resolve_keyboard_token(context, "admin:rules", token)
        if not rule_name:
            await query.answer(
                translate(
                    "admin_rules",
                    "rule_unavailable",
                    default="Rule not available",
                ),
                show_alert=True,
            )
            return
        state["stage"] = "detail"
        state["rule"] = rule_name
        await _render_rule_detail(context, state, db, rule_name, query=query)
        return

    if command == "toggle" and len(params) > 1:
        rule_name = params[1]
        result = {"updated": False, "enabled": False}

        def mutator(data: Dict[str, Any]) -> None:
            entry = data.setdefault("rules", {}).get(rule_name)
            if not isinstance(entry, dict):
                return
            entry["enabled"] = not bool(entry.get("enabled", False))
            result["updated"] = True
            result["enabled"] = entry["enabled"]

        db.update(mutator)
        if not result["updated"]:
            await query.answer(
                translate(
                    "admin_rules",
                    "rule_not_found",
                    default="Rule not found",
                ),
                show_alert=True,
            )
            await _render_rules_menu(context, state, db, query=query)
            return

        _refresh_rules_cache(context, db)
        state["stage"] = "detail"
        state["rule"] = rule_name
        status_label = translate(
            "admin_rules",
            "status_enabled" if result["enabled"] else "status_disabled",
            default=ADMIN_RULES_STATUS_ENABLED if result["enabled"] else ADMIN_RULES_STATUS_DISABLED,
        )
        status_text = status_label.strip().lower() if status_label else (
            ADMIN_RULES_STATUS_ENABLED_SUMMARY
            if result["enabled"]
            else ADMIN_RULES_STATUS_DISABLED_SUMMARY
        )
        highlight = translate(
            "admin_rules",
            "status_toggle_highlight",
            default="<i>Rule is now {status}.</i>",
            status=escape(status_text),
        )
        await _render_rule_detail(context, state, db, rule_name, query=query, highlight=highlight)
        return

    if command == "modifier" and len(params) > 2:
        rule_name = params[1]
        token = params[2]
        namespace = f"admin:rules:modifier:{rule_name}"
        modifier = _resolve_keyboard_token(context, namespace, token)
        if not modifier:
            await query.answer(
                translate(
                    "admin_rules",
                    "modifier_unavailable",
                    default="Modifier not available",
                ),
                show_alert=True,
            )
            return
        snapshot = db.snapshot()
        info = snapshot.get("rules", {}).get(rule_name)
        if not isinstance(info, dict):
            await query.answer(
                translate(
                    "admin_rules",
                    "rule_not_found",
                    default="Rule not found",
                ),
                show_alert=True,
            )
            await _render_rules_menu(context, state, db, query=query)
            return
        modifiers = info.get("modifiers") if isinstance(info.get("modifiers"), dict) else {}
        current_value = modifiers.get(modifier)
        rule_label = _rule_label(rule_name)
        modifier_label = _rule_modifier_label(rule_name, modifier)
        current_display = (
            _format_global_variable_value(current_value)
            if current_value is not None
            else translate(
                "admin_rules",
                "modifier_unset",
                default="unset",
            )
        )
        constraints = _rule_modifier_metadata(rule_name, modifier)
        input_type = constraints.get("type", "float")
        state["stage"] = "modifier"
        state["rule"] = rule_name
        state["modifier"] = modifier
        header = translate(
            "admin_rules",
            "input_header_modifier",
            default=(
                "Enter a new value for <b>{modifier}</b> in <b>{rule}</b> "
                "(current: <code>{current}</code>)."
            ),
            modifier=escape(modifier_label),
            rule=escape(rule_label),
            current=escape(str(current_display)),
        )
        state["input_header"] = header
        state["input_back_callback"] = "admin:rules:detail"
        state["input_cancel_callback"] = "admin:panel:back"
        state["modifier_constraints"] = constraints
        min_value = constraints.get("min")
        max_value = constraints.get("max")
        if min_value is not None or max_value is not None:
            if min_value is not None and max_value is not None:
                error_prompt = translate(
                    "admin_modifiers",
                    "error_value_between",
                    default="Please provide a value between {min} and {max}.",
                    min=escape(str(min_value)),
                    max=escape(str(max_value)),
                )
            elif min_value is not None:
                error_prompt = translate(
                    "admin_modifiers",
                    "error_value_min",
                    default="Please provide a value greater than or equal to {min}.",
                    min=escape(str(min_value)),
                )
            else:
                error_prompt = translate(
                    "admin_modifiers",
                    "error_value_max",
                    default="Please provide a value less than or equal to {max}.",
                    max=escape(str(max_value)),
                )
            state["modifier_error"] = error_prompt
        else:
            state.pop("modifier_error", None)
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "rule_modifier",
                "input_type": "int" if input_type == "int" else "float",
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()


async def _admin_passive_effects(
    query,
    params: List[str],
    context,
    config: BotConfig,
    db: Database,
) -> None:
    state = _admin_state(context)
    state["flow"] = "passive_effects"
    translate = _admin_translator(context, query.from_user.id if query else None)
    state["translator"] = translate

    if not params:
        state["stage"] = "list"
        state.pop("passive_effect_id", None)
        await _render_passive_effects_menu(context, state, config, db, query=query)
        return

    command = params[0]

    if command == "back":
        state["stage"] = "list"
        state.pop("passive_effect_id", None)
        await _render_passive_effects_menu(context, state, config, db, query=query)
        return

    if command == "detail":
        effect_id = state.get("passive_effect_id")
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "selection_expired",
                    default="Passive effect selection expired.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
        )
        return

    if command == "select" and len(params) > 1:
        token = params[1]
        effect_id = _resolve_keyboard_token(context, "admin:passive_effects", token)
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "effect_unavailable",
                    default="Passive effect not available.",
                ),
                show_alert=True,
            )
            return
        state["stage"] = "detail"
        state["passive_effect_id"] = effect_id
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
        )
        return

    if command == "toggle" and len(params) > 1:
        effect_id = params[1]

        def updater(entry: Dict[str, Any]) -> None:
            entry["enabled"] = not bool(entry.get("enabled", True))

        updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
        if updated_entry is None:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "effect_not_found",
                    default="Passive effect not found.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        state["stage"] = "detail"
        state["passive_effect_id"] = effect_id
        status_label = _passive_effect_status_label(
            bool(updated_entry.get("enabled", True)), translate
        ).lower()
        highlight = translate(
            "admin_passive_effects",
            "status_toggle_highlight",
            default="<i>Effect is now {status}.</i>",
            status=escape(status_label),
        )
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
            highlight=highlight,
        )
        return

    if command == "clear" and len(params) > 1 and params[1] == "end_move":
        effect_id = state.get("passive_effect_id")
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "selection_expired",
                    default="Passive effect selection expired.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return

        def updater(entry: Dict[str, Any]) -> None:
            entry.pop("end_move", None)

        updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
        if updated_entry is None:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "effect_not_found",
                    default="Passive effect not found.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        highlight = translate(
            "admin_passive_effects",
            "end_move_cleared",
            default="<i>End move cleared.</i>",
        )
        await _render_passive_effect_detail(
            context,
            state,
            config,
            db,
            effect_id,
            query=query,
            highlight=highlight,
        )
        return

    if command == "edit" and len(params) > 1:
        field = params[1]
        effect_id = state.get("passive_effect_id")
        if not effect_id:
            await query.answer(
                translate(
                    "admin_passive_effects",
                    "selection_expired",
                    default="Passive effect selection expired.",
                ),
                show_alert=True,
            )
            await _render_passive_effects_menu(context, state, config, db, query=query)
            return
        if field == "scope":
            def updater(entry: Dict[str, Any]) -> None:
                scope = str(entry.get("scope", "country")).strip().lower()
                entry["scope"] = "global" if scope != "global" else "country"

            updated_entry = _update_passive_effect_entry(config, db, effect_id, updater)
            if updated_entry is None:
                await query.answer(
                    translate(
                        "admin_passive_effects",
                        "effect_not_found",
                        default="Passive effect not found.",
                    ),
                    show_alert=True,
                )
                await _render_passive_effects_menu(context, state, config, db, query=query)
                return
            new_scope = _passive_effect_scope_label(
                str(updated_entry.get("scope", "country")), translate
            ).lower()
            highlight = translate(
                "admin_passive_effects",
                "scope_updated_highlight",
                default="<i>Scope updated to {scope}.</i>",
                scope=escape(new_scope),
            )
            await _render_passive_effect_detail(
                context,
                state,
                config,
                db,
                effect_id,
                query=query,
                highlight=highlight,
            )
            return

        headers = {
            "interval": translate(
                "admin_passive_effects",
                "input_interval",
                default="Enter the interval (number of moves between applications).",
            ),
            "start_move": translate(
                "admin_passive_effects",
                "input_start_move",
                default="Enter the move number when this effect starts.",
            ),
            "end_move": translate(
                "admin_passive_effects",
                "input_end_move",
                default="Enter the move number when this effect ends.",
            ),
            "countries": translate(
                "admin_passive_effects",
                "input_countries",
                default="Enter country names separated by commas or new lines.",
            ),
            "resource_changes": translate(
                "admin_passive_effects",
                "input_resource_changes",
                default=(
                    "Enter resource changes as <code>resource: value</code> per line."
                ),
            ),
            "global_changes": translate(
                "admin_passive_effects",
                "input_global_changes",
                default=(
                    "Enter global changes as <code>variable: value</code> per line."
                ),
            ),
            "per_resource": translate(
                "admin_passive_effects",
                "input_per_resource",
                default=(
                    "Enter per-resource ratios as <code>resource: ratio</code> per line."
                ),
            ),
            "per_building": translate(
                "admin_passive_effects",
                "input_per_building",
                default=(
                    "Enter per-building ratios as <code>building: ratio</code> per line."
                ),
            ),
        }
        header = headers.get(field)
        if header is None:
            await query.answer()
            return
        state["stage"] = "edit"
        state["passive_effect_field"] = field
        state["input_header"] = header
        state["input_back_callback"] = "admin:passive_effects:detail"
        state["input_cancel_callback"] = "admin:passive_effects:back"
        state["passive_effect_id"] = effect_id
        input_type = "int" if field in {"interval", "start_move", "end_move"} else "string"
        _set_awaiting_input(
            context,
            {
                "flow": "admin",
                "handler": "passive_effect_update",
                "input_type": input_type,
            },
        )
        await _display_input_prompt(context, state, header, query=query)
        return

    await query.answer()

async def perform_next_move(context, config: BotConfig, db: Database) -> None:
    timestamp = time.time()
    actor = system_actor("next_move")
    rules_source: Dict[str, Any] = {}
    if context.application:
        rules_value = context.application.bot_data.get("rules")
        if isinstance(rules_value, dict):
            rules_source = dict(rules_value)
    if not rules_source and config.rules:
        rules_source = {name: rule.dict() for name, rule in config.rules.items()}

    before_snapshot = db.snapshot()
    passive_effects: List[Dict[str, Any]] = []
    raw_passive_effects = (
        before_snapshot.get("passive_effects") if isinstance(before_snapshot, dict) else None
    )
    if isinstance(raw_passive_effects, list) and raw_passive_effects:
        passive_effects = list(raw_passive_effects)
    elif config.passive_effects:
        passive_effects = passive_effects_to_dict(config.passive_effects)
    tracked_resources = {"money", "divisions", "ships"}
    before_states: Dict[str, Dict[str, int]] = {}
    for name, info in before_snapshot.get("countries", {}).items():
        resources = info.get("resources", {}) if isinstance(info, dict) else {}
        before_states[name] = {
            key: int(resources.get(key, 0)) for key in tracked_resources
        }

    applied_decisions: Dict[str, Dict[str, Any]] = {}
    failed_decisions: Dict[str, Dict[str, Any]] = {}
    applied_passive_effects: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    applied_global_passive_effects: List[Dict[str, Any]] = []
    passive_before_states: Dict[str, Dict[str, int]] = {}
    passive_before_globals: Dict[str, int] = {}

    def mutator(data: Dict[str, Dict]) -> None:
        global_vars = data.setdefault("global_variables", {})
        move_number = _current_move_number(data)
        decisions = data.setdefault("control_decisions", {})
        choices = data.setdefault("control_decision_choices", {})
        history = data.setdefault("control_decision_history", {})
        for name, info in data["countries"].items():
            country = build_country(info)
            money_income, divisions_gain, ships_gain = calculate_production(
                country, rules_source
            )
            info.setdefault("resources", {})
            info["resources"]["money"] = info["resources"].get("money", 0) + money_income
            info["resources"]["divisions"] = info["resources"].get("divisions", 0) + divisions_gain
            info["resources"]["ships"] = info["resources"].get("ships", 0) + ships_gain
            selection = choices.get(name)
            applied_entry: Optional[Dict[str, Any]] = None
            if selection and int(selection.get("move", 0)) == move_number:
                try:
                    selected_number = int(selection.get("number"))
                except (TypeError, ValueError):
                    selected_number = None
                if selected_number is not None:
                    applied_entry = next(
                        (
                            entry
                            for entry in decisions.get(name, [])
                            if int(entry.get("number", -1)) == selected_number
                        ),
                        None,
                    )
                if applied_entry:
                    local_failed, foreign_failed = _control_decision_condition_failures(
                        applied_entry, data, name
                    )
                    if foreign_failed:
                        failed_decisions[name] = {
                            "number": applied_entry.get("number"),
                            "name": applied_entry.get("name"),
                        }
                    if local_failed or foreign_failed:
                        applied_entry = None
                if applied_entry and _control_decision_projection_has_negative(
                    data, name, applied_entry
                ):
                    failed_decisions[name] = {
                        "number": applied_entry.get("number"),
                        "name": applied_entry.get("name"),
                    }
                    applied_entry = None
                if applied_entry:
                    for resource, delta in applied_entry.get("resource_changes", {}).items():
                        try:
                            change = int(delta)
                        except (TypeError, ValueError):
                            continue
                        storage = resource_storage_for_country(info, resource)
                        storage[resource] = int(storage.get(resource, 0)) + change
                    for target_country, changes in _normalise_country_resource_changes(
                        applied_entry.get("country_resource_changes")
                    ).items():
                        target_info = data["countries"].get(target_country)
                        if not isinstance(target_info, dict):
                            continue
                        for resource, delta in changes.items():
                            try:
                                change = int(delta)
                            except (TypeError, ValueError):
                                continue
                            storage = resource_storage_for_country(
                                target_info, resource
                            )
                            storage[resource] = int(storage.get(resource, 0)) + change
                    for variable, delta in applied_entry.get("global_changes", {}).items():
                        try:
                            change = int(delta)
                        except (TypeError, ValueError):
                            continue
                        global_vars[variable] = int(global_vars.get(variable, 0)) + change
                    used_numbers = history.setdefault(name, {})
                    try:
                        applied_number = int(applied_entry.get("number"))
                    except (TypeError, ValueError):
                        applied_number = None
                    if applied_number is not None:
                        if not isinstance(used_numbers, dict):
                            used_numbers = {}
                            history[name] = used_numbers
                        used_numbers[applied_number] = (
                            int(used_numbers.get(applied_number, 0)) + 1
                        )
                    applied_decisions[name] = {
                        "number": applied_entry.get("number"),
                        "name": applied_entry.get("name"),
                        "resource_changes": applied_entry.get("resource_changes", {}),
                        "global_changes": applied_entry.get("global_changes", {}),
                        "country_resource_changes": applied_entry.get(
                            "country_resource_changes", {}
                        ),
                    }
        if passive_effects:
            for effect in passive_effects:
                if not isinstance(effect, dict) or not effect.get("enabled", True):
                    continue
                try:
                    interval = int(effect.get("interval", 1))
                except (TypeError, ValueError):
                    interval = 1
                if interval < 1:
                    interval = 1
                try:
                    start_move = int(effect.get("start_move", 1))
                except (TypeError, ValueError):
                    start_move = 1
                if start_move < 1:
                    start_move = 1
                end_move_raw = effect.get("end_move")
                try:
                    end_move = int(end_move_raw) if end_move_raw is not None else None
                except (TypeError, ValueError):
                    end_move = None
                if move_number < start_move:
                    continue
                if end_move is not None and move_number > end_move:
                    continue
                if (move_number - start_move) % interval != 0:
                    continue
                scope = str(effect.get("scope", "country")).strip().lower()
                effect_id = effect.get("id")
                if scope == "global":
                    applied_global_changes: Dict[str, int] = {}
                    for variable, delta in effect.get("global_changes", {}).items():
                        try:
                            change = int(delta)
                        except (TypeError, ValueError):
                            continue
                        if variable not in passive_before_globals:
                            try:
                                passive_before_globals[variable] = int(
                                    global_vars.get(variable, 0)
                                )
                            except (TypeError, ValueError):
                                passive_before_globals[variable] = 0
                        global_vars[variable] = int(global_vars.get(variable, 0)) + change
                        applied_global_changes[variable] = change
                    if applied_global_changes:
                        applied_global_passive_effects.append(
                            {
                                "id": effect_id,
                                "scope": "global",
                                "global_changes": applied_global_changes,
                                "interval": interval,
                                "start_move": start_move,
                                "end_move": end_move,
                            }
                        )
                    continue
                target_countries = {
                    country.casefold()
                    for country in (_parse_passive_effect_countries(effect.get("countries")) or [])
                }
                for name, info in data["countries"].items():
                    if target_countries and name.casefold() not in target_countries:
                        continue
                    applied_resource_changes: Dict[str, int] = {}
                    for resource, delta in effect.get("resource_changes", {}).items():
                        try:
                            change = int(delta)
                        except (TypeError, ValueError):
                            continue
                        if name not in passive_before_states:
                            passive_before_states[name] = {}
                        if resource not in passive_before_states[name]:
                            storage_before = resource_storage_for_country(
                                info, resource, normalize=False
                            )
                            try:
                                passive_before_states[name][resource] = int(
                                    storage_before.get(resource, 0)
                                )
                            except (TypeError, ValueError):
                                passive_before_states[name][resource] = 0
                        storage = resource_storage_for_country(info, resource)
                        storage[resource] = int(storage.get(resource, 0)) + change
                        applied_resource_changes[resource] = (
                            applied_resource_changes.get(resource, 0) + change
                        )
                    for resource, ratio in effect.get("per_building", {}).items():
                        try:
                            ratio_value = float(ratio)
                        except (TypeError, ValueError):
                            continue
                        storage_before = resource_storage_for_country(
                            info, resource, normalize=False
                        )
                        try:
                            base_amount = float(storage_before.get(resource, 0))
                        except (TypeError, ValueError):
                            base_amount = 0.0
                        change = int(base_amount * ratio_value)
                        if change == 0:
                            continue
                        if name not in passive_before_states:
                            passive_before_states[name] = {}
                        if resource not in passive_before_states[name]:
                            try:
                                passive_before_states[name][resource] = int(
                                    storage_before.get(resource, 0)
                                )
                            except (TypeError, ValueError):
                                passive_before_states[name][resource] = 0
                        storage = resource_storage_for_country(info, resource)
                        storage[resource] = int(storage.get(resource, 0)) + change
                        applied_resource_changes[resource] = (
                            applied_resource_changes.get(resource, 0) + change
                        )
                    if applied_resource_changes:
                        applied_passive_effects[name].append(
                            {
                                "id": effect_id,
                                "scope": "country",
                                "resource_changes": effect.get("resource_changes", {}),
                                "per_building": effect.get("per_building", {}),
                                "applied_changes": applied_resource_changes,
                                "interval": interval,
                                "start_move": start_move,
                                "end_move": end_move,
                            }
                        )
        for country_name, selection in list(choices.items()):
            if int(selection.get("move", 0)) == move_number:
                choices.pop(country_name, None)
        global_vars["move_number"] = move_number + 1

    db.update(mutator)

    # Enforce caps after production
    snapshot = db.snapshot()
    caps = _runtime_resource_caps(context, config, db)
    for name, info in snapshot.get("countries", {}).items():
        country = build_country(info)
        if caps:
            enforce_caps(country, caps)
        db.update(
            lambda data, country_name=name, resources=country.resources: data["countries"][country_name]["resources"].update(
                resources
            )
        )

    final_snapshot = db.snapshot()
    if applied_passive_effects or applied_global_passive_effects:
        for name, effects in applied_passive_effects.items():
            before_values = passive_before_states.get(name, {})
            if not before_values:
                continue
            info = final_snapshot.get("countries", {}).get(name, {})
            after_values: Dict[str, int] = {}
            for resource in before_values.keys():
                storage_after = resource_storage_for_country(
                    info, resource, normalize=False
                )
                try:
                    after_values[resource] = int(storage_after.get(resource, 0))
                except (TypeError, ValueError):
                    after_values[resource] = 0
            log_game_event(
                "next_move_passive_effects",
                actor=actor,
                target_country=name,
                resources_before=before_values,
                resources_after=after_values,
                metadata={
                    "handler": "perform_next_move",
                    "applied_passive_effects": effects,
                },
                timestamp=timestamp,
                logger=game_logger,
            )
        if applied_global_passive_effects:
            before_values = dict(passive_before_globals)
            after_values: Dict[str, int] = {}
            for variable in before_values.keys():
                try:
                    after_values[variable] = int(
                        final_snapshot.get("global_variables", {}).get(variable, 0)
                    )
                except (TypeError, ValueError):
                    after_values[variable] = 0
            log_game_event(
                "next_move_passive_effects",
                actor=actor,
                resources_before=before_values,
                resources_after=after_values,
                metadata={
                    "handler": "perform_next_move",
                    "applied_passive_effects": applied_global_passive_effects,
                },
                timestamp=timestamp,
                logger=game_logger,
            )
    for name, info in final_snapshot.get("countries", {}).items():
        resources = info.get("resources", {}) if isinstance(info, dict) else {}
        after_values = {key: int(resources.get(key, 0)) for key in tracked_resources}
        before_values = before_states.get(name, {key: 0 for key in tracked_resources})
        metadata = {
            "rules_applied": list(rules_source.keys()),
            "handler": "perform_next_move",
        }
        if name in applied_decisions:
            metadata["applied_decision"] = applied_decisions[name]
        if before_values != after_values or name in applied_decisions:
            log_game_event(
                "next_move_production",
                actor=actor,
                target_country=name,
                resources_before=before_values,
                resources_after=after_values,
                metadata=metadata,
                timestamp=timestamp,
                logger=game_logger,
            )

    countries = final_snapshot.get("countries", {}) if isinstance(final_snapshot, dict) else {}
    resource_emojis = _resource_emojis(context)
    move_number = max(1, _current_move_number(final_snapshot) - 1)

    async def send_move_decisions(player_id: int) -> None:
        translator = _get_translator(context, player_id)
        header = translator(
            "move_broadcast",
            "header",
            default="Move {move} control decisions:",
            move=move_number,
        )
        lines = [header]
        for country_name in sorted(countries.keys()):
            info = countries.get(country_name, {}) if isinstance(countries, dict) else {}
            flag = info.get("flag", "🏳️") if isinstance(info, dict) else "🏳️"
            country_label = f"{flag} {country_name}".strip()
            failed_decision = failed_decisions.get(country_name)
            decision = applied_decisions.get(country_name)
            if failed_decision:
                line = translator(
                    "move_broadcast",
                    "control_decision_failed",
                    default=(
                        "Country ({country}) control decision failed due to unmet foreign conditions"
                    ),
                    country=country_label,
                )
                lines.append(line)
                continue
            if not decision:
                line = translator(
                    "move_broadcast",
                    "no_decision",
                    default="Country ({country}) didn't perform any control decision this move",
                    country=country_label,
                )
                lines.append(line)
                continue
            decision_number = decision.get("number")
            decision_name = decision.get("name") or ""
            changes = _format_decision_changes(
                decision.get("resource_changes", {}),
                decision.get("global_changes", {}),
                _normalise_country_resource_changes(
                    decision.get("country_resource_changes")
                ),
                resource_emojis,
                translator,
            )
            decision_label = f"#{decision_number}" if decision_number is not None else "#?"
            name_suffix = f" {decision_name}".rstrip()
            lines.append(
                (
                    f"Country ({country_label}) selected decision "
                    f"{decision_label}{name_suffix}: {changes}"
                ).strip()
            )
        if applied_passive_effects or applied_global_passive_effects:
            summary_parts: List[str] = []
            if applied_global_passive_effects:
                global_ids = [
                    str(effect.get("id", "")).strip()
                    for effect in applied_global_passive_effects
                    if str(effect.get("id", "")).strip()
                ]
                if global_ids:
                    summary_parts.append(
                        translator(
                            "move_broadcast",
                            "passive_effects_global",
                            default="Global ({effects})",
                            effects=", ".join(global_ids),
                        )
                    )
            if applied_passive_effects:
                country_parts: List[str] = []
                for name, effects in applied_passive_effects.items():
                    if not effects:
                        continue
                    info = countries.get(name, {}) if isinstance(countries, dict) else {}
                    flag = info.get("flag", "🏳️") if isinstance(info, dict) else "🏳️"
                    label = f"{flag} {name}".strip()
                    effect_ids = [
                        str(effect.get("id", "")).strip()
                        for effect in effects
                        if str(effect.get("id", "")).strip()
                    ]
                    if effect_ids:
                        country_parts.append(f"{label} ({', '.join(effect_ids)})")
                if country_parts:
                    summary_parts.append(
                        translator(
                            "move_broadcast",
                            "passive_effects_country",
                            default="Countries: {effects}",
                            effects="; ".join(country_parts),
                        )
                    )
            if summary_parts:
                lines.append(
                    translator(
                        "move_broadcast",
                        "passive_effects_summary",
                        default="Passive effects applied: {summary}",
                        summary=" | ".join(summary_parts),
                    )
                )
        await context.bot.send_message(chat_id=player_id, text="\n".join(lines))

    await _broadcast_to_all_players(
        context,
        db,
        send_move_decisions,
        label="move decisions",
    )

    war_entries = (
        list(final_snapshot.get("wars", {}).values())
        if isinstance(final_snapshot, dict)
        else []
    )
    if war_entries:
        async def send_war_status(player_id: int) -> None:
            translator = _get_translator(context, player_id)
            war_lines = _format_war_status_lines(
                war_entries, countries, translator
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
            send_war_status,
            label="war status",
        )

    should_broadcast_trades = True
    if context.application:
        rules_cache = context.application.bot_data.get("rules")
        if isinstance(rules_cache, dict):
            entry = rules_cache.get("broadcast_standard_trades")
            if isinstance(entry, dict) and entry.get("enabled") is False:
                should_broadcast_trades = False

    if should_broadcast_trades:
        await broadcast_standard_trades(context, db, final_snapshot)


def main(config_path: Optional[Path] = None) -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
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
            raise RuntimeError("WEBHOOK_URL environment variable is required for webhook mode")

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
