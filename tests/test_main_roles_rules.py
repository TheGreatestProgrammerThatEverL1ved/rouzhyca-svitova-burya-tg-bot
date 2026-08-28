import importlib
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
main = importlib.import_module("bot.main")
admin_decisions = importlib.import_module("bot.telegram.admin_decisions")
admin_rules = importlib.import_module("bot.telegram.admin_rules")
admin_settings = importlib.import_module("bot.telegram.admin_settings")
auth = importlib.import_module("bot.telegram.auth")

BotConfig = config_module.BotConfig
Database = main.Database


def _translate(namespace: str, key: str, default: str = "", **kwargs) -> str:
    return default


def _context():
    return SimpleNamespace(user_data={})


def test_rule_metadata_labels_and_keyboard_tokens():
    assert admin_rules._rule_metadata("double_money_on_full_happiness")["label"] == (
        "Double money on full happiness"
    )
    assert admin_rules._rule_metadata("unknown_rule") == {}
    assert admin_rules._rule_label("double_money_on_full_happiness") == (
        "Double money on full happiness"
    )
    assert admin_rules._rule_label("trade_block") == "Trade Block"
    assert (
        admin_rules._rule_modifier_label("double_money_on_full_happiness", "multiplier")
        == "Money multiplier"
    )
    assert admin_rules._rule_modifier_label("unknown_rule", "min_value") == "Min Value"

    context = _context()
    rules = {
        "double_money_on_full_happiness": {"enabled": True, "modifiers": {}},
        "trade_block": {"enabled": False, "modifiers": {}},
    }
    keyboard = admin_rules._build_rules_keyboard(context, rules, _translate)
    texts = [button.text for row in keyboard.inline_keyboard for button in row]
    assert any("✅ Double money on full happiness" == text for text in texts)
    assert any("❌ Trade Block" == text for text in texts)

    tokens = context.user_data["admin_state"]["keyboard_tokens"]["admin:rules"]["values"]
    assert set(tokens.values()) == {"double_money_on_full_happiness", "trade_block"}


def test_global_value_parsing_and_overview_formatting():
    assert admin_settings._parse_global_value("true") is True
    assert admin_settings._parse_global_value("false") is False
    assert admin_settings._parse_global_value("none") is None
    assert admin_settings._parse_global_value("10") == 10
    assert admin_settings._parse_global_value("4.5") == pytest.approx(4.5)
    assert admin_settings._parse_global_value("4,5") == pytest.approx(4.5)
    assert admin_settings._parse_global_value("note") == "note"

    overview = admin_settings._global_variable_overview(
        {"alert": True, "count": 2},
        _translate,
        highlight=("alert", True),
    )
    assert "<b>Global variables</b>" in overview
    assert "<i>alert</i>" in overview
    assert "<code>true</code>" in overview
    assert "Select a variable to update or add a new entry." in overview


def test_role_helpers_use_config_db_and_env(monkeypatch, tmp_path):
    monkeypatch.setenv("SYSADMIN_IDS", "9")
    monkeypatch.setenv("ADMIN_IDS", "8")

    config = BotConfig(bot_token="token", admins=[1], sysadmins=[2])
    db = Database(path=tmp_path / "db.json")
    db.add_admin(3)
    db.add_sysadmin(4)

    admin_active = auth.active_role_ids("admin", config, db)
    sysadmin_active = auth.active_role_ids("sysadmin", config, db)
    assert admin_active == {1, 2, 3, 4}
    assert sysadmin_active == {2, 4}
    assert 8 not in admin_active
    assert 9 not in admin_active

    admin_locked = auth.locked_role_ids("admin", config, db)
    sysadmin_locked = auth.locked_role_ids("sysadmin", config, db)
    assert admin_locked == {1, 2, 4, 9}
    assert sysadmin_locked == {2, 9}
    assert 3 not in admin_locked
    assert 4 not in sysadmin_locked


def test_war_admin_state_and_label_builder():
    context = _context()
    state = admin_decisions._war_admin_state(context)
    assert state == {}
    state["cursor"] = "active"
    assert admin_decisions._war_admin_state(context)["cursor"] == "active"

    label, key = admin_decisions._war_label_builder(
        {"countries": ["A", "B"], "ended_at": None}
    )
    assert label.startswith("⚔️ A vs B")
    assert key == "A|B"

    ended_label, ended_key = admin_decisions._war_label_builder(
        {"countries": ["A", "B"], "ended_at": "2024-01-01", "key": "custom"}
    )
    assert ended_label.startswith("🕊️ A vs B")
    assert ended_key == "custom"

    unknown_label, unknown_key = admin_decisions._war_label_builder({}, _translate)
    assert unknown_label == "⚔️ Unknown"
    assert unknown_key == ""
