from copy import deepcopy

import pytest

from bot.application import DecisionWarService, MoveService
from bot.database import Database
from bot.domain.campaign_effects import ScheduledCampaignEffect, apply_scheduled_effects
from bot.domain.campaign_modifiers import CampaignModifier, resolve_effective_modifiers
from bot.domain.decision_history import count, legacy_definition_id, total_count, used_in_move
from bot.domain.state_changes import condition_failures, conditions_pass
from bot.domain.structured_conditions import (
    ConditionError, EvaluationContext, MAX_DEPTH, MAX_NODES,
    evaluate_tree, normalize_conditions,
)


def state():
    return {
        "countries": {
            "A": {"resources": {"money": 4}, "extra_resources": {"rubber": 2}},
            "B": {"resources": {"money": 9}, "extra_resources": {}},
        },
        "global_variables": {"move_number": 4, "tension": 3},
        "wars": {"A|B": {"countries": ["A", "B"], "ended_at": None}},
        "control_decisions": {"A": [{"number": 1, "id": "decision-1"},
                                    {"number": 2, "id": "decision-2"}]},
        "control_decision_history": {
            "legacy_counts": {"A": {1: 2}},
            "uses": [{"id": "use-1", "country": "A", "number": 1,
                      "definition_id": "decision-1", "revision": 1,
                      "name": "First", "source_move": 3}],
        },
    }


def cmp(left, op, right):
    return {"compare": {"left": left, "op": op, "right": right}}


def number(value):
    return {"number": value}


def resource(country, name="money"):
    return {"resource": {"country": country, "name": name}}


def test_nested_boolean_typed_values_wars_and_selection_unknown():
    data = state()
    context = EvaluationContext("A", 4)
    foreign = cmp(resource({"fixed": "B"}), ">", number(10))
    tree = {"any": [cmp(resource("acting"), "==", number(4)), foreign]}
    original = deepcopy((tree, data))
    assert evaluate_tree(tree, data, context, selection=True) is True
    assert evaluate_tree(tree, data, context) is True
    assert (tree, data) == original

    tree = {"all": [cmp(resource("acting"), "==", number(0)),
                    {"not": {"war": {"country": {"fixed": "B"}, "with": "acting"}}}, foreign]}
    assert evaluate_tree(tree, data, context, selection=True) is False
    assert evaluate_tree({"not": foreign}, data, context, selection=True) is None
    assert evaluate_tree({"war": {"country": {"fixed": "B"}}}, data, context)
    assert evaluate_tree({"war": {"country": "acting", "with": {"fixed": "B"}}},
                         data, context, selection=True) is True
    data["wars"] = {}
    assert evaluate_tree({"war": {"country": "acting", "with": {"fixed": "B"}}},
                         data, context, selection=True) is False
    assert evaluate_tree(cmp({"global": "tension"}, "<", number(4)), data, context)


def test_move_boundaries_and_dated_vs_undated_history():
    data = state()
    context = EvaluationContext("A", 4, source_move=3, source_occurrence_id="use-1")
    assert evaluate_tree(cmp({"move": "current"}, "<=", number(4)), data, context)
    assert not evaluate_tree(cmp({"move": "current"}, "<", number(4)), data, context)
    assert evaluate_tree(cmp({"move": "since_source"}, "==", number(1)), data, context)
    assert evaluate_tree(cmp({"move": "source"}, "==", number(3)), data, context)
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "test": "count", "op": ">=", "value": 3}}, data, context)
    assert evaluate_tree({"decision": {"country": "acting", "test": "total_count",
                                      "op": "==", "value": 3}}, data, context)
    assert not evaluate_tree({"decision": {"country": {"fixed": "B"},
                                          "test": "total_count", "op": ">", "value": 0}}, data, context)
    assert evaluate_tree({"decision": {"country": {"fixed": "B"},
                                      "test": "total_count", "op": ">", "value": 0}},
                         data, context, selection=True) is None
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "test": "used"}}, data, context)
    assert not evaluate_tree({"decision": {"country": "acting", "number": 1,
                                          "test": "not_used"}}, data, context)
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "test": "used_in_move", "move": number(3)}}, data, context)
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "test": "used_in_move", "move": {"move": "source"}}}, data, context)
    assert not evaluate_tree({"decision": {"country": "acting", "number": 1,
                                          "test": "used_in_move", "move": {"move": "current"}}}, data, context)
    assert not evaluate_tree({"decision": {"country": "acting", "number": 2,
                                          "test": "used_in_move", "move": number(4)}}, data, context)
    assert evaluate_tree({"decision": {"country": "acting", "number": 2,
                                      "definition_id": "decision-2", "test": "not_used"}}, data, context)
    assert evaluate_tree(cmp({"move": "current"}, "<", number(5)), data, context)
    assert not evaluate_tree(cmp({"move": "current"}, "<", number(5)), data,
                             EvaluationContext("A", 5))


