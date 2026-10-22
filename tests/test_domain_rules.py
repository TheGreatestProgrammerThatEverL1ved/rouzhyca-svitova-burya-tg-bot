from copy import deepcopy
import ast
from pathlib import Path

import pytest

from bot.domain.state_changes import (
    apply_changes,
    condition_failures,
    condition_key,
    condition_passes,
    conditions,
    conditions_pass,
    country_at_war,
    match_country,
    operand,
    parse_condition_comparison,
    projection_has_negative,
)
from bot.domain.economy import deal_purchase_error, purchase_cost
from bot.domain.expressions import evaluate_numeric, integer_result
from bot.domain.moves import resolve_move
from bot.domain.trades import apply_trade, validate_trade
from bot.models import Trade


def _country(name, **resources):
    base = {"money": 0, "steel": 0, "oil": 0, "factories": 0, "military_factories": 0,
            "shipyards": 0, "divisions": 0, "ships": 0, "happiness": 0}
    base.update(resources)
    return {"name": name, "resources": base, "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": []}


def test_purchase_and_deal_rules_are_pure():
    assert purchase_cost({"factories": 100}, {"factories": 1.5}, {"discount": 0.5}, "factories", "discount") == 75
    assert deal_purchase_error(quantity=2, price_per_unit=10, max_per_move=3, already_purchased=2, money=100) == "move_limit"
    assert deal_purchase_error(quantity=2, price_per_unit=10, max_per_move=0, already_purchased=9, money=19) == "insufficient_money"


@pytest.mark.parametrize("white_peace", [False, True])
def test_trade_validation_and_transfer_are_independent_of_storage(white_peace):
    state = {"countries": {"A": _country("A", money=20), "B": _country("B", oil=5)}}
    trade = Trade("1", "A", "B", {} if white_peace else {"money": 10},
                  {} if white_peace else {"oil": 2}, {}, 1, 2,
                  trade_type="peace" if white_peace else "silent")
    original = deepcopy(state)
    assert validate_trade(state, trade) is None
    assert state == original
    apply_trade(state, trade)
    assert state["countries"]["A"]["resources"]["money"] == (20 if white_peace else 10)
    assert state["countries"]["A"]["resources"]["oil"] == (0 if white_peace else 2)
    if white_peace:
        assert state == original


def test_trade_executes_configured_custom_resources_in_extra_storage():
    state = {"countries": {"A": _country("A"), "B": _country("B")}}
    state["countries"]["A"]["extra_resources"]["uranium"] = 7
    trade = Trade("1", "A", "B", {"uranium": 4}, {}, {}, 1, 2)

    assert validate_trade(state, trade) is None
    apply_trade(state, trade)

    assert state["countries"]["A"]["extra_resources"]["uranium"] == 3
    assert state["countries"]["B"]["extra_resources"]["uranium"] == 4
    assert "uranium" not in state["countries"]["A"]["resources"]
    assert "uranium" not in state["countries"]["B"]["resources"]


def test_condition_primitives_normalize_and_resolve_supported_operands():
    state = {
        "countries": {
            "United Kingdom": _country("United Kingdom"),
            "France": _country("France", money=7),
        },
        "global_variables": {"World Tension": "2.5"},
    }
    state["countries"]["United Kingdom"]["resources"]["Heavy-Industry"] = 12
    state["countries"]["United Kingdom"]["extra_resources"]["Rare Earths"] = 3

    assert condition_key(" Heavy-Industry! ") == "heavy_industry"
    assert conditions(" money >= 1 ") == ["money >= 1"]
    assert conditions([None, "", " oil > 0 ", 3]) == ["oil > 0", "3"]
    assert conditions(("money > 0",)) == []
    assert match_country(state, "united kingdom") == "United Kingdom"
    assert operand("1.25", state, "United Kingdom") == 1.25
    assert operand("heavy industry", state, "United Kingdom") == 12
    assert operand("RARE-EARTHS", state, "United Kingdom") == 3
    assert operand("france.MONEY", state, "United Kingdom") == 7
    assert operand("global.world-tension", state, "United Kingdom") == 2.5
    assert operand("unknown", state, "United Kingdom") is None
    assert parse_condition_comparison(" money >= France.money ") == (
        "money",
        ">=",
        "France.money",
    )
    assert parse_condition_comparison("at war with France") is None


