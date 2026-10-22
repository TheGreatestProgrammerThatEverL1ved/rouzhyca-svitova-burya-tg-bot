from __future__ import annotations

from copy import deepcopy
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application.countries import CountryService
from bot.application.spirits import SpiritService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.campaign_modifiers import (
    CampaignModifier,
    SUPPORTED_MODIFIER_KEYS,
    normalize_campaign_modifiers,
    resolve_all_effective_modifiers,
    resolve_effective_modifiers,
)
from bot.domain.economy import purchase_cost
from bot.domain.moves import resolve_move
from bot.i18n import I18nManager
from bot.models import Country
from bot.telegram import country as country_workflow
from bot.telegram.admin_economy import _apply_caps_to_all_countries


def _country(
    *, money: int = 100, happiness: int = 100, modifiers=None
) -> dict:
    return {
        "name": "",
        "flag": "🏳️",
        "resources": {
            "money": money,
            "happiness": happiness,
            "factories": 1,
            "military_factories": 1,
            "shipyards": 1,
            "divisions": 0,
            "ships": 0,
            "steel": 10,
            "oil": 10,
        },
        "extra_resources": {"rubber": 3},
        "disabled_resources": [],
        "modifiers": dict(modifiers or {}),
        "players": [],
        "deals": [],
    }


def _state() -> dict:
    countries = {
        "A": _country(modifiers={"factory_production": 1.5}),
        "B": _country(money=50, happiness=90),
        "C": _country(money=20, happiness=100),
    }
    for name, info in countries.items():
        info["name"] = name
    return {
        "countries": countries,
        "global_variables": {"tension": 2, "move_number": 3},
        "wars": {
            "A|B": {
                "countries": ["A", "B"],
                "ended_at": None,
            }
        },
        "campaign_modifiers": [],
    }


def _modifier(**updates) -> dict:
    value = {
        "id": "modifier-1",
        "name": "High happiness",
        "enabled": True,
        "target_mode": "all",
        "target_countries": [],
        "modifier_key": "factory_production",
        "multiplier": 2,
        "conditions": [],
    }
    value.update(updates)
    return value


def test_campaign_modifier_model_is_strict_and_canonical() -> None:
    normalized = CampaignModifier.from_mapping(_modifier()).to_dict()

    assert normalized["multiplier"] == 2.0
    assert normalized["modifier_key"] == "factory_production"
    assert tuple(SUPPORTED_MODIFIER_KEYS) == (
        "factory_production",
        "military_factory_production",
        "shipyard_production",
        "division_cap_multiplier",
        "ship_cap_multiplier",
        "factory_cost_multiplier",
        "military_factory_cost_multiplier",
        "shipyard_cost_multiplier",
    )


@pytest.mark.parametrize(
    "updates",
    [
        {"id": ""},
        {"name": ""},
        {"enabled": 1},
        {"target_mode": "country"},
        {"target_mode": "one", "target_countries": []},
        {"target_mode": "selected", "target_countries": []},
        {"target_mode": "all", "target_countries": ["A"]},
        {"modifier_key": "income_multiplier"},
        {"modifier_key": "unknown"},
        {"multiplier": True},
        {"multiplier": 0},
        {"multiplier": -1},
        {"multiplier": float("nan")},
        {"multiplier": float("inf")},
        {"conditions": ["arbitrary text"]},
    ],
)
def test_campaign_modifier_model_rejects_invalid_definitions(updates) -> None:
    with pytest.raises(ValueError):
        CampaignModifier.from_mapping(_modifier(**updates))


def test_campaign_modifier_normalization_drops_malformed_and_duplicate_ids() -> None:
    first = _modifier(multiplier=2)
    duplicate = _modifier(multiplier=3)

    assert normalize_campaign_modifiers([first, {"bad": True}, duplicate]) == [
        CampaignModifier.from_mapping(first).to_dict()
    ]
    assert normalize_campaign_modifiers("invalid") == []


