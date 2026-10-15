from copy import deepcopy
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from bot.database import Database
from bot.application.moves import MoveService
from bot.domain.effects import EffectError, apply_effects, normalize_effects
from bot.domain.campaign_effects import apply_scheduled_effects, normalize_scheduled_effect
from bot.domain.moves import resolve_move
from bot.domain.structured_conditions import EvaluationContext


def _state():
    def country(money):
        return {"resources": {"money": money}, "extra_resources": {"ore": 3},
                "disabled_resources": []}
    return {"countries": {"A": country(10), "B": country(5)},
            "global_variables": {"move_number": 1, "tension": 2}}


def _op(kind, target="acting", resource="money", value=0):
    return {"type": kind, "target": target, "resource": resource, "value": value}


def test_exact_zero_order_targets_and_outcomes():
    state = _state()
    definition = {"effects": [
        _op("set_resource", value=0), _op("add_resource", value=4),
        _op("add_resource", {"fixed": "b"}, "money", 2),
        _op("set_resource", {"binding": "recipient"}, {"binding": "pool"}, 0),
        {"type": "add_global", "name": "tension", "value": -1},
    ]}
    context = EvaluationContext("A", 1, target_bindings={"recipient": "B"},
                                resource_bindings={"pool": "ore"})
    outcomes = apply_effects(state, definition, context)
    assert state["countries"]["A"]["resources"]["money"] == 4
    assert state["countries"]["B"]["resources"]["money"] == 7
    assert state["countries"]["B"]["extra_resources"]["ore"] == 0
    assert state["global_variables"]["tension"] == 1
    assert outcomes[0]["before"] == 10 and outcomes[0]["after"] == 0
    assert outcomes[1]["before"] == 0 and outcomes[1]["after"] == 4


def test_later_assignment_replaces_earlier_add_and_legacy_delta():
    state = _state()
    apply_effects(state, {"resource_changes": {"money": -3}, "effects": [
        _op("add_resource", value=5), _op("set_resource", value=0)]},
        EvaluationContext("A", 1))
    assert state["countries"]["A"]["resources"]["money"] == 0


@pytest.mark.parametrize("bad", [
    _op("set_resource", {"fixed": "missing"}),
    _op("add_resource", {"binding": "missing"}),
    _op("set_resource", resource={"binding": "missing"}),
    _op("add_resource", resource="unconfigured"),
    _op("set_resource", value=-1),
    _op("add_resource", value=-14),
    {"type": "add_global", "name": "absent", "value": 1},
    {"type": "add_global", "name": "tension", "value": 1.5},
])
def test_invalid_typed_sibling_rolls_back(bad):
    state = _state()
    before = deepcopy(state)
    with pytest.raises(EffectError):
        apply_effects(state, {"effects": [_op("add_resource", value=3), bad]},
                      EvaluationContext("A", 1))
    assert state == before


def test_duplicate_assignments_rejected_at_authoring_and_resolution():
    first = _op("set_resource", value=0)
    with pytest.raises(EffectError, match="duplicate"):
        normalize_effects([first, first])
    state = _state()
    before = deepcopy(state)
    with pytest.raises(EffectError, match="duplicate"):
        apply_effects(state, {"effects": [first, _op("set_resource", {"fixed": "a"})]},
                      EvaluationContext("A", 1))
    assert state == before


def test_legacy_deltas_and_missing_foreign_target_remain_compatible():
    state = _state()
    apply_effects(state, {"resource_changes": {"money": -2},
                          "country_resource_changes": {"Gone": {"money": 3}, "B": {"ore": 2}},
                          "global_changes": {"new_variable": 4}}, EvaluationContext("A", 1))
    assert state["countries"]["A"]["resources"]["money"] == 8
    assert state["countries"]["B"]["extra_resources"]["ore"] == 5
    assert state["global_variables"]["new_variable"] == 4


@pytest.mark.parametrize("existing", ["2", 2.5, True, False, None])
def test_typed_global_requires_existing_integer_and_rolls_back_siblings(existing):
    state = _state()
    state["global_variables"]["tension"] = existing
    original = deepcopy(state)
    with pytest.raises(EffectError, match="invalid global value: tension"):
        apply_effects(state, {"effects": [
            _op("add_resource", value=3),
            {"type": "add_global", "name": "tension", "value": 1},
        ]}, EvaluationContext("A", 1))
    assert state == original


