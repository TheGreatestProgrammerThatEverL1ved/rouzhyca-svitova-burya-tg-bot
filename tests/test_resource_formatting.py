import importlib
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

models_module = importlib.import_module("bot.models")
presentation_module = importlib.import_module("bot.presentation")
utils_module = importlib.import_module("bot.utils")
i18n_module = importlib.import_module("bot.i18n")
config_module = importlib.import_module("bot.config")


def _build_i18n_manager(enable_i18n: bool = True, default_language: str = "en"):
    config = config_module.BotConfig(
        bot_token="token",
        admins=[],
        enable_i18n=enable_i18n,
        default_language=default_language,
    )
    return i18n_module.I18nManager(config)


def test_format_resource_label_defaults_and_fallback() -> None:
    assert utils_module.format_resource_label("steel") == "⚙️ Steel"
    assert utils_module.format_resource_label("custom_alloy") == "⚙️ Custom Alloy"


def test_format_resource_label_override() -> None:
    label = utils_module.format_resource_label("oil", {"oil": "💧"})
    assert label == "💧 Oil"


def test_format_resource_label_uses_translator() -> None:
    manager = _build_i18n_manager()
    translator = manager.get_translator("uk")
    label = utils_module.format_resource_label(
        "steel", translator=translator
    )
    assert label == "🔩 Сталь"


def test_format_trade_offer_uses_emojis() -> None:
    text = utils_module.format_trade_offer(
        {"mystery_metal": 3},
        {},
        from_country="A",
        to_country="B",
    )
    assert "⚙️ Mystery Metal: 3" in text


def test_trade_summary_uses_emojis() -> None:
    trade = models_module.Trade(
        trade_id="1",
        from_country="A",
        to_country="B",
        offer_from={"uranium": 2},
        offer_to={"mystery_gas": 4},
        signatures={"A": {1: False}, "B": {2: True}},
        created_at=0.0,
        expires_at=0.0,
    )

    summary = presentation_module.format_trade_summary(
        trade, resource_emojis={"uranium": "☢️"}
    )
    assert "☢️ Uranium: 2" in summary
    assert "⚙️ Mystery Gas: 4" in summary


def test_format_trade_offer_structure_remains_unchanged() -> None:
    text = utils_module.format_trade_offer(
        {"money": 10},
        {"oil": 5},
        from_country="A",
        to_country="B",
        country_flags={"A": "🇦", "B": "🇧"},
        resource_emojis={"money": "💵"},
    )

    expected = (
        "==== 🇦 A ====\n"
        "➡️ Sends:\n"
        "💵 Money: 10\n\n"
        "==== 🇧 B ====\n"
        "➡️ Sends:\n"
        "⚙️ Oil: 5"
    )
    assert text == expected


def test_trade_block_templates_support_localization() -> None:
    helper = getattr(utils_module, "_format_trade_block")
    text = helper(
        "España",
        {"money": 3},
        country_flags={"España": "🇪🇸"},
        resource_emojis={"money": "💶"},
        templates={
            "section_header": "{country} ({flag})",
            "sends_label": "Envía",
            "sends_header": "➡️ {sends_label}",
            "resource_line": "{amount}× {label}",
            "nothing": "Nada",
        },
    )

    assert text == "España (🇪🇸)\n➡️ Envía\n3× 💶 Money"


def test_trade_block_uses_translator() -> None:
    helper = getattr(utils_module, "_format_trade_block")
    manager = _build_i18n_manager()
    translator = manager.get_translator("uk")
    text = helper(
        "Україна",
        {"steel": 5},
        country_flags={"Україна": "🇺🇦"},
        resource_emojis={"steel": "🔧"},
        translator=translator,
    )

    assert "==== 🇺🇦 Україна ====\n➡️ Надсилає:" in text
    assert "🚫" not in text
    assert "🔧 Сталь: 5" in text