def test_target_modes_and_stale_targets_are_safe() -> None:
    state = _state()
    state["campaign_modifiers"] = [
        _modifier(id="one", target_mode="one", target_countries=["a"]),
        _modifier(
            id="selected",
            target_mode="selected",
            target_countries=["B", "Missing"],
        ),
        _modifier(id="stale", target_mode="one", target_countries=["Missing"]),
    ]

    assert resolve_effective_modifiers(state, "A")["factory_production"] == 3.0
    assert resolve_effective_modifiers(state, "B")["factory_production"] == 2.0
    assert resolve_effective_modifiers(state, "C")["factory_production"] == 1.0
    assert resolve_effective_modifiers(state, "Missing")["factory_production"] == 1.0


def test_all_country_resolution_prepares_definitions_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = _state()
    state["campaign_modifiers"] = [
        _modifier(id="all", multiplier=1.1),
        _modifier(
            id="selected",
            target_mode="selected",
            target_countries=["a", "Missing"],
            multiplier=1.2,
        ),
        _modifier(
            id="one",
            target_mode="one",
            target_countries=["B"],
            modifier_key="division_cap_multiplier",
            multiplier=1.3,
        ),
        {"broken": True},
        _modifier(id="all", multiplier=99),
    ]
    expected = {
        country: resolve_effective_modifiers(state, country)
        for country in state["countries"]
    }
    original = CampaignModifier.from_mapping.__func__
    calls = 0

    def counted_from_mapping(cls, raw):
        nonlocal calls
        calls += 1
        return original(cls, raw)

    monkeypatch.setattr(
        CampaignModifier,
        "from_mapping",
        classmethod(counted_from_mapping),
    )

    assert resolve_all_effective_modifiers(state) == expected
    assert calls == len(state["campaign_modifiers"])


def test_local_global_foreign_and_war_conditions_pass_and_fail_safely() -> None:
    state = _state()
    conditions = [
        "happiness >= 100",
        "rubber == 3",
        "global.tension == 2",
        "B.money < A.money",
        "at war with B",
    ]
    state["campaign_modifiers"] = [_modifier(conditions=conditions)]
    assert resolve_effective_modifiers(state, "A")["factory_production"] == 3.0
    assert resolve_effective_modifiers(state, "B")["factory_production"] == 1.0

    state["campaign_modifiers"] = [
        _modifier(conditions=["at war with Missing"])
    ]
    assert resolve_effective_modifiers(state, "A")["factory_production"] == 1.5


def test_no_conditions_are_always_active_for_enabled_matching_targets() -> None:
    state = _state()
    state["campaign_modifiers"] = [
        _modifier(enabled=False, multiplier=100),
        _modifier(id="active", multiplier=2),
    ]

    assert resolve_effective_modifiers(state, "A")["factory_production"] == 3.0


def test_static_and_campaign_modifiers_compose_independently_of_definition_order() -> None:
    state = _state()
    modifiers = [
        _modifier(id="z", multiplier=1.25),
        _modifier(id="a", multiplier=2),
        _modifier(
            id="cap",
            modifier_key="division_cap_multiplier",
            multiplier=3,
        ),
    ]
    before = deepcopy(state["countries"]["A"]["modifiers"])
    state["campaign_modifiers"] = modifiers
    forward = resolve_effective_modifiers(state, "A")
    state["campaign_modifiers"] = list(reversed(modifiers))
    reverse = resolve_effective_modifiers(state, "A")

    assert forward == reverse
    assert forward["factory_production"] == 3.75
    assert forward["division_cap_multiplier"] == 3.0
    assert state["countries"]["A"]["modifiers"] == before
    assert set(forward) == set(SUPPORTED_MODIFIER_KEYS)


