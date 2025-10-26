import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
BOT_ROOT = PROJECT_ROOT / "bot"
if str(BOT_ROOT) not in sys.path:
    sys.path.append(str(BOT_ROOT))

MODULE_PATH = PROJECT_ROOT / "bot" / "main.py"
CONFIG_PATH = PROJECT_ROOT / "bot" / "config.py"

config_spec = importlib.util.spec_from_file_location("config", CONFIG_PATH)
assert config_spec and config_spec.loader
config_module = importlib.util.module_from_spec(config_spec)
sys.modules["config"] = config_module
config_spec.loader.exec_module(config_module)

spec = importlib.util.spec_from_file_location("bot.main", MODULE_PATH)
assert spec and spec.loader
main = importlib.util.module_from_spec(spec)
sys.modules["bot.main"] = main
spec.loader.exec_module(main)


def _context() -> SimpleNamespace:
    return SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={}))


def test_country_token_lookup_handles_emojis() -> None:
    context = _context()
    countries = [{"name": "🚀 Orbital", "flag": "🚀"}]

    keyboard = main._build_list_keyboard(  # type: ignore[attr-defined]
        context,
        countries,
        page=0,
        prefix="admin:test_country",
        back_callback="admin:panel:back",
        label_builder=main._country_label_builder,
        empty_label="No countries",
        token_prefix="c",
    )

    token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]
    resolved = main._resolve_keyboard_token(
        context, "admin:test_country", token
    )

    assert resolved == "🚀 Orbital"


def test_resource_token_lookup_handles_emojis() -> None:
    context = _context()
    context.application.bot_data["resource_emojis"] = {"uranium": "☢️"}

    main._build_list_keyboard(  # type: ignore[attr-defined]
        context,
        [{"name": "🚀 Orbital", "flag": "🚀"}],
        page=0,
        prefix="admin:resource_adjust:country",
        back_callback="admin:panel:back",
        label_builder=main._country_label_builder,
        empty_label="No countries",
        token_prefix="c",
    )

    resource_keyboard = main._build_resource_keyboard(  # type: ignore[attr-defined]
        context,
        ["uranium", "oil", "mystery_alloy"],
        prefix="admin:resource_adjust:resource",
        back_callback="admin:panel:back",
    )

    resource_rows = resource_keyboard.inline_keyboard[:-1]
    button_texts = [row[0].text for row in resource_rows]
    assert button_texts[0] == "☢️ Uranium"
    assert button_texts[1] == "🛢️ Oil"
    assert button_texts[2] == "⚙️ Mystery Alloy"

    token = resource_rows[0][0].callback_data.split(":")[-1]
    resolved = main._resolve_keyboard_token(
        context, "admin:resource_adjust:resource", token
    )

    assert resolved == "uranium"


def test_tradable_resource_keyboard_uses_custom_emojis() -> None:
    keyboard = main.tradable_resource_keyboard(  # type: ignore[attr-defined]
        "from",
        resource_emojis={"oil": "💧"},
        resources=["oil", "steel"],
    )

    resource_rows = keyboard.inline_keyboard[:-1]
    oil_button = next(button for row in resource_rows for button in row if "Oil" in button.text)
    steel_button = next(
        button for row in resource_rows for button in row if "Steel" in button.text
    )

    assert oil_button.text == "💧 Oil"
    assert steel_button.text == "🔩 Steel"
