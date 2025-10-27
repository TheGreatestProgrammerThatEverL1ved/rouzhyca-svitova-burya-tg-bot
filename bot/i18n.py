"""Internationalisation helpers for the Telegram bot."""
from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Protocol

from .config import BotConfig


class Translator(Protocol):
    """Callable protocol describing a translator function."""

    def __call__(self, context: str, key: str, **kwargs: Any) -> str:
        ...


_TRANSLATIONS: Dict[str, Dict[str, Dict[str, str]]] = {
    "en": {
        "welcome": {
            "intro": (
                "<b>Welcome to the Strategy Bot!</b>\n"
                "Coordinate with your allies, negotiate trades, and manage your nation."
            ),
            "registration_hint": (
                "To get started, please register using "
                "<code>/password &lt;your_password&gt;</code>."
            ),
        },
        "registration": {
            "closed": "Registration is currently closed. Please contact an administrator for help.",
            "prompt": "Please provide the registration password, e.g. /password <token>.",
            "incorrect_password": (
                "Incorrect registration password. Please double-check or contact an administrator."
            ),
            "already_registered": (
                "You are already registered. We'll keep your details up to date for the admins."
            ),
            "success": "Registration successful! An administrator will assign you a country soon.",
        },
        "menu": {
            "my_country": "🏰 My Country",
            "trades": "🔁 Trades",
            "admin_panel": "🛠️ Admin Panel",
            "language_settings": "🌐 Language",
            "trade_hub_title": "🔁 Trade Hub",
        },
        "general": {
            "back": "⬅️ Back",
            "cancel": "❌ Cancel",
        },
        "language": {
            "feature_disabled": "🌐 Language selection is currently disabled.",
            "prompt": "🌐 Choose your preferred language:",
            "updated": "✅ Language updated to {language_name}.",
            "current_suffix": " (current)",
        },
        "trade": {
            "send_trade": "📨 Send Trade",
            "send_trade_disabled": "📨 Send Trade ✖",
            "current_trades": "📃 Current Trades",
            "no_countries": "📭 No other countries available for trading.",
            "no_trade": "No trade in progress.",
            "cancelled": "❌ Trade creation cancelled.",
            "incomplete": "Incomplete trade information.",
            "not_in_country": "🚫 You are not part of any country.",
            "add_side_one": "➕ Side 1",
            "add_side_two": "➕ Side 2",
            "retract_signature": "↩️ Retract Signature",
            "sign_trade": "✍️ Sign Trade",
            "must_have_country": "You must belong to a country to create trades.",
            "select_country": "🤝 Select a Country to Trade With:",
            "unable_to_start": "Unable to start trade. Try again from the trades menu.",
            "start_from_menu": "Start a trade first from the trades menu.",
            "select_resource_side": "📦 Select Resource for Side {side}:",
            "input_amount": "Input the amount",
            "trade_sent": "📨 Trade #{trade_id} sent to {target}.",
            "no_active_trades": "📭 No active trades for your country.",
        },
        "admin_panel": {
            "create_country": "🆕 Create Country",
            "remove_country": "🗑️ Remove Country",
            "add_player": "👥 Add Player",
            "remove_player": "🚫 Remove Player",
            "give_resources": "🎁 Give Resources",
            "take_resources": "📉 Take Resources",
            "extra_resources": "➕ Extra resources",
            "disable_resources": "🚫 Disable resources",
            "tradable_resources": "💱 Tradable resources",
            "give_all": "🌍 Give to all",
            "take_all": "🧮 Take from all",
            "countries_table": "📊 Countries Table",
            "check_country": "🔍 Check country",
            "country_modifiers": "🛠️ Country modifiers",
            "add_admin": "🛡️ Add admin",
            "global_variables": "🌐 Global variables",
            "next_move": "⏭️ Next move",
            "resource_caps": "📏 Resource caps",
            "global_rules": "⚖️ Global rules",
            "change_password": "🔐 Change password",
        },
        "errors": {
            "not_admin": "You are not an administrator.",
            "no_country_assignment": "You are not assigned to any country yet.",
        },
        "admin": {
            "next_move_executed": "Next move executed for all countries.",
        },
    },
    "uk": {
        "welcome": {
            "intro": (
                "<b>Ласкаво просимо до Бота Стратегії!</b>\n"
                "Координуйтеся з союзниками, домовляйтеся про угоди та керуйте своєю нацією."
            ),
            "registration_hint": (
                "Щоб розпочати, зареєструйтеся за допомогою "
                "<code>/password &lt;your_password&gt;</code>."
            ),
        },
        "registration": {
            "closed": "Реєстрація наразі закрита. Зверніться до адміністратора за допомогою.",
            "prompt": "Будь ласка, вкажіть реєстраційний пароль, наприклад /password <token>.",
            "incorrect_password": (
                "Неправильний реєстраційний пароль. Будь ласка, перевірте або зверніться до адміністратора."
            ),
            "already_registered": "Ви вже зареєстровані. Ми оновлюватимемо ваші дані для адміністраторів.",
            "success": "Реєстрацію завершено! Адміністратор незабаром призначить вам країну.",
        },
        "menu": {
            "my_country": "🏰 Моя країна",
            "trades": "🔁 Угоди",
            "admin_panel": "🛠️ Панель адміністратора",
            "language_settings": "🌐 Мова",
            "trade_hub_title": "🔁 Центр угод",
        },
        "general": {
            "back": "⬅️ Назад",
            "cancel": "❌ Скасувати",
        },
        "language": {
            "feature_disabled": "🌐 Вибір мови наразі вимкнено.",
            "prompt": "🌐 Оберіть бажану мову:",
            "updated": "✅ Мову змінено на {language_name}.",
            "current_suffix": " (поточна)",
        },
        "trade": {
            "send_trade": "📨 Надіслати угоду",
            "send_trade_disabled": "📨 Надіслати угоду ✖",
            "current_trades": "📃 Поточні угоди",
            "no_countries": "📭 Немає інших країн для торгівлі.",
            "no_trade": "Угод немає.",
            "cancelled": "❌ Створення угоди скасовано.",
            "incomplete": "Неповна інформація про угоду.",
            "not_in_country": "🚫 Ви не належите до жодної країни.",
            "add_side_one": "➕ Сторона 1",
            "add_side_two": "➕ Сторона 2",
            "retract_signature": "↩️ Відкликати підпис",
            "sign_trade": "✍️ Підписати угоду",
            "must_have_country": "Ви маєте належати до країни, щоб створювати угоди.",
            "select_country": "🤝 Оберіть країну для торгівлі:",
            "unable_to_start": "Не вдалося розпочати угоду. Спробуйте ще раз із меню угод.",
            "start_from_menu": "Спершу розпочніть угоду з меню угод.",
            "select_resource_side": "📦 Оберіть ресурс для сторони {side}:",
            "input_amount": "Вкажіть кількість",
            "trade_sent": "📨 Угоду №{trade_id} надіслано до {target}.",
            "no_active_trades": "📭 Немає активних угод для вашої країни.",
        },
        "admin_panel": {
            "create_country": "🆕 Створити країну",
            "remove_country": "🗑️ Видалити країну",
            "add_player": "👥 Додати гравця",
            "remove_player": "🚫 Видалити гравця",
            "give_resources": "🎁 Надати ресурси",
            "take_resources": "📉 Забрати ресурси",
            "extra_resources": "➕ Додаткові ресурси",
            "disable_resources": "🚫 Вимкнути ресурси",
            "tradable_resources": "💱 Торгові ресурси",
            "give_all": "🌍 Надати всім",
            "take_all": "🧮 Забрати у всіх",
            "countries_table": "📊 Таблиця країн",
            "check_country": "🔍 Перевірити країну",
            "country_modifiers": "🛠️ Модифікатори країни",
            "add_admin": "🛡️ Додати адміна",
            "global_variables": "🌐 Глобальні змінні",
            "next_move": "⏭️ Наступний хід",
            "resource_caps": "📏 Межі ресурсів",
            "global_rules": "⚖️ Глобальні правила",
            "change_password": "🔐 Змінити пароль",
        },
        "errors": {
            "not_admin": "Ви не є адміністратором.",
            "no_country_assignment": "Вас ще не призначено до жодної країни.",
        },
        "admin": {
            "next_move_executed": "Наступний хід виконано для всіх країн.",
        },
    },
}


class I18nManager:
    """Translation management tied to the bot configuration."""

    def __init__(self, config: BotConfig) -> None:
        self.config = config
        self._translations = {
            code.lower(): contexts for code, contexts in _TRANSLATIONS.items()
        }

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
            return default
        return key

    def get_translator(self, preferred: Optional[str] = None) -> Translator:
        """Return a callable translating into the resolved language."""

        language = self.resolve_language(preferred)

        def _translator(context: str, key: str, **kwargs: Any) -> str:
            return self.translate(context, key, language=language, **kwargs)

        return _translator


__all__ = ["I18nManager", "Translator"]