def test_factory_static_canonical_precedence_and_legacy_alias_fallback() -> None:
    state = _state()
    state["campaign_modifiers"] = [_modifier(multiplier=2)]
    state["countries"]["A"]["modifiers"] = {
        "factory_production": 1.5,
        "income_multiplier": 9,
        "unknown_legacy_modifier": 20,
    }
    assert resolve_effective_modifiers(state, "A")["factory_production"] == 3.0

    state["countries"]["A"]["modifiers"] = {
        "income_multiplier": 1.25,
        "unknown_legacy_modifier": 20,
    }
    effective = resolve_effective_modifiers(state, "A")
    assert effective["factory_production"] == 2.5
    assert "unknown_legacy_modifier" not in effective


def test_campaign_modifier_database_crud_toggle_and_json_reload(tmp_path) -> None:
    path = tmp_path / "database.json"
    db = Database(path=path)
    created = db.create_campaign_modifier(
        {
            key: value
            for key, value in _modifier(name="Persisted").items()
            if key != "id"
        }
    )
    assert db.get_campaign_modifier(created["id"]) == created

    created["name"] = "Edited"
    assert db.upsert_campaign_modifier(created)["name"] == "Edited"
    assert db.set_campaign_modifier_enabled(created["id"], False)["enabled"] is False

    reloaded = Database(path=path)
    assert reloaded.list_campaign_modifiers() == [
        {**created, "name": "Edited", "enabled": False, "revision": 3}
    ]
    assert reloaded.delete_campaign_modifier(created["id"]) is True
    assert reloaded.delete_campaign_modifier(created["id"]) is False
    assert Database(path=path).list_campaign_modifiers() == []


def test_database_reload_drops_malformed_and_duplicate_campaign_modifiers(tmp_path) -> None:
    path = tmp_path / "database.json"
    db = Database(path=path)
    snapshot = db.snapshot()
    snapshot["campaign_modifiers"] = [
        _modifier(multiplier=2),
        _modifier(multiplier=3),
        {"broken": True},
    ]
    path.write_text(json.dumps(snapshot), encoding="utf-8")

    reloaded = Database(path=path)
    assert reloaded.list_campaign_modifiers() == [
        CampaignModifier.from_mapping(_modifier(multiplier=2)).to_dict()
    ]


@pytest.mark.parametrize(
    ("modifier_key", "resource", "building", "expected"),
    [
        # The configured x2 and the core full-happiness x2 are independent.
        ("factory_production", "money", "factories", 200),
        (
            "military_factory_production",
            "divisions",
            "military_factories",
            20,
        ),
        ("shipyard_production", "ships", "shipyards", 20),
    ],
)
def test_all_production_campaign_modifiers_affect_real_move_production(
    modifier_key, resource, building, expected
) -> None:
    state = _state()
    record = state["countries"]["A"]
    record["resources"].update(
        {"money": 0, "divisions": 0, "ships": 0, "factories": 0,
         "military_factories": 0, "shipyards": 0}
    )
    record["resources"][building] = 1
    record["modifiers"] = {}
    state["campaign_modifiers"] = [
        _modifier(modifier_key=modifier_key, multiplier=2)
    ]

    result = resolve_move(state, caps={})

    assert result.state["countries"]["A"]["resources"][resource] == expected
    assert result.state["countries"]["A"]["modifiers"] == {}


def test_production_conditions_use_one_pre_production_snapshot() -> None:
    state = _state()
    state["countries"] = {
        "A": _country(money=0, modifiers={}),
        "B": _country(money=0, modifiers={}),
    }
    state["countries"]["A"]["resources"]["factories"] = 2
    state["countries"]["B"]["resources"]["factories"] = 1
    state["campaign_modifiers"] = [
        _modifier(
            target_mode="one",
            target_countries=["B"],
            conditions=["A.money >= 100"],
        )
    ]

    result = resolve_move(state, caps={})

    # Both have 100 happiness; B still cannot see A's new production income.
    assert result.state["countries"]["A"]["resources"]["money"] == 200
    assert result.state["countries"]["B"]["resources"]["money"] == 100


