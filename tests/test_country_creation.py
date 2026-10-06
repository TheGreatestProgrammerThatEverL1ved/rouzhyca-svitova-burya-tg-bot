"""New country paths share explicit defaults; existing state is not migrated."""

from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.config import BotConfig, CountryConfig, CountryModifiers
from bot.database import Database, country_record_from_template, fresh_country_record
from bot.domain.resources import BASE_RESOURCES
from bot.domain.campaign_modifiers import SUPPORTED_MODIFIER_KEYS
from bot.i18n import I18nManager
from bot.telegram.admin_countries import (
    _admin_create_country,
    _handle_custom_country_input,
)


def assert_modern(record):
    assert set(BASE_RESOURCES) <= record["resources"].keys()
    assert record["cap_exempt"] == {"divisions": 0, "ships": 0}
    assert record["can_trade"] is True
    assert record["resource_caps"] == {}
    assert record["extra_resources"] == {}
    assert record["disabled_resources"] == []
    assert record["deals"] == []
    assert record["players"] == []
    assert record["description"] == record["national_goal"] == ""
    assert record["modifiers"] == dict.fromkeys(SUPPORTED_MODIFIER_KEYS, 1.0)


@pytest.mark.anyio
async def test_default_and_custom_admin_creation_share_modern_shape(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    config = BotConfig(bot_token="test", admins=[100], default_country={"money": 40})
    translate = I18nManager(config).get_translator("en")
    context = SimpleNamespace(
        user_data={},
        bot=SimpleNamespace(edit_message_text=AsyncMock()),
        application=SimpleNamespace(
            bot_data={"db": db, "config": config, "i18n": I18nManager(config)}
        ),
    )
    user = SimpleNamespace(id=100, full_name="Admin", username=None)
    query = SimpleNamespace(
        from_user=user,
        message=SimpleNamespace(chat_id=100, message_id=1),
        edit_message_text=AsyncMock(),
        answer=AsyncMock(),
    )
    await _admin_create_country(query, ["blank"], context, config, db)
    default = next(iter(db.snapshot()["countries"].values()))
    state = {
        "flow": "create_country",
        "custom_stage": "flag",
        "custom_data": {"name": "Custom"},
    }
    context.user_data["admin_state"] = state
    message = SimpleNamespace(
        text="🏳️",
        entities=None,
        caption_entities=None,
        from_user=user,
        reply_text=AsyncMock(),
    )
    await _handle_custom_country_input(
        SimpleNamespace(message=message, effective_user=user),
        context,
        state,
        translate,
        config,
        db,
    )
    custom = db.snapshot()["countries"]["Custom"]
    assert_modern(default)
    assert_modern(custom)
    assert {k: v for k, v in default.items() if k != "name"} == {
        k: v for k, v in custom.items() if k != "name"
    }
    before = db.snapshot()
    assert not before["event_facts"] and not before["resolutions"]
    assert (
        not before["trigger_occurrences"]
        and not before["control_decision_history"]["uses"]
    )
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.snapshot() == before
    assert custom["resources"]["money"] == 40
    assert custom["resources"]["steel"] == 0


def test_template_preserves_modern_overrides_and_zero_values(tmp_path):
    template = CountryConfig(
        name="Configured",
        flag="🏳️",
        resources={"money": 0, "steel": 12},
        cap_exempt={"divisions": 0, "ships": 0},
        can_trade=False,
        resource_caps={"steel": {"max": 20}},
        extra_resources={"influence": 0},
        disabled_resources=["happiness"],
        description="Text",
        national_goal="Goal",
        modifiers=CountryModifiers(factory_production=1.25),
        deals=[
            {
                "id": "supply",
                "label": "Supply",
                "inputs": {"money": 5},
                "outputs": {"oil": 1},
                "max_per_move": 0,
            }
        ],
    )
    record = country_record_from_template(
        template, CountryModifiers(factory_production=2)
    )
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country(template.name, record)
    assert db.snapshot()["countries"][template.name] == record
    assert record["resources"] == {**dict.fromkeys(BASE_RESOURCES, 0), "steel": 12}
    assert record["modifiers"]["factory_production"] == 1.25
    assert record["resource_caps"] == {"steel": {"max": 20}}
    assert record["can_trade"] is False
    assert record["extra_resources"] == {"influence": 0}
    assert record["cap_exempt"] == {"divisions": 0, "ships": 0}
    before = db.snapshot()
    assert Database(path=db.path, remote_mirror=None).snapshot() == before


def test_construction_defaults_are_independent_and_do_not_mutate_inputs():
    source = {"resources": {"money": 0}, "modifiers": {"factory_production": 1.2}}
    original = deepcopy(source)
    first = fresh_country_record(source)
    second = fresh_country_record(source)
    first["resource_caps"]["steel"] = {"max": 1}
    first["players"].append(7)
    assert source == original
    assert second["resource_caps"] == {} and second["players"] == []


def test_legacy_modifier_alias_keeps_effective_value_on_new_creation(tmp_path):
    from bot.domain.campaign_modifiers import resolve_effective_modifiers

    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country(
        "Alias", {"name": "Alias", "modifiers": {"income_multiplier": 1.5}}
    )
    assert (
        resolve_effective_modifiers(db.snapshot(), "Alias")["factory_production"] == 1.5
    )
    record = db.snapshot()["countries"]["Alias"]
    assert (
        record["modifiers"]["income_multiplier"]
        == record["modifiers"]["factory_production"]
        == 1.5
    )
    assert (
        Database(path=db.path, remote_mirror=None).snapshot()["countries"]["Alias"]
        == record
    )


@pytest.mark.parametrize(
    "source", ["example_database.json", "tests/data/e2e_game_initial.json"]
)
def test_tracked_modern_samples_load_without_schema_mutation(tmp_path, source):
    path = Path(__file__).resolve().parents[1] / source
    raw = json.loads(path.read_text())
    working = tmp_path / "db.json"
    working.write_bytes(path.read_bytes())
    before_bytes = working.read_bytes()
    db = Database(path=working, remote_mirror=None)
    assert json.loads(json.dumps(db.snapshot())) == raw
    assert working.read_bytes() == before_bytes
    assert (
        json.loads(json.dumps(Database(path=working, remote_mirror=None).snapshot()))
        == raw
    )
    for country in raw["countries"].values():
        assert set(BASE_RESOURCES) <= country["resources"].keys()
        assert set(SUPPORTED_MODIFIER_KEYS) <= country["modifiers"].keys()
        assert set(country["cap_exempt"]) == {"divisions", "ships"}
        assert "resource_caps" in country and type(country["can_trade"]) is bool
