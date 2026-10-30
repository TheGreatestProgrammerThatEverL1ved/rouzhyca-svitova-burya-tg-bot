"""Generic military queries see both pools; cap and trade balances remain regular."""
import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.campaign_effects import apply_scheduled_effects
from bot.domain.campaign_modifiers import resolve_effective_modifiers
from bot.domain.resources import regular_balance, resource_value
from bot.domain.state_changes import condition_passes, operand, strict_conditions_pass
from bot.domain.structured_conditions import ConditionError, EvaluationContext, evaluate_tree
from bot.i18n import I18nManager
from bot.telegram.admin_countries import (
    _apply_resource_adjustment, _resource_expression_identifiers,
    _resource_expression_variables,
)


def _country(name, divisions=0, exempt_divisions=0, ships=0, exempt_ships=0):
    return {
        "name": name,
        "resources": {"money": 4, "divisions": divisions, "ships": ships,
                      "steel": 10, "oil": 10},
        "cap_exempt": {"divisions": exempt_divisions, "ships": exempt_ships},
        "extra_resources": {}, "disabled_resources": [], "modifiers": {}, "players": [],
    }


def _state():
    return {"countries": {"A": _country("A", 3, 20, 2, 8),
                          "B": _country("B", 1, 25, 2, 3)},
            "global_variables": {"move_number": 1}}


def _predicate(left_country, left_resource, op, right):
    left = {"resource": {"country": left_country, "name": left_resource}}
    return {"compare": {"left": left, "op": op, "right": right}}


@pytest.mark.parametrize("legacy,tree,expected", [
    ("DIVISIONS >= 20", _predicate("acting", "divisions", ">=", {"number": 20}), True),
    ("ships < 10", _predicate("acting", "ships", "<", {"number": 10}), False),
    ("b.DIVISIONS >= 20", _predicate({"fixed": "B"}, "divisions", ">=", {"number": 20}), True),
    ("A.ships == B.ships", _predicate({"fixed": "A"}, "ships", "==",
                                     {"resource": {"country": {"fixed": "B"}, "name": "ships"}}), False),
    ("A.divisions < B.divisions", _predicate({"fixed": "A"}, "divisions", "<",
                                              {"resource": {"country": {"fixed": "B"}, "name": "divisions"}}), True),
])
def test_legacy_and_structured_military_queries_agree(legacy, tree, expected):
    state = _state()
    assert condition_passes(legacy, state, "A") is expected
    assert evaluate_tree(tree, state, EvaluationContext("A", 1)) is expected
    assert operand("a.DIVISIONS", state, "B") == 23
    assert operand("b.Ships", state, "A") == 5


def test_zero_exempt_nonmilitary_and_missing_legacy_references():
    state = _state()
    state["countries"]["A"]["cap_exempt"] = {"divisions": 0, "ships": 0}
    assert condition_passes("divisions == 3", state, "A")
    assert evaluate_tree(_predicate("acting", "divisions", "==", {"number": 3}),
                         state, EvaluationContext("A", 1))
    assert condition_passes("money == 4", state, "A")
    assert not condition_passes("Missing.divisions >= 0", state, "A")
    with pytest.raises(ConditionError, match="unknown or invalid"):
        strict_conditions_pass({"conditions": ["Missing.divisions >= 0"]},
                               state, EvaluationContext("A", 1))
    assert regular_balance(state["countries"]["A"], "divisions") == 3
    assert resource_value(state["countries"]["A"], "divisions") == 3


def test_legacy_key_normalization_and_malformed_strict_operand():
    state = _state()
    state["countries"]["A"]["resources"]["DIVISIONS"] = state["countries"]["A"]["resources"].pop("divisions")
    assert condition_passes("divisions == 23", state, "A")
    state["countries"]["A"]["resources"]["DIVISIONS"] = float("nan")
    assert not condition_passes("divisions >= 20", state, "A")
    with pytest.raises(ConditionError, match="unknown or invalid"):
        strict_conditions_pass({"conditions": ["divisions >= 20"]},
                               state, EvaluationContext("A", 1))