@pytest.mark.parametrize(
    ("modifier_key", "resource", "base_resource"),
    [
        ("division_cap_multiplier", "divisions", "steel"),
        ("ship_cap_multiplier", "ships", "oil"),
    ],
)
def test_both_cap_campaign_modifiers_affect_real_move_enforcement(
    modifier_key, resource, base_resource
) -> None:
    state = _state()
    state["countries"]["A"]["resources"][resource] = 100
    state["countries"]["A"]["resources"][base_resource] = 10
    state["countries"]["A"]["resources"]["factories"] = 0
    state["countries"]["A"]["resources"]["military_factories"] = 0
    state["countries"]["A"]["resources"]["shipyards"] = 0
    state["campaign_modifiers"] = [
        _modifier(modifier_key=modifier_key, multiplier=2)
    ]

    result = resolve_move(
        state, caps={resource: {"per_resource": {base_resource: 1}}}
    )

    assert result.state["countries"]["A"]["resources"][resource] == 20


def test_cap_conditions_use_one_post_effect_pre_cap_snapshot() -> None:
    state = _state()
    state["countries"] = {
        "A": _country(money=0, modifiers={}),
        "B": _country(money=0, modifiers={}),
    }
    state["countries"]["A"]["resources"].update(
        {"military_factories": 2, "divisions": 0, "steel": 5, "factories": 0}
    )
    state["countries"]["B"]["resources"].update(
        {"military_factories": 0, "divisions": 20, "steel": 10, "factories": 0}
    )
    state["campaign_modifiers"] = [
        _modifier(
            target_mode="one",
            target_countries=["B"],
            modifier_key="division_cap_multiplier",
            multiplier=2,
            conditions=["A.divisions <= 5"],
        )
    ]

    result = resolve_move(
        state, caps={"divisions": {"per_resource": {"steel": 1}}}
    )

    assert result.state["countries"]["A"]["resources"]["divisions"] == 5
    assert result.state["countries"]["B"]["resources"]["divisions"] == 10


def test_cap_eligibility_sees_completed_decisions_and_scheduled_effects() -> None:
    state = _state()
    state["countries"] = {"A": _country(money=0, happiness=0, modifiers={})}
    state["countries"]["A"]["resources"].update(
        {
            "factories": 0,
            "military_factories": 0,
            "shipyards": 0,
            "divisions": 100,
            "steel": 10,
        }
    )
    state["control_decisions"] = {
        "A": [
            {
                "number": 1,
                "name": "Mobilize",
                "conditions": [],
                "resource_changes": {"happiness": 50},
            }
        ]
    }
    state["control_decision_choices"] = {"A": {"number": 1, "move": 3}}
    state["scheduled_campaign_effects"] = [
        {
            "id": "effect",
            "name": "Rally",
            "enabled": True,
            "scope": "country",
            "target_mode": "one",
            "target_countries": ["A"],
            "start_move": 3,
            "end_move": None,
            "every_moves": 1,
            "conditions": [],
            "resource_changes": {"happiness": 50},
            "global_changes": {},
        }
    ]
    state["campaign_modifiers"] = [
        _modifier(
            modifier_key="division_cap_multiplier",
            multiplier=2,
            conditions=["happiness >= 100"],
        )
    ]

    result = resolve_move(
        state, caps={"divisions": {"per_resource": {"steel": 1}}}
    )

    assert "A" in result.applied_decisions
    assert result.applied_scheduled_effects[0]["id"] == "effect"
    assert result.state["countries"]["A"]["resources"]["happiness"] == 100
    assert result.state["countries"]["A"]["resources"]["divisions"] == 20