def test_bindings_are_explicit_and_context_is_immutable():
    data = state()
    targets = {"recipient": "B"}
    resources = {"chosen": "rubber"}
    context = EvaluationContext("A", 4, target_bindings=targets, resource_bindings=resources)
    targets["recipient"] = "A"
    resources["chosen"] = "money"
    assert evaluate_tree(cmp(resource({"binding": "recipient"}), "==", number(9)), data, context)
    assert evaluate_tree(cmp(resource("acting", {"binding": "chosen"}), "==", number(2)), data, context)
    with pytest.raises(ConditionError, match="missing target binding"):
        evaluate_tree(cmp(resource({"binding": "missing"}), ">", number(0)), data, context)
    with pytest.raises(ConditionError, match="missing target binding"):
        evaluate_tree({"any": [cmp(number(1), "==", number(1)),
                               cmp(resource({"binding": "missing"}), ">", number(0))]}, data, context)
    with pytest.raises(ConditionError, match="missing resource binding"):
        evaluate_tree(cmp(resource("acting", {"binding": "missing"}), ">", number(0)), data, context)
    with pytest.raises(ConditionError, match="source move"):
        evaluate_tree(cmp({"move": "since_source"}, ">", number(0)), data, context)
    with pytest.raises(ConditionError, match="unknown country"):
        evaluate_tree({"not": {"war": {"country": {"fixed": "Missing"}}}}, data, context)
    with pytest.raises(ConditionError, match="unknown resource"):
        evaluate_tree({"not": cmp(resource("acting", "missing"), "==", number(0))}, data, context)


@pytest.mark.parametrize("tree", [
    {"all": []}, {"any": []}, {"not": {}}, {"unknown": {}},
    {"compare": {"left": number(float("nan")), "op": "==", "right": number(0)}},
    {"compare": {"left": number(float("inf")), "op": "==", "right": number(0)}},
    {"compare": {"left": number(True), "op": "==", "right": number(0)}},
    {"decision": {"country": "acting", "number": 1, "test": "count", "op": ">", "value": True}},
    {"decision": {"country": "acting", "test": "total_count", "number": 1,
                  "op": ">", "value": 0}},
    {"decision": {"country": "acting", "test": "total_count",
                  "definition_id": "x", "op": ">", "value": 0}},
    {"decision": {"country": "acting", "number": 1, "test": "used",
                  "definition_id": ""}},
    {"decision": {"country": "acting", "number": 1, "test": "used_in_move",
                  "move": {"move": "since_source"}}},
    {"war": {"country": "acting", "extra": 1}},
])
def test_invalid_structures_are_rejected(tree):
    with pytest.raises(ConditionError):
        normalize_conditions([tree])


def test_depth_and_node_limits():
    deep = cmp(number(1), "==", number(1))
    for _ in range(MAX_DEPTH):
        deep = {"not": deep}
    with pytest.raises(ConditionError, match="limit"):
        normalize_conditions(deep)
    with pytest.raises(ConditionError, match="limit"):
        normalize_conditions({"all": [cmp(number(1), "==", number(1)) for _ in range(MAX_NODES)]})


def test_legacy_and_structured_conditions_and_global_restrictions():
    data = state()
    assert conditions_pass({"conditions": ["money == 4", cmp({"global": "tension"}, "==", number(3))]}, data, "A")
    assert condition_failures({"conditions": ["B.money > 10"]}, data, "A") == (False, True)
    assert condition_failures({"conditions": ["not executable"]}, data, "A") == (True, False)
    assert conditions_pass({"conditions": []}, data, "A")
    with pytest.raises(ConditionError):
        normalize_conditions([cmp(resource("acting"), ">", number(0))], global_only=True)
    with pytest.raises(ConditionError):
        normalize_conditions([{"war": {"country": "acting"}}], global_only=True)
    with pytest.raises(ConditionError):
        normalize_conditions(["money > 1"], global_only=True)


