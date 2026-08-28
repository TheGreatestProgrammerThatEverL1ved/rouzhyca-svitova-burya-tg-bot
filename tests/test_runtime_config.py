from types import SimpleNamespace

from bot.config import BotConfig, PassiveEffectConfig, ResourceCapConfig, RuleConfig
from bot.database import Database
from bot.i18n import I18nManager
from bot.runtime_config import RuntimeConfig
from bot.telegram.common import _runtime_resource_caps, _tradable_resources, resource_emojis


def _config() -> BotConfig:
    return BotConfig(
        bot_token="token",
        admins=[10],
        sysadmins=[20],
        registration_password="bootstrap",
        enable_i18n=True,
        default_language="uk",
        tradable_resources=["money", "oil"],
        rules={"configured": RuleConfig(enabled=True)},
        resource_caps={"money": ResourceCapConfig(max=500)},
        resource_emojis={"custom": "🧪"},
        passive_effects=[PassiveEffectConfig(id="configured", resource_changes={"money": 1})],
    )


def _runtime(tmp_path):
    config = _config()
    db = Database(path=tmp_path / "db.json", default_language=config.default_language)
    manager = I18nManager(config)
    runtime = RuntimeConfig(config, db, manager)
    runtime.initialise()
    return config, db, runtime


def test_persisted_mutable_settings_override_config(tmp_path):
    config, db, runtime = _runtime(tmp_path)
    db.set_registration_password("persisted")
    db.set_tradable_resources(["steel"])
    db.set_resource_cap("money", {"max": 75})
    db.update(
        lambda data: data.update(
            {
                "rules": {"persisted": {"enabled": False, "modifiers": {}}},
                "passive_effects": [{"id": "persisted", "enabled": True}],
            }
        )
    )

    assert runtime.registration_password == "persisted"
    assert runtime.tradable_resources == ["steel"]
    assert runtime.resource_caps == {"money": {"max": 75}}
    assert set(runtime.rules) == {"persisted"}
    assert runtime.passive_effects == [{"id": "persisted", "enabled": True}]
    assert config.registration_password == "bootstrap"


def test_runtime_consumers_ignore_stale_legacy_caches(tmp_path):
    config, db, runtime = _runtime(tmp_path)
    db.set_tradable_resources(["steel"])
    db.set_resource_cap("money", {"max": 75})
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "runtime_config": runtime,
                "tradable_resources": ["stale"],
                "resource_caps": {"stale": {}},
                "resource_emojis": {"stale": "❌"},
            }
        )
    )

    assert _tradable_resources(context) == ["steel"]
    assert _runtime_resource_caps(context, config, db) == {"money": {"max": 75}}
    assert resource_emojis(context).get("custom") == "🧪"
    assert "stale" not in resource_emojis(context)


def test_i18n_persisted_settings_refresh_shared_config(tmp_path):
    config, db, runtime = _runtime(tmp_path)
    db.set_enable_i18n(False)
    db.set_default_language("en")

    runtime.refresh_i18n()

    assert config.enable_i18n is False
    assert config.default_language == "en"
    assert db.default_language == "en"


def test_locale_overrides_are_read_from_database_each_time(tmp_path):
    _, db, runtime = _runtime(tmp_path)
    db.set_locale_override("uk", "menu", "title", "Перший")
    assert runtime.locale_overrides["uk"]["menu"]["title"] == "Перший"

    db.set_locale_override("uk", "menu", "title", "Другий")
    assert runtime.locale_overrides["uk"]["menu"]["title"] == "Другий"
