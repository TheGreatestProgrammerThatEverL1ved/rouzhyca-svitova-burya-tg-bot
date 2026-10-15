import asyncio
import importlib
import sys
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

config_module = importlib.import_module("bot.config")
i18n_module = importlib.import_module("bot.i18n")
main = importlib.import_module("bot.main")
admin_economy = importlib.import_module("bot.telegram.admin_economy")
country_workflow = importlib.import_module("bot.telegram.country")
models_module = importlib.import_module("bot.models")
presentation_module = importlib.import_module("bot.presentation")

BotConfig = config_module.BotConfig
DEFAULT_CONFIG = config_module.DEFAULT_CONFIG
I18nManager = i18n_module.I18nManager
Country = models_module.Country

EXPECTED_SUPPORTED_MODIFIERS = {
    "factory_production",
    "military_factory_production",
    "shipyard_production",
    "division_cap_multiplier",
    "ship_cap_multiplier",
    "factory_cost_multiplier",
    "military_factory_cost_multiplier",
    "shipyard_cost_multiplier",
}


def build_config(**overrides):
    payload = deepcopy(DEFAULT_CONFIG)
    payload.update(overrides)
    payload["bot_token"] = payload.get("bot_token", "token")
    payload["admins"] = payload.get("admins", [])
    return BotConfig(**payload)


def _context(config, db=None):
    bot_data = {"config": config, "i18n": I18nManager(config)}
    if db is not None:
        bot_data["db"] = db
    return SimpleNamespace(
        user_data={},
        application=SimpleNamespace(bot_data=bot_data),
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
    )


def _query():
    return SimpleNamespace(
        from_user=SimpleNamespace(id=123),
        message=SimpleNamespace(chat_id=456, message_id=789),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )


def _country_record(modifiers):
    return {
        "name": "Testland",
        "flag": "🏳️",
        "resources": {},
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": modifiers,
        "players": [],
    }


def test_supported_modifier_catalog_matches_config_and_presentation_contract():
    assert set(config_module.SUPPORTED_MODIFIER_KEYS) == EXPECTED_SUPPORTED_MODIFIERS
    assert set(config_module.CountryModifiers.__fields__) == EXPECTED_SUPPORTED_MODIFIERS
    assert set(DEFAULT_CONFIG["default_modifiers"]) == EXPECTED_SUPPORTED_MODIFIERS
    assert set(presentation_module.MODIFIER_LABELS) == EXPECTED_SUPPORTED_MODIFIERS
    assert "income_multiplier" not in config_module.SUPPORTED_MODIFIER_KEYS
    assert presentation_module.MODIFIER_ALIASES == {
        "income_multiplier": "factory_production"
    }


@pytest.mark.parametrize("language", ["en", "uk"])
def test_empty_modifier_keyboard_uses_localized_labels_without_manual_entry(language):
    config = build_config(enable_i18n=True, default_language="en")
    manager = I18nManager(config)
    translator = manager.get_translator(language)
    context = _context(config)

    keyboard = admin_economy._build_modifier_keyboard(
        context,
        [],
        {},
        prefix="admin:modifiers:modifier",
        back_callback="admin:modifiers:country:back",
        page=0,
        translate=translator,
    )

    rows = keyboard.inline_keyboard
    assert rows[0][0].text == translator(
        "admin_modifiers", "keyboard_empty", default="No modifiers"
    )
    expected_back = translator(
        "admin_modifiers",
        "keyboard_back",
        default=translator("general", "back", default="⬅️ Back"),
    )
    assert rows[1][0].text == expected_back
    assert rows[1][0].callback_data == "admin:modifiers:country:back"
    assert all(
        not button.callback_data.endswith(":manual")
        for row in rows
        for button in row
    )


def test_country_modifier_chooser_contains_only_all_supported_capabilities(tmp_path):
    config = build_config(enable_i18n=True, default_language="en")
    db = main.Database(path=tmp_path / "db.json")
    db.create_country(
        "Testland",
        _country_record({"income_multiplier": 1.5, "unknown_legacy_modifier": 7.0}),
    )
    context = _context(config, db)

    query = _query()
    asyncio.run(admin_economy._admin_modifiers(query, [], context, config, db))
    country_keyboard = query.edit_message_text.call_args.kwargs["reply_markup"]
    country_token = country_keyboard.inline_keyboard[0][0].callback_data.rsplit(
        ":", 1
    )[-1]

    query = _query()
    asyncio.run(
        admin_economy._admin_modifiers(
            query,
            ["country", "select", country_token],
            context,
            config,
            db,
        )
    )

    state = context.user_data["admin_state"]
    token_values = state["keyboard_tokens"]["admin:modifiers:modifier"]["values"]
    callbacks = [
        button.callback_data
        for row in query.edit_message_text.call_args.kwargs["reply_markup"].inline_keyboard
        for button in row
    ]
    assert set(state["modifiers"]) == EXPECTED_SUPPORTED_MODIFIERS
    assert set(token_values.values()) == EXPECTED_SUPPORTED_MODIFIERS
    assert "income_multiplier" not in token_values.values()
    assert "unknown_legacy_modifier" not in token_values.values()
    assert all(not callback.endswith(":manual") for callback in callbacks)

    stale_query = _query()
    asyncio.run(
        admin_economy._admin_modifiers(
            stale_query,
            ["modifier", "manual"],
            context,
            config,
            db,
        )
    )
    assert "awaiting_input" not in context.user_data
    assert context.user_data["admin_state"]["stage"] == "modifier"