@pytest.mark.parametrize("reference", [
    {"number": 99},
    {"number": 1, "definition_id": "missing-id"},
    {"number": 2, "definition_id": "decision-1"},
])
def test_invalid_decision_references_fail_inside_not_and_or(reference):
    data = state()
    context = EvaluationContext("A", 4)
    invalid = {"decision": {"country": "acting", "test": "not_used", **reference}}
    for tree in ({"not": invalid}, {"any": [cmp(number(1), "==", number(1)), invalid]}):
        for selection in (False, True):
            with pytest.raises(ConditionError, match="unknown decision reference"):
                evaluate_tree(tree, data, context, selection=selection)

    foreign = {"decision": {"country": {"fixed": "B"}, "number": 1,
                            "test": "not_used", "definition_id": "decision-1"}}
    with pytest.raises(ConditionError, match="unknown decision reference"):
        evaluate_tree(foreign, data, context, selection=True)


def test_used_in_move_accepts_only_absolute_current_or_source_moves():
    data = state()
    context = EvaluationContext("A", 4, source_move=3)
    for operand in (number(3), {"move": "source"}):
        assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                          "test": "used_in_move", "move": operand}},
                             data, context)
    assert not evaluate_tree({"decision": {"country": "acting", "number": 1,
                                          "test": "used_in_move", "move": {"move": "current"}}},
                             data, context)
    with pytest.raises(ConditionError, match="source move"):
        evaluate_tree({"decision": {"country": "acting", "number": 1,
                                    "test": "used_in_move", "move": {"move": "source"}}},
                      data, EvaluationContext("A", 4))
    with pytest.raises(ConditionError, match="absolute"):
        evaluate_tree({"not": {"decision": {"country": "acting", "number": 1,
                                                 "test": "used_in_move",
                                                 "move": {"move": "since_source"}}}},
                      data, context)
    assert evaluate_tree(cmp({"move": "since_source"}, "==", number(1)), data, context)


def test_decision_selection_and_execution_round_trip(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    for name in ("A", "B"):
        db.create_country(name, {"resources": {"money": 0, "happiness": 0,
                                                 "factories": 0, "military_factories": 0,
                                                 "shipyards": 0, "divisions": 0, "ships": 0},
                                 "extra_resources": {}, "disabled_resources": [],
                                 "modifiers": {}, "players": [], "deals": []})
    tree = {"any": [cmp(resource("acting"), "==", number(1)),
                    cmp(resource({"fixed": "B"}), ">", number(0))]}
    saved = db.upsert_control_decision("A", {"number": 1, "name": "Conditional", "conditions": [tree]})
    db.upsert_control_decision("A", {"number": 2, "name": "Old text", "conditions": ["unsupported words"]})
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.list_control_decisions("A")[0]["conditions"] == [tree]
    assert loaded.list_control_decisions("A")[1]["conditions"] == ["unsupported words"]
    assert loaded.snapshot()["control_decision_history"] == {"legacy_counts": {}, "uses": []}
    assert DecisionWarService(loaded).select_decision(country="A", number=1).status == "saved"
    result = MoveService(loaded).progress(caps={}, expected_move=1)
    assert result.failed_decisions["A"]["number"] == 1
    assert loaded.snapshot()["control_decision_history"]["uses"] == []
    assert loaded.list_control_decisions("A")[0]["id"] == saved["id"]
    loaded.commit(lambda data: data["countries"]["A"]["resources"].update(money=1))
    assert DecisionWarService(loaded).select_decision(country="A", number=1).status == "saved"
    assert "A" in MoveService(loaded).progress(caps={}, expected_move=2).applied_decisions
    assert len(Database(path=db.path, remote_mirror=None).snapshot()["control_decision_history"]["uses"]) == 1


def test_total_count_includes_repeatable_uses_and_legacy_counts_at_selection_and_execution(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", {"resources": {"money": 0, "happiness": 0,
                                            "factories": 0, "military_factories": 0,
                                            "shipyards": 0, "divisions": 0, "ships": 0},
                            "extra_resources": {}, "disabled_resources": [],
                            "modifiers": {}, "players": [], "deals": []})
    db.commit(lambda data: data.update(control_decision_history={"A": [9]}))
    db.upsert_control_decision("A", {"number": 1, "name": "Repeat", "max_uses": 0})
    aggregate = {"decision": {"country": "acting", "test": "total_count",
                              "op": ">=", "value": 3}}
    db.upsert_control_decision("A", {"number": 2, "name": "After three",
                                      "conditions": [aggregate]})
    service = DecisionWarService(db)
    assert service.select_decision(country="A", number=2).status == "conditions_not_met"
    for move in (1, 2):
        assert service.select_decision(country="A", number=1).status == "saved"
        MoveService(db).progress(caps={}, expected_move=move)
    loaded = Database(path=db.path, remote_mirror=None)
    snapshot = loaded.snapshot()
    assert snapshot["control_decision_history"]["legacy_counts"] == {"A": {9: 1}}
    assert len(snapshot["control_decision_history"]["uses"]) == 2
    assert total_count(snapshot, "A") == 3
    assert count(snapshot, "A", 1) == 2
    assert count(snapshot, "A", 9) == 1
    assert not used_in_move(snapshot, "A", 9, 1)
    assert loaded.list_control_decisions("A")[1]["conditions"] == [aggregate]
    assert DecisionWarService(loaded).select_decision(country="A", number=2).status == "saved"
    result = MoveService(loaded).progress(caps={}, expected_move=3)
    assert "A" in result.applied_decisions
    assert total_count(Database(path=db.path, remote_mirror=None).snapshot(), "A") == 4


