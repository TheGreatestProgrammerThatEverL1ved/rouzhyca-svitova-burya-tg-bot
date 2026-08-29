import json
import logging

from bot.config import DEFAULT_CONFIG, load_config


def test_load_config_ignores_invalid_admin_ids(monkeypatch, tmp_path, caplog):
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(DEFAULT_CONFIG))

    monkeypatch.setenv("BOT_TOKEN", "token")
    monkeypatch.setenv("ADMIN_IDS", "abc,123, ,xyz")
    monkeypatch.delenv("SYSADMIN_IDS", raising=False)

    with caplog.at_level(logging.WARNING):
        config = load_config(config_path)

    assert config.admins == [123]
    assert "invalid admin IDs" in caplog.text


def test_load_config_ignores_removed_legacy_campaign_fields(monkeypatch, tmp_path):
    config_path = tmp_path / "config.json"
    config_path.write_text(
        json.dumps(
            {
                "rules": {
                    "double_money_on_full_happiness": {"enabled": True},
                },
                "passive_effects": [
                    {"id": "legacy", "per_building": {"factories": 2.0}},
                ],
                "resource_caps": {"money": {"max": 100}},
            }
        )
    )
    monkeypatch.setenv("BOT_TOKEN", "token")
    monkeypatch.delenv("ADMIN_IDS", raising=False)
    monkeypatch.delenv("SYSADMIN_IDS", raising=False)

    config = load_config(config_path)

    assert not hasattr(config, "rules")
    assert not hasattr(config, "passive_effects")
    assert config.resource_caps["money"].max == 100
