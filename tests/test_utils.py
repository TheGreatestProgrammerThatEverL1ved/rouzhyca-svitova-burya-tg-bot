import importlib
import sys
import time
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.append(str(PROJECT_ROOT))

models_module = importlib.import_module("bot.models")
utils_module = importlib.import_module("bot.utils")


def test_resolved_resource_emojis_defaults_and_overrides() -> None:
    resolver = getattr(utils_module, "_resolved_resource_emojis")

    assert resolver() == {}
    assert resolver({}) == {}
    assert resolver({"money": "💵"}) == {"money": "💵"}


def test_humanize_resource_name_snake_case_and_custom() -> None:
    humanize = getattr(utils_module, "_humanize_resource_name")

    assert humanize("military_factories") == "Military Factories"
    assert humanize("  custom_name  ") == "Custom Name"
    assert humanize("Mega Alloy") == "Mega Alloy"


def test_build_country_and_calculate_production() -> None:
    data = {
        "name": "Utopia",
        "flag": "🏝️",
        "resources": {
            "money": 20,
            "factories": 2,
            "military_factories": 2,
            "shipyards": 1,
            "happiness": 100,
        },
        "national_goal": "Prosperity",
        "extra_resources": {"uranium": 3},
        "disabled_resources": ["oil"],
        "modifiers": {
            "factory_production": 1.2,
            "military_factory_production": 1.5,
            "shipyard_production": 0.8,
            "unknown_legacy_modifier": 999.0,
        },
        "players": [101, 202],
    }

    country = utils_module.build_country(data)

    for resource in models_module.BASE_RESOURCES:
        assert resource in country.resources
    assert country.resources["money"] == 20
    assert country.resources["steel"] == 0
    assert country.extra_resources == {"uranium": 3}
    assert country.disabled_resources == ["oil"]

    # Full happiness doubles only factory money, including its x1.2 modifier.
    assert utils_module.calculate_production(country) == (240, 30, 8)


def test_legacy_income_multiplier_still_affects_factory_production() -> None:
    country = models_module.Country(
        name="Legacy",
        flag="🏳️",
        resources={"factories": 2},
        modifiers={"income_multiplier": 1.5},
    )

    assert utils_module.calculate_production(country) == (150, 0, 0)


def test_coerce_int_and_float_valid_invalid() -> None:
    coerce_int = getattr(utils_module, "_coerce_int")
    coerce_float = getattr(utils_module, "_coerce_float")

    assert coerce_int("3.7") == 3
    assert coerce_int(5) == 5
    assert coerce_int("") is None
    assert coerce_int("nope") is None
    assert coerce_int(None) is None

    assert coerce_float("4.2") == 4.2
    assert coerce_float(7) == 7.0
    assert coerce_float("") is None
    assert coerce_float("bad") is None
    assert coerce_float(None) is None


def test_trade_from_record_full_and_partial() -> None:
    full_record = {
        "trade_id": "t-1",
        "from_country": "A",
        "to_country": "B",
        "offer_from": {"money": 5},
        "offer_to": {"oil": 2},
        "signatures": {"A": {"1": True}, "B": {"2": False}},
        "created_at": 100.0,
        "expires_at": 200.0,
        "trade_type": "lend",
        "notifications": [{"user_id": 1, "type": 0}],
    }

    trade = utils_module.trade_from_record(full_record)
    assert trade.trade_id == "t-1"
    assert trade.offer_from == {"money": 5}
    assert trade.offer_to == {"oil": 2}
    assert trade.signatures == {"A": {1: True}, "B": {2: False}}
    assert trade.created_at == 100.0
    assert trade.expires_at == 200.0
    assert trade.trade_type == "lend"
    assert trade.notifications == [{"user_id": 1, "type": 0}]

    before = time.time()
    trade_partial = utils_module.trade_from_record(
        {"trade_id": "t-2", "from_country": "C", "to_country": "D"}
    )
    after = time.time()

    assert trade_partial.offer_from == {}
    assert trade_partial.offer_to == {}
    assert trade_partial.signatures == {}
    assert trade_partial.trade_type == "silent"
    assert trade_partial.notifications == []
    assert before <= trade_partial.created_at <= after
    assert before <= trade_partial.expires_at <= after


def test_player_countries_found_and_not_found() -> None:
    helper = getattr(utils_module, "player_countries")

    snapshot = {
        "players": {
            "1": {"countries": ["Arcadia"], "registered": True}
        }
    }
    assert helper(snapshot, 1) == ("Arcadia",)
    snapshot["players"]["1"]["countries"] = ["Arcadia", "Borealis"]
    assert helper(snapshot, 1) == ("Arcadia", "Borealis")
    assert helper(snapshot, 2) == ()
    assert helper({}, 1) == ()