def test_specific_decision_identity_survives_edit_delete_and_number_reuse(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    db.create_country("A", {"resources": {"money": 0, "happiness": 0,
                                            "factories": 0, "military_factories": 0,
                                            "shipyards": 0, "divisions": 0, "ships": 0},
                            "extra_resources": {}, "disabled_resources": [],
                            "modifiers": {}, "players": [], "deals": []})
    original = db.upsert_control_decision("A", {"number": 1, "name": "Original", "max_uses": 0})
    exact_count = {"decision": {"country": "acting", "number": 1,
                                "definition_id": original["id"], "test": "count",
                                "op": "==", "value": 2}}
    db.upsert_control_decision("A", {"number": 2, "name": "Requires original",
                                      "conditions": [exact_count]})
    service = DecisionWarService(db)
    assert service.select_decision(country="A", number=2).status == "conditions_not_met"
    for move in (1, 2):
        assert service.select_decision(country="A", number=1).status == "saved"
        MoveService(db).progress(caps={}, expected_move=move)
        if move == 1:
            edited = db.upsert_control_decision("A", {"number": 1, "name": "Edited", "max_uses": 0})
            assert edited["id"] == original["id"]
    assert db.delete_control_decision("A", 1)
    replacement = db.upsert_control_decision("A", {"number": 1, "name": "Replacement", "max_uses": 0})
    assert replacement["id"] != original["id"]
    loaded = Database(path=db.path, remote_mirror=None)
    snapshot = loaded.snapshot()
    assert loaded.list_control_decisions("A")[1]["conditions"] == [exact_count]
    assert count(snapshot, "A", 1, definition_id=original["id"]) == 2
    assert count(snapshot, "A", 1, definition_id=replacement["id"]) == 0
    assert evaluate_tree(exact_count, snapshot, EvaluationContext("A", 3)) is True
    assert DecisionWarService(loaded).select_decision(country="A", number=2).status == "saved"
    assert DecisionWarService(loaded).select_decision(country="A", number=1).status == "saved"
    MoveService(loaded).progress(caps={}, expected_move=3)
    snapshot = Database(path=db.path, remote_mirror=None).snapshot()
    assert count(snapshot, "A", 1) == 3
    assert count(snapshot, "A", 1, definition_id=original["id"]) == 2
    assert count(snapshot, "A", 1, definition_id=replacement["id"]) == 1
    assert evaluate_tree(exact_count, snapshot, EvaluationContext("A", 4)) is True
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "definition_id": original["id"], "test": "used"}},
                         snapshot, EvaluationContext("A", 4)) is True
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "definition_id": replacement["id"], "test": "count",
                                      "op": "==", "value": 1}},
                         snapshot, EvaluationContext("A", 4)) is True
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "definition_id": original["id"], "test": "used_in_move",
                                      "move": number(3)}},
                         snapshot, EvaluationContext("A", 4)) is False
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "definition_id": replacement["id"], "test": "used_in_move",
                                      "move": number(3)}},
                         snapshot, EvaluationContext("A", 4)) is True
    reloaded = Database(path=db.path, remote_mirror=None)
    assert DecisionWarService(reloaded).select_decision(country="A", number=2).status == "saved"
    assert "A" in MoveService(reloaded).progress(caps={}, expected_move=4).applied_decisions