def test_legacy_military_conditions_in_decision_trigger_and_campaign(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", _country("A", 3, 20))
    db.commit(lambda state: state["admins"].append(99))
    db.upsert_control_decision("A", {
        "number": 1, "name": "Strength decision", "max_uses": 1,
        "conditions": ["divisions >= 20"], "resource_changes": {"money": 1},
    })
    assert DecisionWarService(db).select_decision(country="A", number=1).status == "saved"
    decision_id = db.list_control_decisions("A")[0]["id"]
    created = TriggerService(db).save(actor_user_id=99, candidate={
        "name": "Strength trigger", "enabled": True,
        "source": {"kind": "decision_used", "country": "A", "decision_id": decision_id},
        "delay_moves": 1, "conditions": ["divisions >= 20"],
        "action": {"kind": "effects", "effects": [
            {"type": "add_resource", "target": "acting", "resource": "money", "value": 2},
        ]},
    })
    assert created.status == "created"
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert "A" in result.applied_decisions
    assert len(result.applied_triggers) == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 7

    state = db.snapshot()
    state["campaign_modifiers"] = [{
        "id": "strength", "name": "Strength", "enabled": True,
        "target_mode": "one", "target_countries": ["A"],
        "modifier_key": "division_cap_multiplier", "multiplier": 2,
        "conditions": ["divisions >= 20"],
    }]
    assert resolve_effective_modifiers(state, "A")["division_cap_multiplier"] == 2
    scheduled = [{
        "id": "scheduled-strength", "name": "Strength grant", "enabled": True,
        "scope": "country", "target_mode": "one", "target_countries": ["A"],
        "start_move": 2, "end_move": None, "every_moves": 1,
        "conditions": ["divisions >= 20"],
        "resource_changes": {"money": 1}, "global_changes": {},
    }]
    assert len(apply_scheduled_effects(state, 2, scheduled).applied) == 1
    assert state["countries"]["A"]["resources"]["money"] == 8


def test_admin_expression_variables_are_per_country_totals():
    state = _state()
    allowed, globals_ = _resource_expression_identifiers(state)
    a = _resource_expression_variables(state["countries"]["A"], allowed, globals_)
    b = _resource_expression_variables(state["countries"]["B"], allowed, globals_)
    assert (a["divisions"], a["ships"]) == (23, 10)
    assert (b["divisions"], b["ships"]) == (26, 5)
    assert "cap_exempt" not in allowed
    state["countries"]["A"]["cap_exempt"] = {"divisions": 0, "ships": 0}
    a = _resource_expression_variables(state["countries"]["A"], allowed, globals_)
    assert (a["divisions"], a["ships"]) == (3, 2)


def _admin_adjust(db, resource, mode, amount):
    config = BotConfig(bot_token="token", admins=[99], enable_i18n=True)
    translator = I18nManager(config).get_translator("en")
    context = SimpleNamespace(user_data={"admin_state": {
        "resource": resource, "scope": "global", "mode": mode,
        "skip_disabled": True, "translator": translator,
    }}, application=None, bot=None)
    message = SimpleNamespace(reply_text=AsyncMock(), from_user=SimpleNamespace(id=99))
    asyncio.run(_apply_resource_adjustment(context, config, db, amount, message))
    pending = context.user_data.get("admin_state", {}).get("resource_preview")
    if pending and pending["calculation"].applied:
        from bot.telegram.admin_router import handle_admin_actions
        query = SimpleNamespace(from_user=message.from_user, edit_message_text=AsyncMock(), answer=AsyncMock())
        asyncio.run(handle_admin_actions(query, f"resource_adjust:confirm:{pending['token']}", context, config, db))
    return message


@pytest.mark.parametrize("resource,regular,exempt,expression,remaining", [
    ("divisions", 10, 5, "divisions", (0, 0)),
    ("divisions", 10, 5, "divisions - 11", (6, 5)),
    ("divisions", 10, 5, "divisions - 5", (0, 5)),
    ("ships", 10, 5, "ships", (0, 0)),
    ("ships", 10, 0, "ships", (0, 0)),
])
def test_admin_bulk_take_uses_aggregate_expression(tmp_path, resource, regular,
                                                    exempt, expression, remaining):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", _country("A", **{resource: regular,
                                            "exempt_" + resource: exempt}))
    _admin_adjust(db, resource, "take", expression)
    record = db.snapshot()["countries"]["A"]
    assert (record["resources"][resource], record["cap_exempt"][resource]) == remaining


def test_admin_bulk_conditions_and_each_country_total(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", _country("A", 3, 20))
    db.create_country("B", _country("B", 2, 5))
    _admin_adjust(db, "divisions", "take", "divisions; if divisions >= 20")
    state = db.snapshot()
    assert (state["countries"]["A"]["resources"]["divisions"],
            state["countries"]["A"]["cap_exempt"]["divisions"]) == (0, 0)
    assert (state["countries"]["B"]["resources"]["divisions"],
            state["countries"]["B"]["cap_exempt"]["divisions"]) == (2, 5)
    _admin_adjust(db, "divisions", "give", "1; if divisions >= 16")
    assert db.snapshot() == state
    _admin_adjust(db, "divisions", "give", "1; if divisions >= 7")
    assert db.snapshot()["countries"]["B"]["resources"]["divisions"] == 3


def test_admin_bulk_condition_thresholds_and_independent_expressions(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", _country("A", 10, 5))
    db.create_country("B", _country("B", 2, 5))
    _admin_adjust(db, "divisions", "take", "divisions; if divisions >= 16")
    assert db.snapshot()["countries"]["A"]["resources"]["divisions"] == 10
    _admin_adjust(db, "divisions", "take", "divisions; if divisions >= 15")
    state = db.snapshot()
    assert (state["countries"]["A"]["resources"]["divisions"],
            state["countries"]["A"]["cap_exempt"]["divisions"]) == (0, 0)
    assert (state["countries"]["B"]["resources"]["divisions"],
            state["countries"]["B"]["cap_exempt"]["divisions"]) == (2, 5)
    _admin_adjust(db, "divisions", "take", "divisions")
    state = db.snapshot()
    assert (state["countries"]["B"]["resources"]["divisions"],
            state["countries"]["B"]["cap_exempt"]["divisions"]) == (0, 0)


def test_admin_bulk_insufficient_aggregate_rolls_back(tmp_path):
    db = Database(path=tmp_path / "db.json", remote_mirror=None)
    db.create_country("A", _country("A", 3, 20))
    db.create_country("B", _country("B", 2, 5))
    before = deepcopy(db.snapshot())
    message = _admin_adjust(db, "divisions", "take", "divisions + 1")
    assert db.snapshot() == before
    assert message.reply_text.await_count == 1
