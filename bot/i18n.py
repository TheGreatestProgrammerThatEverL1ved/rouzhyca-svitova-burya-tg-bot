"""Internationalisation helpers for the Telegram bot."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Protocol

from .config import BotConfig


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


def list_editable_locale_categories(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
) -> List[str]:
    """Return sorted editable locale categories across translations and overrides."""

    categories: Dict[str, None] = {}
    for context, messages in translations.items():
        if not isinstance(messages, Mapping):
            continue
        if _collect_editable_keys(translations, overrides, context):
            categories[str(context)] = None
    for context, messages in overrides.items():
        if not isinstance(messages, Mapping):
            continue
        if _collect_editable_keys(translations, overrides, context):
            categories[str(context)] = None
    return sorted(categories)


def list_editable_locale_keys(
    translations: Mapping[str, Mapping[str, str]],
    overrides: Mapping[str, Mapping[str, str]],
    category: str,
) -> List[str]:
    """Return sorted editable locale keys for *category*."""

    return _collect_editable_keys(translations, overrides, category)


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
                            except (KeyError, IndexError, ValueError):  # pragma: no cover - defensive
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
            except (KeyError, IndexError):  # pragma: no cover - defensive
                return message

        if default is not None:
            try:
                return default.format(**kwargs)
            except (KeyError, IndexError, ValueError):  # pragma: no cover - defensive
                return default
        return key

    def get_translator(self, preferred: Optional[str] = None) -> Translator:
        """Return a callable translating into the resolved language."""

        language = self.resolve_language(preferred)

        def _translator(context: str, key: str, **kwargs: Any) -> str:
            return self.translate(context, key, language=language, **kwargs)

        return _translator


__all__ = [
    "I18nManager",
    "Translator",
    "list_editable_locale_categories",
    "list_editable_locale_keys",
]
