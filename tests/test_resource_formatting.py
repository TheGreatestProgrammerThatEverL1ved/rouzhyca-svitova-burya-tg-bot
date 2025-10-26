import importlib.util
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))
BOT_ROOT = PROJECT_ROOT / "bot"
if str(BOT_ROOT) not in sys.path:
    sys.path.append(str(BOT_ROOT))

MODELS_PATH = BOT_ROOT / "models.py"
UTILS_PATH = BOT_ROOT / "utils.py"

models_spec = importlib.util.spec_from_file_location("models", MODELS_PATH)
assert models_spec and models_spec.loader
models_module = importlib.util.module_from_spec(models_spec)
sys.modules["models"] = models_module
models_spec.loader.exec_module(models_module)

utils_spec = importlib.util.spec_from_file_location("utils", UTILS_PATH)
assert utils_spec and utils_spec.loader
utils_module = importlib.util.module_from_spec(utils_spec)
sys.modules["utils"] = utils_module
utils_spec.loader.exec_module(utils_module)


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