@pytest.mark.parametrize(("existing", "expected"), [("2", 3), (2.5, 3), (True, 2)])
def test_legacy_global_delta_keeps_historical_coercion(existing, expected):
    state = _state()
    state["global_variables"]["tension"] = existing
    apply_effects(state, {"global_changes": {"tension": 1}}, EvaluationContext("A", 1))
    assert state["global_variables"]["tension"] == expected


def test_typed_global_cannot_use_a_legacy_delta_to_coerce_current_state():
    state = _state()
    state["global_variables"]["tension"] = "2"
    original = deepcopy(state)
    with pytest.raises(EffectError, match="invalid global value: tension"):
        apply_effects(state, {"global_changes": {"tension": 1}, "effects": [
            {"type": "add_global", "name": "tension", "value": 1},
        ]}, EvaluationContext("A", 1))
    assert state == original


def test_commit_uses_current_state_and_save_failure_is_retryable(tmp_path):
    db = Database(path=tmp_path / "game.json")
    db.commit(lambda state: state.update(_state()))
    definition = {"effects": [_op("add_resource", value=-8),
                              _op("set_resource", {"fixed": "B"}, "money", 0)]}
    original_save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError):
        db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1)))
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10
    db._store.save = original_save
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=7))
    with pytest.raises(EffectError, match="negative"):
        db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1)))
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 5
    db.commit(lambda state: state["countries"]["A"]["resources"].update(money=10))
    db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1)))
    assert Database(path=tmp_path / "game.json").snapshot()["countries"]["B"]["resources"]["money"] == 0


def test_decision_bundle_applies_through_move_after_production():
    state = _state()
    state.update(control_decisions={"A": [{"number": 1, "name": "reset", "max_uses": 1,
                                            "effects": [_op("set_resource", value=0)]}]},
                 control_decision_choices={"A": {"number": 1, "move": 1}},
                 control_decision_history={})
    result = resolve_move(state, caps={})
    assert result.state["countries"]["A"]["resources"]["money"] == 0
    assert result.state["global_variables"]["move_number"] == 2


def test_scheduled_typed_effect_round_trip_and_failure():
    raw = {"id": "zero", "name": "Zero", "enabled": True, "scope": "country",
           "target_mode": "one", "target_countries": ["A"], "start_move": 1,
           "end_move": None, "every_moves": 1, "conditions": [],
           "resource_changes": {}, "global_changes": {},
           "effects": [_op("set_resource", value=0)]}
    normalized = normalize_scheduled_effect(raw)
    assert normalize_scheduled_effect(normalized) == normalized
    state = _state()
    result = apply_scheduled_effects(state, 1, [normalized])
    assert len(result.applied) == 1
    assert state["countries"]["A"]["resources"]["money"] == 0
    invalid = dict(normalized, effects=[_op("set_resource", {"fixed": "missing"})])
    with pytest.raises(EffectError):
        apply_scheduled_effects(_state(), 1, [invalid])
    with pytest.raises(EffectError, match="unknown country"):
        apply_scheduled_effects(_state(), 1, [dict(normalized, target_countries=["Gone"])])


def test_decision_typed_effect_survives_database_reload(tmp_path):
    path = tmp_path / "game.json"
    db = Database(path=path)
    db.create_country("A", _state()["countries"]["A"])
    effect = _op("set_resource", value=0)
    saved = db.upsert_control_decision("A", {"number": 1, "name": "reset", "effects": [effect]})
    assert saved["effects"] == [effect]
    assert Database(path=path).list_control_decisions("A")[0]["effects"] == [effect]
    with pytest.raises(EffectError):
        db.upsert_control_decision("A", {"number": 2, "name": "bad", "effects": [effect, effect]})
    assert len(db.list_control_decisions("A")) == 1


