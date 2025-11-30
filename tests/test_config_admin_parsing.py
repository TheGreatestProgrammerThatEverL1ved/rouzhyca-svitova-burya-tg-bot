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
