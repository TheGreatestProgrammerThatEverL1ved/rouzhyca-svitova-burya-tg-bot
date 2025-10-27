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