def test_move_service_typed_bundle_save_failure_then_retry(tmp_path):
    path = tmp_path / "game.json"
    db = Database(path=path)
    db.create_country("A", _state()["countries"]["A"])
    db.upsert_control_decision("A", {"number": 1, "name": "reset",
                                      "effects": [_op("set_resource", value=0)]})
    db.commit(lambda state: state["control_decision_choices"].update(
        A={"number": 1, "move": 1}))
    save = db._store.save
    db._store.save = Mock(side_effect=OSError("disk failure"))
    with pytest.raises(OSError):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot()["global_variables"]["move_number"] == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10
    db._store.save = save
    MoveService(db).progress(caps={}, expected_move=1)
    loaded = Database(path=path).snapshot()
    assert loaded["countries"]["A"]["resources"]["money"] == 0
    assert loaded["global_variables"]["move_number"] == 2


def test_move_transaction_rolls_back_prior_effect_for_invalid_typed_global(tmp_path):
    db = Database(path=tmp_path / "game.json")
    db.create_country("A", _state()["countries"]["A"])
    db.create_scheduled_effect({
        "id": "ignored", "name": "gain", "scope": "country", "target_mode": "one",
        "target_countries": ["A"], "start_move": 1, "every_moves": 1,
        "resource_changes": {"money": 3},
    })
    db.create_scheduled_effect({
        "id": "ignored", "name": "global", "scope": "global", "start_move": 1,
        "every_moves": 1, "effects": [{"type": "add_global", "name": "tension", "value": 1}],
    })
    db.commit(lambda state: state["global_variables"].update(tension="2"))
    before = db.snapshot()
    with pytest.raises(EffectError, match="invalid global value: tension"):
        MoveService(db).progress(caps={}, expected_move=1)
    assert db.snapshot() == before
    assert Database(path=tmp_path / "game.json").snapshot() == before


def test_concurrent_effect_commits_validate_against_latest_resources(tmp_path):
    db = Database(path=tmp_path / "game.json")
    db.commit(lambda state: state.update(_state()))
    definition = {"effects": [_op("add_resource", value=-8)]}

    def debit():
        try:
            db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1)))
            return "applied"
        except EffectError:
            return "rejected"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = list(pool.map(lambda _: debit(), range(2)))
    assert sorted(outcomes) == ["applied", "rejected"]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 2


@pytest.mark.parametrize(("resource", "before", "loss", "after"), [
    ("factories", 0, -2, 0), ("factories", 1, -2, 0),
    ("factories", 2, -2, 0), ("factories", 5, -2, 3),
    ("ore", 3, -5, 0), ("divisions", 5, -8, 0),
    ("divisions", 5, -3, 2),
])
def test_mandatory_loss_clamps_balance_and_records_requested_and_applied_loss(resource, before, loss, after):
    from bot.domain.resources import resource_value, total_military_strength
    state = _state()
    record = state["countries"]["A"]
    if resource == "divisions":
        record["resources"][resource] = 2
        record["cap_exempt"] = {"divisions": 3, "ships": 0}
    else:
        record["extra_resources" if resource == "ore" else "resources"][resource] = before
    outcomes = apply_effects(state, {"effects": [
        dict(_op("add_resource", resource=resource, value=loss), clamp_at_zero=True),
        _op("add_resource", {"fixed": "B"}, value=2),
    ]}, EvaluationContext("A", 1), source_kind="trigger_occurrence", source_id="loss", cause_id="move:1")
    assert outcomes[0]["before"] == before and outcomes[0]["after"] == after
    assert (total_military_strength(record, resource) if resource == "divisions"
            else resource_value(record, resource)) == after
    assert state["countries"]["B"]["resources"]["money"] == 7
    fact = state["event_facts"]["event:1"]["payload"]
    assert fact["requested_delta"] == loss and fact["applied_delta"] == after - before
    assert fact["pool"] == ("aggregate" if resource == "divisions" else "regular")
    if resource == "divisions":
        assert record["resources"][resource] == 0 and record["cap_exempt"][resource] == after


