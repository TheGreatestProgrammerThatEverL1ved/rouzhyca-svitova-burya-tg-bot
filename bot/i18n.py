"""Internationalisation helpers for the Telegram bot."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Protocol

from .config import BotConfig
from .campaign_localization import campaign_key


class Translator(Protocol):
    """Callable protocol describing a translator function."""

    def __call__(self, context: str, key: str, **kwargs: Any) -> str:
        ...


def _merge_contexts(
    base: Mapping[str, Mapping[str, str]],
    override: Mapping[str, Mapping[str, str]],
) -> Dict[str, Dict[str, str]]:
    merged: Dict[str, Dict[str, str]] = {}
    for context, messages in base.items():
        if isinstance(messages, Mapping):
            merged[context] = dict(messages)
    for context, messages in override.items():
        if not isinstance(messages, Mapping):
            continue
        context_map = merged.setdefault(context, {})
        for key, value in messages.items():
            if isinstance(value, str):
                context_map[key] = value
    return merged


def _load_translations() -> Dict[str, Dict[str, Dict[str, str]]]:
    locales_dir = Path(__file__).resolve().parent / "locales"
    translations: Dict[str, Dict[str, Dict[str, str]]] = {}
    shared: Dict[str, Dict[str, str]] = {}

    if not locales_dir.exists():
        return translations

    for locale_file in locales_dir.glob("*.json"):
        try:
            data = json.loads(locale_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            continue
        if not isinstance(data, Mapping):
            continue
        if locale_file.stem.lower() == "international":
            shared = {
                str(context): dict(messages)
                for context, messages in data.items()
                if isinstance(messages, Mapping)
            }
            continue
        translations[locale_file.stem.lower()] = {
            str(context): dict(messages)
            for context, messages in data.items()
            if isinstance(messages, Mapping)
        }

    if shared:
        for language, contexts in list(translations.items()):
            translations[language] = _merge_contexts(shared, contexts)

    return translations


def _collect_editable_keys(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    category: str,
) -> List[str]:
    keys: Dict[str, None] = {}
    base_messages = translations.get(category, {})
    if isinstance(base_messages, Mapping):
        for key, value in base_messages.items():
            if isinstance(value, str):
                keys[str(key)] = None
    override_messages = overrides.get(category, {})
    if isinstance(override_messages, Mapping):
        for key, value in override_messages.items():
            if isinstance(value, str):
                keys[str(key)] = None
    return sorted(keys)


EDIT_TEXTS_CATEGORIES: Dict[str, Dict[str, Any]] = {
    "general": {
        "label": "💬 General",
        "contexts": [
            "welcome",
            "menu",
            "general",
            "guidance",
            "language",
            "registration",
            "errors",
            "validation",
        ],
    },
    "country": {
        "label": "🏰 Country",
        "contexts": [
            "country",
            "country_view",
            "country_purchase",
            "resources",
            "buildings",
            "modifiers",
        ],
    },
    "trade": {
        "label": "🤝 Trade",
        "contexts": [
            "trade",
            "trade_flow",
            "trade_draft",
            "trade_errors",
            "trade_notifications",
            "trade_summary",
            "trade_templates",
        ],
    },
    "wars": {
        "label": "⚔️ Wars",
        "contexts": [
            "wars",
            "control_decisions",
        ],
    },
    "admin": {
        "label": "🛠️ Admin",
        "contexts": [
            "admin",
            "admin_add_admin",
            "admin_assign_player",
            "admin_check_country",
            "campaign_effects",
            "campaign_modifiers",
            "admin_countries_table",
            "admin_country_list",
            "admin_country_description",
            "admin_create_country",
            "admin_disabled_resources",
            "admin_extra_resources",
            "admin_flow",
            "admin_help_topics",
            "admin_validation",
            "admin_globals",
            "admin_i18n",
            "admin_list_navigation",
            "admin_modifiers",
            "admin_panel",
            "admin_password",
            "admin_players",
            "admin_remove_country",
            "admin_remove_player",
            "admin_resource_adjust",
            "admin_resource_caps",
            "admin_tradable_resources",
            "edit_texts",
            "global_variables",
        ],
    },
    "sysadmin": {
        "label": "🖥️ SysAdmin",
        "contexts": [
            "sysadmin_panel",
            "sysadmin_roles",
        ],
    },
}


def edit_texts_category_contexts(category: str) -> List[str]:
    info = EDIT_TEXTS_CATEGORIES.get(category)
    contexts = info.get("contexts") if info else None
    if isinstance(contexts, list) and contexts:
        return list(contexts)
    return [category]


def list_edit_texts_category_ids() -> List[str]:
    return list(EDIT_TEXTS_CATEGORIES.keys())


def edit_texts_category_label(
    category: str,
    translate: Optional[Translator] = None,
) -> str:
    info = EDIT_TEXTS_CATEGORIES.get(category, {})
    fallback = info.get("label") or category
    if translate is None:
        return str(fallback)
    translated = translate("edit_texts.categories", category)
    if not translated or translated == category:
        return str(fallback)
    return translated


def resolve_editable_locale_context(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    category: str,
    key: str,
) -> Optional[str]:
    contexts = edit_texts_category_contexts(category)
    for context in contexts:
        if key in overrides.get(context, {}):
            return context
    for context in contexts:
        if key in translations.get(context, {}):
            return context
    return None


def list_editable_locale_categories(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
) -> List[str]:
    """Return sorted editable locale categories across translations and overrides."""

    categories: List[str] = []
    for category in EDIT_TEXTS_CATEGORIES:
        contexts = edit_texts_category_contexts(category)
        for context in contexts:
            if _collect_editable_keys(translations, overrides, context):
                categories.append(category)
                break
    return categories


def list_editable_locale_keys(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    category: str,
) -> List[str]:
    """Return sorted editable locale keys for *category*."""

    keys: Dict[str, None] = {}
    for context in edit_texts_category_contexts(category):
        for key in _collect_editable_keys(translations, overrides, context):
            keys[key] = None
    return sorted(keys)


class I18nManager:
    """Translation management tied to the bot configuration."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._translations = _load_translations()

    def available_translations(self) -> Mapping[str, Mapping[str, str]]:
        """Return the available translation table."""

        return self._translations

    def resolve_language(self, preferred: Optional[str]) -> str:
        """Resolve the language code to use for a user."""

        default_language = (self.config.default_language or "en").strip().lower() or "en"
        if not self.config.enable_i18n:
            return "en" if "en" in self._translations else default_language

        candidates = []
        if preferred:
            code = preferred.strip().lower()
            if code:
                candidates.append(code)
        if default_language not in candidates:
            candidates.append(default_language)
        if "en" not in candidates:
            candidates.append("en")

        for code in candidates:
            if code in self._translations:
                return code
        return "en"

    def translate(
        self,
        context: str,
        key: str,
        *,
        language: Optional[str] = None,
        overrides: Optional[Mapping[str, Mapping[str, Mapping[str, str]]]] = None,
        default: Optional[str] = None,
        **kwargs: Any,
    ) -> str:
        """Translate *key* within *context* for *language*.

        Fallback order is user language -> config default -> English -> provided default -> key.
        """

        if context == "campaign" and overrides:
            key = campaign_key(key, overrides)
            # Country display is campaign-local; ordinary stored names retain
            # their previous presentation even when global country locales exist.
            if (overrides.get("en", {}).get("campaign")
                    and key in overrides.get("en", {}).get("countries", {})):
                context = "countries"
        candidates = []
        resolved = self.resolve_language(language)
        if resolved:
            candidates.append(resolved)
        default_language = self.resolve_language(self.config.default_language)
        if default_language not in candidates:
            candidates.append(default_language)
        if "en" not in candidates:
            candidates.append("en")

        for code in candidates:
            if overrides:
                language_overrides = overrides.get(code)
                if isinstance(language_overrides, Mapping):
                    context_overrides = language_overrides.get(context)
                    if isinstance(context_overrides, Mapping):
                        override_value = context_overrides.get(key)
                        if isinstance(override_value, str):
                            try:
                                return override_value.format(**kwargs)
                            except (KeyError, IndexError, ValueError, AttributeError, TypeError, OverflowError):  # pragma: no cover - defensive
                                return override_value
            contexts = self._translations.get(code)
            if not contexts:
                continue
            messages = contexts.get(context)
            if not messages:
                continue
            message = messages.get(key)
            if not message:
                continue
            try:
                return message.format(**kwargs)
            except (KeyError, IndexError, ValueError, AttributeError, TypeError, OverflowError):  # pragma: no cover - defensive
                return message

        if default is not None:
            try:
                return default.format(**kwargs)
            except (KeyError, IndexError, ValueError, AttributeError, TypeError, OverflowError):  # pragma: no cover - defensive
                return default
        return key

    def get_translator(self, preferred: Optional[str] = None) -> Translator:
        """Return a callable translating into the resolved language."""

        language = self.resolve_language(preferred)

        def _translator(context: str, key: str, **kwargs: Any) -> str:
            return self.translate(context, key, language=language, **kwargs)

        _translator.language = language
        return _translator


__all__ = [
    "EDIT_TEXTS_CATEGORIES",
    "I18nManager",
    "Translator",
    "edit_texts_category_contexts",
    "edit_texts_category_label",
    "list_editable_locale_categories",
    "list_editable_locale_keys",
    "list_edit_texts_category_ids",
    "resolve_editable_locale_context",
]
