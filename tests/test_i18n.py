import importlib
import sys
from copy import deepcopy
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
i18n_module = importlib.import_module("bot.i18n")

BotConfig = config_module.BotConfig
DEFAULT_CONFIG = config_module.DEFAULT_CONFIG
I18nManager = i18n_module.I18nManager


def build_config(**overrides):
    payload = deepcopy(DEFAULT_CONFIG)
    payload.update(overrides)
    payload["bot_token"] = payload.get("bot_token", "token")
    payload["admins"] = payload.get("admins", [])
    return BotConfig(**payload)


def test_translate_disabled_uses_english() -> None:
    config = build_config(enable_i18n=False, default_language="uk")
    manager = I18nManager(config)
    translator = manager.get_translator("uk")
    assert translator("trade", "send_trade") == "📨 Send Trade"


def test_translate_unknown_language_falls_back_to_default() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)
    translator = manager.get_translator("fr")
    assert translator("trade", "send_trade") == "📨 Send Trade"


def test_translate_returns_requested_language() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)
    translator = manager.get_translator("uk")
    assert "Надіслати" in translator("trade", "send_trade")


def test_translate_formats_default_when_missing_key() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)

    result = manager.translate(
        "nonexistent_context",
        "missing_key",
        default="Assigned to {name}",
        name="Alice",
    )

    assert result == "Assigned to Alice"


def test_admin_remove_player_translations() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)

    en = manager.get_translator("en")
    assert en("admin_remove_player", "prompt").startswith(
        "Select a player to unassign"
    )
    assert (
        en("admin_remove_player", "errors.invalid_player")
        == "Invalid player"
    )
    assert (
        en(
            "admin_panel",
            "player_unassigned",
            player="Alice",
            country="Testland",
        )
        == "Player <b>Alice</b> unassigned from <b>Testland</b>."
    )

    uk = manager.get_translator("uk")
    assert "Оберіть" in uk("admin_remove_player", "prompt")
    assert (
        uk("admin_remove_player", "errors.invalid_player")
        == "Некоректний гравець"
    )
    assert "відкріплено" in uk("admin_panel", "player_unassigned", player="Боб")


def test_admin_remove_country_translations() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)

    en = manager.get_translator("en")
    assert (
        en("admin_remove_country", "prompt")
        == "Select a country to remove (players and trades linked to it will also be removed):"
    )
    assert (
        en("admin_remove_country", "empty_state")
        == "No countries available"
    )
    assert (
        en("admin_remove_country", "confirmation", country="Test")
        == "🗑️ Country <b>Test</b> removed."
    )

    uk = manager.get_translator("uk")
    assert "Оберіть" in uk("admin_remove_country", "prompt")
    assert (
        uk("admin_remove_country", "empty_state")
        == "Немає доступних країн"
    )
    assert (
        uk("admin_remove_country", "confirmation", country="Тест")
        == "🗑️ Країну <b>Тест</b> видалено."
    )


def test_admin_modifier_navigation_translations() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)

    en = manager.get_translator("en")
    assert en("admin_modifiers", "keyboard_empty") == "No modifiers"
    assert en("admin_modifiers", "keyboard_back") == "⬅️ Back"
    assert en("admin_panel", "country_modifiers") == "🛠️ Base country modifiers"

    uk = manager.get_translator("uk")
    assert uk("admin_modifiers", "keyboard_empty") == "Немає модифікаторів"
    assert uk("admin_modifiers", "keyboard_back") == "⬅️ Назад"
    assert (
        uk("admin_panel", "country_modifiers")
        == "🛠️ Базові модифікатори країни"
    )


def test_admin_i18n_default_messages_use_language_name_placeholder() -> None:
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)

    for contexts in manager.available_translations().values():
        admin_i18n = contexts.get("admin_i18n", {})
        for key in ("default_language", "default_updated"):
            message = admin_i18n.get(key, "")
            assert "{language}" not in message