@pytest.mark.parametrize("operation", [
    dict(_op("add_resource", value=-1), clamp_at_zero=1),
    dict(_op("add_resource", value=-1), clamp_at_zero="true"),
    dict(_op("add_resource", value=0), clamp_at_zero=True),
    dict(_op("add_resource", value=1), clamp_at_zero=True),
    dict(_op("set_resource", value=0), clamp_at_zero=True),
    dict(_op("add_cap_exempt", resource="divisions", value=-1), clamp_at_zero=True),
    {"type": "add_global", "name": "tension", "value": -1, "clamp_at_zero": True},
])
def test_mandatory_loss_option_rejects_invalid_types_and_operations(operation):
    with pytest.raises(EffectError):
        normalize_effects([operation])


def test_mandatory_loss_does_not_bypass_sibling_validation_or_change_ordinary_costs():
    state = _state()
    original = deepcopy(state)
    for sibling in (_op("add_resource", {"fixed": "missing"}, value=1),
                    _op("add_resource", {"fixed": "B"}, value=-6),
                    dict(_op("add_resource", value=-11), clamp_at_zero=False)):
        with pytest.raises(EffectError):
            apply_effects(state, {"effects": [
                dict(_op("add_resource", value=-50), clamp_at_zero=True), sibling,
            ]}, EvaluationContext("A", 1))
        assert state == original


def test_mandatory_loss_definition_survives_reload_and_failed_save_is_atomic(tmp_path, monkeypatch):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    db.commit(lambda state: state.update(_state()))
    db.upsert_control_decision("A", {"number": 1, "name": "Mandatory loss", "effects": [
        dict(_op("add_resource", value=-50), clamp_at_zero=True)]})
    db = Database(path=db.path, remote_mirror=None)
    definition = db.list_control_decisions("A")[0]
    assert definition["effects"][0]["clamp_at_zero"] is True
    original, disk = db.snapshot(), db.path.read_bytes()
    save = db._store.save
    monkeypatch.setattr(db._store, "save", Mock(side_effect=OSError("save failed")))
    with pytest.raises(OSError, match="save failed"):
        db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1)))
    assert db.snapshot() == original and db.path.read_bytes() == disk
    monkeypatch.setattr(db._store, "save", save)
    db.commit(lambda state: apply_effects(state, definition, EvaluationContext("A", 1)))
    assert Database(path=db.path, remote_mirror=None).snapshot()["countries"]["A"]["resources"]["money"] == 0


def test_mixed_wt_spirit_flag_bundle_is_atomic_and_preserves_historical_ledgers():
    state = _state()
    state["spirits"] = {"s": {"id": "s", "revision": 1, "country": "B", "name": "Spirit",
                               "description": "", "active": False, "modifiers": {}}}
    state["sequence"] = {"event_fact_id": 0}
    state["event_facts"] = {}
    state["resolutions"] = {"historic": {"nested": [1, {"value": 2}]}}
    state["wt_threshold_receipts"] = {}
    bundle = {"effects": [
        _op("add_resource", value=3),
        {"type": "set_country_flag", "target": "acting", "flag": "can_trade", "value": False},
        {"type": "activate_spirit", "spirit_id": "s"},
        {"type": "add_global", "name": "tension", "value": 23},
        _op("set_resource", {"fixed": "B"}, value=5),
    ]}
    before = deepcopy(state)
    country_refs = dict(state["countries"])
    with pytest.raises(EffectError, match="negative resource"):
        apply_effects(state, {"effects": bundle["effects"] + [_op("add_resource", value=-1000)]},
                      EvaluationContext("A", 1), source_kind="decision_used",
                      source_id="use1", cause_id="use1")
    assert state == before
    assert all(country_refs[name] == before["countries"][name] for name in country_refs)
    apply_effects(state, bundle, EvaluationContext("A", 1), source_kind="decision_used",
                  source_id="use1", cause_id="use1")
    assert state["countries"]["A"]["resources"]["money"] == 0
    assert state["countries"]["B"]["resources"]["money"] == 5
    assert state["countries"]["A"]["can_trade"] is False
    assert state["spirits"]["s"]["active"] is True
    assert state["spirits"]["s"]["revision"] == 2
    assert state["wt_threshold_receipts"]["25"]["wt"] == 25
    assert len(state["event_facts"]) == state["sequence"]["event_fact_id"] == 5
    assert state["resolutions"] == before["resolutions"]
    assert all(state["countries"][name] is country_refs[name] for name in country_refs)