def test_condition_evaluation_preserves_local_foreign_and_war_classification():
    state = {
        "countries": {
            "A": _country("A", money=10),
            "B": _country("B", money=20),
            "C": _country("C"),
        },
        "global_variables": {"tension": 2},
        "wars": {
            "active": {"countries": ["A", "B"], "ended_at": None},
            "ended": {"countries": ["A", "C"], "ended_at": 1},
        },
    }
    state["countries"]["A"]["extra_resources"]["uranium"] = 4

    for condition in (
        "at war",
        "at war with b",
        "money >= 10",
        "uranium != 0",
        "B.money > A.money",
        "global.tension == 2",
    ):
        assert condition_passes(condition, state, "A")

    assert country_at_war(state, "a", "B")
    assert conditions_pass({"conditions": [
        "at war with b", "money >= 10", "B.money > A.money", "global.tension == 2",
    ]}, state, "A")
    assert condition_failures(
        {"conditions": ["B.money < A.money"]}, state, "A"
    ) == (False, True)
    assert not condition_passes("at war with C", state, "A")
    assert not condition_passes("not a supported condition", state, "A")
    assert condition_failures(
        {"conditions": ["money > 10", "B.money < A.money"]}, state, "A"
    ) == (True, True)
    assert condition_failures(
        {"conditions": ["Missing.money > 0"]}, state, "A"
    ) == (True, False)


def test_named_war_conditions_require_a_current_matching_opponent():
    state = {
        "countries": {
            "A": _country("A"),
            "B": _country("B"),
            "C": _country("C"),
            "D": _country("D"),
        },
        "wars": {
            "active": {"countries": ["A", "B"], "ended_at": None},
            "ended": {"countries": ["A", "C"], "ended_at": 1},
        },
    }

    assert country_at_war(state, "A")
    assert country_at_war(state, "A", "B")
    assert country_at_war(state, "a", "b")
    assert not country_at_war(state, "A", "D")
    assert not country_at_war(state, "A", "Typo")
    assert not country_at_war(state, "A", "C")


def test_named_war_condition_rejects_an_opponent_removed_from_country_state():
    state = {
        "countries": {"A": _country("A")},
        "wars": {
            "stale": {"countries": ["A", "Deleted"], "ended_at": None}
        },
    }

    assert country_at_war(state, "A")
    assert not country_at_war(state, "A", "Deleted")
    assert not condition_passes("at war with Deleted", state, "A")


def test_changes_apply_local_extra_cross_country_and_global_deltas():
    state = {
        "countries": {
            "A": _country("A", money=10),
            "B": _country("B", oil=4),
        },
        "global_variables": {"tension": 5},
    }
    state["countries"]["A"]["extra_resources"]["uranium"] = 2
    definition = {
        "resource_changes": {"money": -4, "uranium": 3},
        "country_resource_changes": {
            "A": {"money": -1},
            "B": {"oil": "-3", "uranium": 2},
            "Missing": {"money": 100},
        },
        "global_changes": {"tension": -2, "score": 1},
    }

    assert not projection_has_negative(state, "A", definition)
    apply_changes(state, "A", definition)

    assert state["countries"]["A"]["resources"]["money"] == 5
    assert state["countries"]["A"]["extra_resources"]["uranium"] == 5
    assert state["countries"]["B"]["resources"]["oil"] == 1
    assert state["countries"]["B"]["extra_resources"]["uranium"] == 2
    assert state["global_variables"] == {"tension": 3, "score": 1}
    assert "Missing" not in state["countries"]