def test_legacy_number_identity_does_not_fabricate_dates_or_attach_to_new_definition():
    snapshot = state()
    snapshot["control_decision_history"] = {"A": [1, 1, 2]}
    snapshot["control_decisions"]["A"][0]["id"] = "new-id"
    context = EvaluationContext("A", 4)
    legacy_id = legacy_definition_id("A", 1)
    assert total_count(snapshot, "A") == 3
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "definition_id": legacy_id, "test": "count",
                                      "op": "==", "value": 2}}, snapshot, context)
    assert evaluate_tree({"decision": {"country": "acting", "number": 1,
                                      "definition_id": "new-id", "test": "not_used"}}, snapshot, context)
    assert not evaluate_tree({"decision": {"country": "acting", "number": 1,
                                          "definition_id": legacy_id, "test": "used_in_move",
                                          "move": number(4)}}, snapshot, context)
    snapshot["control_decisions"]["A"] = []
    assert evaluate_tree({"decision": {"country": "acting", "number": 2,
                                      "test": "used"}}, snapshot, context)
    snapshot["control_decision_history"] = {
        "legacy_counts": {"A": {1: 2, 2: 1}},
        "uses": [{"id": "new-use", "country": "A", "number": 1,
                  "definition_id": "new-id", "revision": 1,
                  "name": "Replacement", "source_move": 4}],
    }
    assert total_count(snapshot, "A") == 4
    assert count(snapshot, "A", 1) == 3
    assert count(snapshot, "A", 1, definition_id=legacy_id) == 2
    assert count(snapshot, "A", 1, definition_id="new-id") == 1
    assert not used_in_move(snapshot, "A", 1, 4, definition_id=legacy_id)
    assert used_in_move(snapshot, "A", 1, 4, definition_id="new-id")


def test_campaign_models_preserve_structured_conditions():
    tree = cmp({"move": "current"}, "<", number(5))
    effect = ScheduledCampaignEffect.from_mapping({
        "id": "e", "name": "e", "enabled": True, "scope": "global", "target_mode": None,
        "target_countries": [], "start_move": 1, "end_move": None, "every_moves": 1,
        "conditions": [tree], "resource_changes": {}, "global_changes": {"tension": 1},
    })
    assert effect.to_dict()["conditions"] == [tree]
    modifier = CampaignModifier.from_mapping({
        "id": "m", "name": "m", "enabled": True, "target_mode": "all",
        "target_countries": [], "modifier_key": "factory_production",
        "multiplier": 2, "conditions": [tree],
    })
    assert modifier.to_dict()["conditions"] == [tree]


def test_campaign_persistence_and_runtime_use_the_same_tree(tmp_path):
    db = Database(path=tmp_path / "database.json", remote_mirror=None)
    tree = cmp({"move": "current"}, "<", number(5))
    effect = db.upsert_scheduled_effect({
        "id": "e", "name": "e", "enabled": True, "scope": "global", "target_mode": None,
        "target_countries": [], "start_move": 1, "end_move": None, "every_moves": 1,
        "conditions": [tree], "resource_changes": {}, "global_changes": {"tension": 1},
    })
    modifier = db.upsert_campaign_modifier({
        "id": "m", "name": "m", "enabled": True, "target_mode": "all",
        "target_countries": [], "modifier_key": "factory_production",
        "multiplier": 2, "conditions": [tree],
    })
    db.create_country("A", {"resources": {"money": 0}, "extra_resources": {},
                            "modifiers": {}, "players": []})
    loaded = Database(path=db.path, remote_mirror=None)
    assert loaded.list_scheduled_effects() == [effect]
    assert loaded.list_campaign_modifiers() == [modifier]
    data = loaded.snapshot()
    assert resolve_effective_modifiers(data, "A")["factory_production"] == 2
    result = apply_scheduled_effects(data, 4, data["scheduled_campaign_effects"])
    assert len(result.applied) == 1
    assert data["global_variables"]["tension"] == 1
    assert apply_scheduled_effects(data, 5, data["scheduled_campaign_effects"]).applied == []