@pytest.mark.parametrize(
    ("resource", "modifier_key"),
    [
        ("factories", "factory_cost_multiplier"),
        ("military_factories", "military_factory_cost_multiplier"),
        ("shipyards", "shipyard_cost_multiplier"),
    ],
)
def test_all_construction_campaign_modifiers_affect_calculated_and_charged_cost(
    tmp_path, resource, modifier_key
) -> None:
    db = Database(path=tmp_path / "database.json")
    record = _country(money=1000, modifiers={})
    record["name"] = "A"
    db.create_country("A", record)
    db.create_campaign_modifier(
        {
            key: value
            for key, value in _modifier(
                target_mode="one",
                target_countries=["A"],
                modifier_key=modifier_key,
                multiplier=0.5,
                conditions=["happiness >= 100"],
            ).items()
            if key != "id"
        }
    )
    snapshot = db.snapshot()
    effective = resolve_effective_modifiers(snapshot, "A")
    displayed = purchase_cost(
        {resource: 200}, {}, effective, resource, modifier_key
    )

    purchased = CountryService(db).purchase_building(
        country="A",
        resource=resource,
        base_prices={resource: 200},
        global_modifiers={},
        modifier_key=modifier_key,
    )

    assert displayed == 100
    assert purchased.status == "success"
    assert purchased.cost == 100
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 900


def test_building_purchase_recalculates_conditional_cost_from_current_state(tmp_path) -> None:
    db = Database(path=tmp_path / "database.json")
    record = _country(money=1000, modifiers={})
    record["name"] = "A"
    db.create_country("A", record)
    db.create_campaign_modifier(
        {
            key: value
            for key, value in _modifier(
                target_mode="one",
                target_countries=["A"],
                modifier_key="factory_cost_multiplier",
                multiplier=0.5,
                conditions=["happiness >= 100"],
            ).items()
            if key != "id"
        }
    )
    rendered_snapshot = db.snapshot()
    assert purchase_cost(
        {"factories": 200},
        {},
        resolve_effective_modifiers(rendered_snapshot, "A"),
        "factories",
        "factory_cost_multiplier",
    ) == 100
    db.commit(
        lambda state: state["countries"]["A"]["resources"].update(
            {"happiness": 99}
        )
    )

    purchased = CountryService(db).purchase_building(
        country="A",
        resource="factories",
        base_prices={"factories": 200},
        global_modifiers={},
        modifier_key="factory_cost_multiplier",
    )

    assert purchased.cost == 200
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 800


@pytest.mark.core
@pytest.mark.parametrize("resource,modifier_key", [
    ("factories", "factory_cost_multiplier"),
    ("military_factories", "military_factory_cost_multiplier"),
    ("shipyards", "shipyard_cost_multiplier"),
])
def test_global_building_caps_preserve_wt_and_effective_construction_prices(
    tmp_path, resource, modifier_key
):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    record = _country(money=1000, modifiers={modifier_key: 1.5})
    record["name"] = "A"
    db.create_country("A", record)
    db.update_global({"tension": 50})
    db.set_resource_cap(resource, {"max": 3})
    db.create_campaign_modifier({key: value for key, value in _modifier(
        modifier_key=modifier_key, multiplier=.5, conditions=["happiness >= 80"]
    ).items() if key != "id"})
    db.add_admin(10)
    assert SpiritService(db).save(actor_user_id=10, candidate={
        "id": "construction", "country": "A", "name": "Construction",
        "description": "Manual consequences remain manual.", "active": True,
        "modifiers": {modifier_key: .5},
    }).status == "created"
    saved = db.snapshot()
    arguments = dict(country="A", resource=resource, base_prices={resource: 50},
                     global_modifiers={resource: 1.2}, modifier_key=modifier_key)

    purchased = CountryService(db).purchase_building(**arguments, quantity=2)

    # WT's +50 is applied before global, static, conditional and Spirit factors.
    assert (purchased.status, purchased.quantity, purchased.cost) == ("success", 2, 90)
    assert purchased.after == {"money": 810, resource: 3}
    accepted = db.snapshot()
    expected_country = deepcopy(saved["countries"]["A"])
    expected_country["resources"].update({"money": 810, resource: 3})
    assert accepted["countries"]["A"] == expected_country
    assert accepted["wt_threshold_receipts"] == saved["wt_threshold_receipts"]
    assert Database(path=db.path, remote_mirror=None).snapshot() == accepted

    # Live conditional changes still affect the calculated price on a capped retry.
    db.commit(lambda state: state["countries"]["A"]["resources"].update(happiness=79))
    before, disk = db.snapshot(), db.path.read_bytes()
    rejected = CountryService(db).purchase_building(**arguments)
    assert (rejected.status, rejected.cost) == ("capped", 90)
    assert db.snapshot() == before
    assert db.path.read_bytes() == disk