def test_negative_projection_combines_local_and_cross_country_changes():
    state = {
        "countries": {
            "A": _country("A", money=5),
            "B": _country("B", oil=4),
        },
        "global_variables": {"tension": 0},
    }

    assert projection_has_negative(
        state,
        "A",
        {
            "resource_changes": {"money": -4},
            "country_resource_changes": {"A": {"money": -2}},
        },
    )
    assert projection_has_negative(
        state,
        "A",
        {"country_resource_changes": {"B": {"oil": -5}}},
    )
    assert not projection_has_negative(
        state,
        "A",
        {"resource_changes": {"money": -5}, "global_changes": {"tension": -10}},
    )


def test_resource_expression_is_safe_and_requires_integer_result():
    assert integer_result(evaluate_numeric("money / 2 + steel", {"money": 10, "steel": 3}, {"money", "steel"})) == 8
    try:
        evaluate_numeric("__import__('os')", {}, set())
    except ValueError:
        pass
    else:
        raise AssertionError("function calls must be rejected")


def test_move_resolver_ignores_legacy_campaign_fields_without_mutating_input():
    state = {
        "countries": {"A": _country("A", factories=1)},
        "global_variables": {"move_number": 1},
        "control_decisions": {"A": [{"number": 1, "name": "Stimulus", "resource_changes": {"money": 10}, "global_changes": {"tension": 2}, "conditions": ["money >= 0"]}]},
        "control_decision_choices": {"A": {"number": 1, "move": 1}},
        "control_decision_history": {},
        "rules": {
            "double_money_on_full_happiness": {"enabled": True},
        },
        "passive_effects": [
            {"id": "grant", "resource_changes": {"money": 5}, "enabled": True}
        ],
    }
    original = deepcopy(state)
    result = resolve_move(state, caps={"money": {"max": 60, "per_resource": {}}})
    assert state == original
    assert result.state["countries"]["A"]["resources"]["money"] == 60
    assert result.state["global_variables"] == {"move_number": 2, "tension": 2}
    assert result.applied_decisions["A"]["number"] == 1
    assert result.state["rules"] == original["rules"]
    assert result.state["passive_effects"] == original["passive_effects"]


def test_move_resolver_caps_custom_resources_in_extra_storage():
    state = {
        "countries": {"A": _country("A")},
        "global_variables": {"move_number": 1},
    }
    state["countries"]["A"]["extra_resources"]["uranium"] = 9

    result = resolve_move(
        state,
        caps={"uranium": {"max": 5, "per_resource": {}}},
    )

    country = result.state["countries"]["A"]
    assert country["extra_resources"]["uranium"] == 5
    assert "uranium" not in country["resources"]


def test_domain_modules_do_not_depend_on_adapters_or_infrastructure():
    forbidden = {"telegram", "bot.main", "bot.database", "bot.i18n", "bot.storage"}
    domain = Path(__file__).parents[1] / "bot" / "domain"
    imported = set()
    for path in domain.glob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                imported.add(node.module)
    assert not {name for name in imported if any(name == item or name.startswith(f"{item}.") for item in forbidden)}


def test_cached_condition_spelling_keeps_live_values_and_alias_order():
    from bot.domain.state_changes import condition_passes
    state = {"countries": {"A": {"resources": {"money": 5},
                                  "extra_resources": {"Heavy Industry": 2}}},
             "global_variables": {"tension": 4}}
    condition = "heavy-industry == 2"
    assert condition_passes(condition, state, "A")
    state["countries"]["A"]["extra_resources"]["Heavy Industry"] = 3
    assert not condition_passes(condition, state, "A")
    state["countries"]["A"]["extra_resources"] = {"heavy_industry": 2, "Heavy Industry": 3}
    assert condition_passes(condition, state, "A")
    assert condition_passes("global.tension == 4", state, "A")
    state["global_variables"]["tension"] = 5
    assert not condition_passes("global.tension == 4", state, "A")