def test_country_describe_uses_translator() -> None:
    manager = _build_i18n_manager()
    translator = manager.get_translator("uk")
    country = models_module.Country(
        name="Test",
        flag="🏴",
        resources={"money": 10},
        disabled_resources=[],
        modifiers={},
    )
    description = presentation_module.describe_country(
        country, {}, translator=translator
    )

    assert "<b>Ресурси</b>" in description
    assert "<b>Вимкнені ресурси</b>: Немає" in description


def test_trade_summary_uses_translated_headings() -> None:
    manager = _build_i18n_manager()
    translator = manager.get_translator("uk")
    trade = models_module.Trade(
        trade_id="7",
        from_country="Україна",
        to_country="Польща",
        offer_from={},
        offer_to={},
        signatures={"Україна": {}, "Польща": {}},
        created_at=0.0,
        expires_at=0.0,
    )

    summary = presentation_module.format_trade_summary(
        trade,
        translator=translator,
        country_flags={"Україна": "🇺🇦", "Польща": "🇵🇱"},
    )

    assert "Угода №7" in summary
    assert "Підписи:" in summary
    assert "Немає гравців" in summary
    assert "🚫 Нічого не пропонує" in summary


def test_country_description_preserves_complete_html_output() -> None:
    country = models_module.Country(
        name="A & B",
        flag="🏴",
        resources={"money": 10, "oil": 2},
        national_goal="Win <soon>",
        description="**Bold** and _italic_",
        extra_resources={"rare_metal": 3},
        disabled_resources=["oil"],
        modifiers={"income_multiplier": 1.5, "unknown_legacy_modifier": 7.0},
    )

    description = presentation_module.describe_country(
        country,
        {"world_tension": 7},
        resource_emojis={"money": "💵", "rare_metal": "🔩", "oil": "🛢️"},
    )

    assert description == (
        "🏴 <b>A &amp; B</b>\n\n"
        "<b>National Goal</b>: Win &lt;soon&gt;\n\n"
            "<b>Description</b>:\n<b>Bold</b> and <i>italic</i>\n\n"
            "<b>Trade access</b>: Allowed\n\n"
        "<b>Resources</b>:\n💵 Money: 10\n🔩 Rare Metal: 3\n\n"
        "<b>Disabled Resources</b>: 🛢️ Oil (<code>oil</code>)\n\n"
        "<b>Modifiers</b>:\n<b>Factory production</b>: ×1.5\n\n"
        "<b>Global Variables</b>:\nWorld Tension: 7"
    )


def test_country_description_prefers_canonical_static_modifier_over_alias() -> None:
    country = models_module.Country(
        name="Test",
        flag="🏴",
        resources={},
        modifiers={
            "income_multiplier": 9.0,
            "factory_production": 1.25,
            "unknown_legacy_modifier": 7.0,
        },
    )

    description = presentation_module.describe_country(country, {})

    assert "<b>Factory production</b>: ×1.25" in description
    assert "x9.0" not in description
    assert "Unknown Legacy Modifier" not in description


def test_trade_summary_preserves_complete_text_output() -> None:
    trade = models_module.Trade(
        trade_id="42",
        from_country="A",
        to_country="B",
        offer_from={"money": 10},
        offer_to={},
        signatures={"A": {1: True}, "B": {2: False}},
        created_at=0.0,
        expires_at=0.0,
        trade_type="peace",
    )

    summary = presentation_module.format_trade_summary(
        trade,
        country_flags={"A": "🇦", "B": "🇧"},
        player_names={1: "Alice", 2: "Bob"},
        resource_emojis={"money": "💵"},
    )

    assert summary == (
        "Trade #42\n"
        "🇦 A ⇄ 🇧 B\n"
        "Type: 🕊️ Peace deal\n\n"
        "==== 🇦 A ====\n"
        "➡️ Sends:\n"
        "💵 Money: 10\n\n"
        "==== 🇧 B ====\n"
        "➡️ Sends:\n"
        "🚫 Nothing offered\n\n"
        "Signatures:\n"
        "🇦 A: ✅ Alice\n"
        "🇧 B: ❌ Bob"
    )