def test_modifier_keyboard_canonicalizes_aliases_and_filters_unknown_names():
    config = build_config()
    context = _context(config)

    admin_economy._build_modifier_keyboard(
        context,
        ["factory_production", "income_multiplier", "unknown_legacy_modifier"],
        {"income_multiplier": 1.5},
        prefix="admin:modifiers:modifier",
        back_callback="admin:modifiers:country:back",
        page=0,
    )

    token_values = context.user_data["admin_state"]["keyboard_tokens"][
        "admin:modifiers:modifier"
    ]["values"]
    assert list(token_values.values()) == ["factory_production"]


def test_unsupported_modifier_update_is_refused_and_clears_stale_workflow(tmp_path):
    config = build_config(enable_i18n=True, default_language="en")
    db = main.Database(path=tmp_path / "db.json")
    db.create_country(
        "Testland",
        _country_record({"unknown_legacy_modifier": 7.0}),
    )
    before_modifiers = db.snapshot()["countries"]["Testland"]["modifiers"]
    context = _context(config, db)
    context.user_data.update(
        {
            "admin_state": {
                "country": "Testland",
                "modifier": "unknown_legacy_modifier",
            },
            "awaiting_input": {"flow": "admin", "handler": "modifier_value"},
        }
    )
    message = SimpleNamespace(reply_text=AsyncMock())

    asyncio.run(
        admin_economy._apply_modifier_update(context, config, db, 9.0, message)
    )

    assert db.snapshot()["countries"]["Testland"]["modifiers"] == before_modifiers
    assert "admin_state" not in context.user_data
    assert "awaiting_input" not in context.user_data
    message.reply_text.assert_awaited_once()


def test_supported_modifier_update_persists_without_removing_legacy_data(tmp_path):
    config = build_config(enable_i18n=True, default_language="en")
    db = main.Database(path=tmp_path / "db.json")
    db.create_country(
        "Testland",
        _country_record({"unknown_legacy_modifier": 7.0}),
    )
    context = _context(config, db)
    context.user_data["admin_state"] = {
        "country": "Testland",
        "modifier": "ship_cap_multiplier",
    }
    message = SimpleNamespace(reply_text=AsyncMock())

    asyncio.run(
        admin_economy._apply_modifier_update(context, config, db, 1.25, message)
    )

    modifiers = db.snapshot()["countries"]["Testland"]["modifiers"]
    assert modifiers["ship_cap_multiplier"] == 1.25
    assert modifiers["unknown_legacy_modifier"] == 7.0
    message.reply_text.assert_awaited_once()


@pytest.mark.parametrize("selected_key", ["factory_production", "income_multiplier"])
def test_factory_production_editing_writes_canonical_key(tmp_path, selected_key):
    config = build_config(enable_i18n=True, default_language="en")
    db = main.Database(path=tmp_path / "db.json")
    db.create_country(
        "Testland",
        _country_record({"income_multiplier": 1.5}),
    )
    before_modifiers = db.snapshot()["countries"]["Testland"]["modifiers"]
    context = _context(config, db)
    context.user_data["admin_state"] = {
        "country": "Testland",
        "modifier": selected_key,
    }
    message = SimpleNamespace(reply_text=AsyncMock())

    asyncio.run(
        admin_economy._apply_modifier_update(context, config, db, 1.75, message)
    )

    modifiers = db.snapshot()["countries"]["Testland"]["modifiers"]
    assert modifiers == {**before_modifiers, "factory_production": 1.75}
    assert modifiers["income_multiplier"] == 1.5


@pytest.mark.parametrize(
    ("resource", "modifier_key", "expected_cost"),
    [
        ("factories", "factory_cost_multiplier", 100),
        ("military_factories", "military_factory_cost_multiplier", 125),
        ("shipyards", "shipyard_cost_multiplier", 125),
    ],
)
def test_construction_cost_modifiers_affect_corresponding_purchase_cost(
    resource, modifier_key, expected_cost
):
    config = build_config()
    country = Country(
        name="Testland",
        flag="🏳️",
        resources={},
        modifiers={modifier_key: 0.5},
    )

    assert (
        country_workflow._calculate_purchase_cost(config, country, resource)
        == expected_cost
    )
