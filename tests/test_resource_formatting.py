import importlib
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

models_module = importlib.import_module("bot.models")
utils_module = importlib.import_module("bot.utils")


def test_format_resource_label_defaults_and_fallback() -> None:
    assert utils_module.format_resource_label("steel") == "🔩 Steel"
    assert utils_module.format_resource_label("custom_alloy") == "⚙️ Custom Alloy"


def test_format_resource_label_override() -> None:
    label = utils_module.format_resource_label("oil", {"oil": "💧"})
    assert label == "💧 Oil"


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

    summary = trade.summary(resource_emojis={"uranium": "☢️"})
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
        "🛢️ Oil: 5"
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
