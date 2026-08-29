import importlib
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")
admin_economy = importlib.import_module("bot.telegram.admin_economy")

BotConfig = config_module.BotConfig
DEFAULT_CONFIG = config_module.DEFAULT_CONFIG
I18nManager = i18n_module.I18nManager


def build_config(**overrides):
    payload = deepcopy(DEFAULT_CONFIG)
    payload.update(overrides)
    payload["bot_token"] = payload.get("bot_token", "token")
    payload["admins"] = payload.get("admins", [])
    return BotConfig(**payload)


@pytest.mark.parametrize("language", ["en", "uk"])
def test_modifier_keyboard_uses_localized_labels(language):
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)
    translator = manager.get_translator(language)
    context = SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data={}),
    )

    keyboard = admin_economy._build_modifier_keyboard(
        context,
        [],
        {},
        prefix="admin:modifiers:modifier",
        back_callback="admin:modifiers:country:back",
        page=0,
        translate=translator,
    )

    rows = keyboard.inline_keyboard
    assert rows[0][0].text == translator(
        "admin_modifiers", "keyboard_empty", default="No modifiers"
    )
    assert rows[1][0].text == translator(
        "admin_modifiers", "keyboard_manual_entry", default="⌨️ Enter modifier key"
    )
    expected_back = translator(
        "admin_modifiers",
        "keyboard_back",
        default=translator("general", "back", default="⬅️ Back"),
    )
    assert rows[2][0].text == expected_back
    assert rows[1][0].callback_data.endswith(":manual")
    assert rows[2][0].callback_data == "admin:modifiers:country:back"
