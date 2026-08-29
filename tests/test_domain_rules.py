from copy import deepcopy
import ast
from pathlib import Path

from bot.domain.decisions import condition_failures, conditions_pass, country_at_war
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


def test_trade_validation_and_transfer_are_independent_of_storage():
    state = {"countries": {"A": _country("A", money=20), "B": _country("B", oil=5)}}
    trade = Trade("1", "A", "B", {"money": 10}, {"oil": 2}, {}, 1, 2)
    original = deepcopy(state)
    assert validate_trade(state, trade) is None
    assert state == original
    apply_trade(state, trade)
    assert state["countries"]["A"]["resources"]["money"] == 10
    assert state["countries"]["A"]["resources"]["oil"] == 2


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


def test_decisions_cover_local_foreign_global_and_war_conditions():
    state = {"countries": {"A": _country("A", money=10), "B": _country("B", money=20)},
             "global_variables": {"tension": 2},
             "wars": {"A:B": {"countries": ["A", "B"], "ended_at": None}}}
    decision = {"conditions": ["at war with b", "money >= 10", "B.money > A.money", "global.tension == 2"]}
    assert country_at_war(state, "a", "B")
    assert conditions_pass(decision, state, "A")
    assert condition_failures({"conditions": ["B.money < A.money"]}, state, "A") == (False, True)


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
