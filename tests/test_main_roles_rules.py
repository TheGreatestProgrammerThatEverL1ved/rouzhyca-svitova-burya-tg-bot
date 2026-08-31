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
admin_settings = importlib.import_module("bot.telegram.admin_settings")
auth = importlib.import_module("bot.telegram.auth")
telegram_common = importlib.import_module("bot.telegram.common")

BotConfig = config_module.BotConfig
Database = main.Database


def _translate(namespace: str, key: str, default: str = "", **kwargs) -> str:
    return default


def _context():
    return SimpleNamespace(user_data={})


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

    uk_translate = main.I18nManager(
        BotConfig(bot_token="token", enable_i18n=True)
    ).get_translator("uk")
    translated_label, _ = admin_decisions._war_label_builder(
        {"countries": ["A", "B"], "ended_at": None},
        uk_translate,
    )
    assert translated_label == "⚔️ A проти B"

    war_lines = telegram_common.format_war_lines(
        [{"countries": ["A", "B"], "ended_at": None}],
        "A",
        uk_translate,
        country_flags={"B": "🏳️"},
    )
    assert war_lines == ["⚔️ проти 🏳️ B (Активна)"]