def test_admin_cap_edit_reenforcement_uses_effective_campaign_modifiers(tmp_path) -> None:
    db = Database(path=tmp_path / "database.json")
    record = _country(modifiers={"division_cap_multiplier": 1.5})
    record["name"] = "A"
    record["resources"].update({"divisions": 100, "steel": 10})
    db.create_country("A", record)
    db.create_campaign_modifier(
        {
            key: value
            for key, value in _modifier(
                target_mode="one",
                target_countries=["A"],
                modifier_key="division_cap_multiplier",
                multiplier=2,
                conditions=["happiness >= 100"],
            ).items()
            if key != "id"
        }
    )

    _apply_caps_to_all_countries(
        db, {"divisions": {"per_resource": {"steel": 1}}}
    )

    assert db.snapshot()["countries"]["A"]["resources"]["divisions"] == 30


def test_country_keyboard_displays_all_three_conditionally_modified_costs() -> None:
    config = BotConfig(
        bot_token="token",
        purchase_prices={
            "factories": 200,
            "military_factories": 200,
            "shipyards": 200,
        },
    )
    country = Country(name="A", flag="🏳️", resources={"money": 100}, modifiers={})

    def translate(_context, _key, default=None, **kwargs):
        return default.format(**kwargs) if kwargs else default

    keyboard = country_workflow._build_country_view_keyboard(
        config,
        country,
        translate,
        effective_modifiers={
            "factory_cost_multiplier": 0.5,
            "military_factory_cost_multiplier": 0.5,
            "shipyard_cost_multiplier": 0.5,
        },
    )

    labels = [row[0].text for row in keyboard.inline_keyboard[:3]]
    assert all("-100" in label for label in labels)


@pytest.mark.anyio("asyncio")
async def test_purchase_handler_charges_current_conditional_cost(
    tmp_path, monkeypatch
) -> None:
    config = BotConfig(bot_token="token", enable_i18n=True)
    db = Database(path=tmp_path / "database.json")
    record = _country(money=1000, modifiers={})
    record["name"] = "A"
    record["players"] = []
    db.create_country("A", record)
    db.register_player(1, name="Player")
    db.assign_player(1, "A")
    db.create_campaign_modifier(
        {
            key: value
            for key, value in _modifier(
                target_mode="one",
                target_countries=["A"],
                modifier_key="factory_cost_multiplier",
                multiplier=0.5,
                conditions=["happiness >= 100"],
            ).items()
            if key != "id"
        }
    )
    context = SimpleNamespace(
        application=SimpleNamespace(
            bot_data={
                "config": config,
                "db": db,
                "i18n": I18nManager(config),
                "resource_emojis": {},
            }
        ),
        user_data={},
    )
    query = SimpleNamespace(
        from_user=SimpleNamespace(
            id=1, full_name="Player", username=None
        ),
        answer=AsyncMock(),
        message=SimpleNamespace(reply_text=AsyncMock()),
    )
    monkeypatch.setattr(country_workflow, "show_country_view", AsyncMock())

    await country_workflow._handle_country_purchase(
        query, "factories", context, config, db,
        country_name="A",
    )

    snapshot = db.snapshot()
    assert snapshot["countries"]["A"]["resources"]["money"] == 900
    assert snapshot["countries"]["A"]["resources"]["factories"] == 2
