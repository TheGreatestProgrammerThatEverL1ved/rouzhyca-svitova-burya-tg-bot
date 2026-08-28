import importlib
import sys
from pathlib import Path
from types import SimpleNamespace

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

main = importlib.import_module("bot.main")
keyboards = importlib.import_module("bot.keyboards")
admin_common = importlib.import_module("bot.telegram.admin_common")
admin_countries = importlib.import_module("bot.telegram.admin_countries")
admin_entities = importlib.import_module("bot.telegram.admin_entities")
admin_settings = importlib.import_module("bot.telegram.admin_settings")


def _context() -> SimpleNamespace:
    return SimpleNamespace(user_data={}, application=SimpleNamespace(bot_data={}))


def _translate_factory(mapping):
    def _translate(context: str, key: str, **kwargs) -> str:
        default = kwargs.get("default", "")
        value = mapping.get((context, key))
        if value is None:
            return default
        if callable(value):
            return value(**{k: v for k, v in kwargs.items() if k != "default"})
        try:
            return value.format(**{k: v for k, v in kwargs.items() if k != "default"})
        except Exception:
            return value

    return _translate


def test_country_token_lookup_handles_emojis() -> None:
    context = _context()
    countries = [{"name": "🚀 Orbital", "flag": "🚀"}]

    keyboard = admin_common._build_list_keyboard(
        context,
        countries,
        page=0,
        prefix="admin:test_country",
        back_callback="admin:panel:back",
        label_builder=admin_entities._country_label_builder,
        empty_label="No countries",
        token_prefix="c",
    )

    token = keyboard.inline_keyboard[0][0].callback_data.split(":")[-1]
    resolved = admin_common._resolve_keyboard_token(
        context, "admin:test_country", token
    )

    assert resolved == "🚀 Orbital"


def test_resource_token_lookup_handles_emojis() -> None:
    context = _context()
    context.application.bot_data["resource_emojis"] = {"uranium": "☢️"}

    admin_common._build_list_keyboard(
        context,
        [{"name": "🚀 Orbital", "flag": "🚀"}],
        page=0,
        prefix="admin:resource_adjust:country",
        back_callback="admin:panel:back",
        label_builder=admin_entities._country_label_builder,
        empty_label="No countries",
        token_prefix="c",
    )

    translate = _translate_factory(
        {
            ("resources", "uranium"): "Уран",
            ("resources", "oil"): "Нафта",
            ("resources", "mystery_alloy"): "Таємничий сплав",
            ("general", "back"): "⬅️ Назад",
        }
    )

    resource_keyboard = admin_entities._build_resource_keyboard(
        context,
        ["uranium", "oil", "mystery_alloy"],
        prefix="admin:resource_adjust:resource",
        back_callback="admin:panel:back",
        translate=translate,
    )

    resource_rows = resource_keyboard.inline_keyboard[:-1]
    button_texts = [row[0].text for row in resource_rows]
    assert button_texts[0] == "☢️ Уран"
    assert button_texts[1] == "⚙️ Нафта"
    assert button_texts[2] == "⚙️ Таємничий сплав"

    token = resource_rows[0][0].callback_data.split(":")[-1]
    resolved = admin_common._resolve_keyboard_token(
        context, "admin:resource_adjust:resource", token
    )

    assert resolved == "uranium"


def test_resource_keyboard_localizes_empty_state_and_back_button() -> None:
    context = _context()
    translate = _translate_factory({
        ("general", "none"): "Немає",
        ("general", "back"): "⬅️ Назад",
    })

    keyboard = admin_entities._build_resource_keyboard(
        context,
        [],
        prefix="admin:resource_adjust:resource",
        back_callback="admin:panel:back",
        translate=translate,
    )

    assert keyboard.inline_keyboard[0][0].text == "Немає"
    assert keyboard.inline_keyboard[-1][0].text == "⬅️ Назад"


def test_tradable_resource_keyboard_uses_custom_emojis() -> None:
    translate = _translate_factory(
        {
            ("resources", "oil"): "Нафта",
            ("resources", "steel"): "Сталь",
            ("general", "back"): "⬅️ Назад",
        }
    )

    keyboard = keyboards.tradable_resource_keyboard(
        "from",
        resource_emojis={"oil": "💧"},
        resources=["oil", "steel"],
        translate=translate,
    )

    resource_rows = keyboard.inline_keyboard[:-1]
    oil_button = next(button for row in resource_rows for button in row if "Нафта" in button.text)
    steel_button = next(
        button for row in resource_rows for button in row if "Сталь" in button.text
    )

    assert oil_button.text == "💧 Нафта"
    assert steel_button.text == "⚙️ Сталь"


def test_admin_tradable_resource_keyboard_localizes_labels() -> None:
    context = _context()
    translate = _translate_factory(
        {
            ("resources", "oil"): "Нафта",
            ("general", "back"): "⬅️ Назад",
        }
    )

    keyboard = admin_settings._build_tradable_resource_keyboard(
        context,
        ["oil"],
        [],
        resource_emojis={"oil": "💧"},
        translate=translate,
    )

    first_button = keyboard.inline_keyboard[0][0]
    assert first_button.text == "❌ 💧 Нафта"
    back_button = keyboard.inline_keyboard[-1][0]
    assert back_button.text == "⬅️ Назад"


def test_format_helpers_localize_empty_state() -> None:
    translate = _translate_factory({("general", "none"): "Немає"})

    empty_names = admin_countries._format_resource_names(
        [],
        {},
        translate=translate,
    )
    empty_mapping = admin_countries._format_extra_mapping(
        {},
        {},
        translate=translate,
    )

    assert empty_names == "Немає"
    assert empty_mapping == "Немає"
