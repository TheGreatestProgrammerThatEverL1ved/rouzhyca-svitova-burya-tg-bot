from __future__ import annotations

import json
from copy import deepcopy
from unittest.mock import Mock

import pytest

from bot.application import MoveService
from bot.database import Database
from bot.domain.decision_history import count as decision_use_count
from bot.domain.campaign_effects import (
    ScheduledCampaignEffect,
    apply_scheduled_effects,
)
from bot.domain.moves import resolve_move


def _country(name: str, **resources):
    values = {
        "money": 0,
        "happiness": 0,
        "factories": 0,
        "military_factories": 0,
        "shipyards": 0,
        "divisions": 0,
        "ships": 0,
        "steel": 0,
        "oil": 0,
    }
    values.update(resources)
    return {
        "name": name,
        "resources": values,
        "extra_resources": {},
        "disabled_resources": [],
        "modifiers": {},
        "players": [],
    }


def _effect(effect_id="effect", **overrides):
    value = {
        "id": effect_id,
        "name": "Scheduled grant",
        "enabled": True,
        "scope": "country",
        "target_mode": "one",
        "target_countries": ["A"],
        "start_move": 1,
        "end_move": None,
        "every_moves": 1,
        "conditions": [],
        "resource_changes": {"money": 5},
        "global_changes": {},
    }
    value.update(overrides)
    return value


def _state(*names, move=1):
    return {
        "countries": {name: _country(name) for name in names},
        "global_variables": {"move_number": move, "tension": 0},
        "control_decisions": {},
        "control_decision_choices": {},
        "control_decision_history": {},
        "wars": {},
    }


def test_model_rejects_invalid_or_ambiguous_definitions():
    invalid = [
        _effect(name=""),
        _effect(start_move=0),
        _effect(start_move=1.5),
        _effect(start_move="1"),
        _effect(every_moves=0),
        _effect(every_moves=1.5),
        _effect(start_move=3, end_move=2),
        _effect(end_move="3"),
        _effect(target_mode="one", target_countries=[]),
        _effect(target_mode="all", target_countries=["A"]),
        _effect(global_changes={"tension": 1}),
        _effect(resource_changes={"money": 2.5}),
        _effect(conditions=["not executable"]),
        _effect(
            scope="global",
            target_mode=None,
            target_countries=[],
            resource_changes={},
            global_changes={"move_number": 1},
        ),
        _effect(
            scope="global",
            target_mode=None,
            target_countries=[],
            conditions=["money > 0"],
            resource_changes={},
            global_changes={"tension": 1},
        ),
        _effect(
            scope="global",
            target_mode=None,
            target_countries=[],
            conditions=["global.. >= 0"],
            resource_changes={},
            global_changes={"tension": 1},
        ),
        _effect(
            scope="global",
            target_mode=None,
            target_countries=[],
            resource_changes={},
            global_changes={"tension": "1"},
        ),
    ]

    for definition in invalid:
        with pytest.raises(ValueError):
            ScheduledCampaignEffect.from_mapping(definition)


def test_database_crud_enable_disable_and_json_reload(tmp_path):
    path = tmp_path / "database.json"
    db = Database(path=path)

    created = db.create_scheduled_effect(_effect(id="ignored"))
    assert created["id"] != "ignored"
    assert db.get_scheduled_effect(created["id"]) == created

    created["name"] = "Edited name"
    edited = db.upsert_scheduled_effect(created)
    assert db.list_scheduled_effects() == [edited]

    disabled = db.set_scheduled_effect_enabled(created["id"], False)
    assert disabled is not None and disabled["enabled"] is False
    assert Database(path=path).get_scheduled_effect(created["id"]) == disabled

    enabled = db.set_scheduled_effect_enabled(created["id"], True)
    assert enabled is not None and enabled["enabled"] is True
    assert db.delete_scheduled_effect(created["id"]) is True
    assert db.delete_scheduled_effect(created["id"]) is False
    assert Database(path=path).list_scheduled_effects() == []


def test_database_round_trip_uploads_complete_scheduled_definition(tmp_path):
    mirror = Mock()
    mirror.download_to_file.return_value = False
    uploads = []

    def upload(path, key):
        uploads.append((json.loads(path.read_text(encoding="utf-8")), key))
        return True

    mirror.upload_file.side_effect = upload
    path = tmp_path / "database.json"
    db = Database(path=path, remote_mirror=mirror)

    created = db.create_scheduled_effect(
        _effect(
            target_mode="selected",
            target_countries=["A", "B"],
            conditions=["money >= 0", "global.tension < 5"],
        )
    )

    persisted = json.loads(path.read_text(encoding="utf-8"))
    assert persisted["scheduled_campaign_effects"] == [created]
    assert db.wait_for_remote(1)
    assert uploads[-1][0]["scheduled_campaign_effects"] == [created]
    assert uploads[-1][1] == "data/database.json"
    assert db.shutdown_remote(1)


def test_malformed_persisted_definitions_are_dropped_but_stale_targets_survive(tmp_path):
    path = tmp_path / "database.json"
    valid_stale = _effect(target_countries=["Deleted country"])
    path.write_text(
        json.dumps(
            {
                "countries": {},
                "global_variables": {"move_number": 1},
                "scheduled_campaign_effects": [
                    valid_stale,
                    _effect("bad", every_moves=0),
                    "not a mapping",
                    _effect("effect", name="duplicate id"),
                ],
            }
        ),
        encoding="utf-8",
    )

    effects = Database(path=path).list_scheduled_effects()

    assert effects == [ScheduledCampaignEffect.from_mapping(valid_stale).to_dict()]
    assert json.loads(path.read_text(encoding="utf-8"))[
        "scheduled_campaign_effects"
    ] == effects


@pytest.mark.parametrize(
    ("target_mode", "targets", "expected"),
    [
        ("one", ["B"], {"A": 0, "B": 5, "C": 0}),
        ("selected", ["A", "C"], {"A": 5, "B": 0, "C": 5}),
        ("all", [], {"A": 5, "B": 5, "C": 5}),
    ],
)
def test_country_target_modes(target_mode, targets, expected):
    state = _state("A", "B", "C")

    result = apply_scheduled_effects(
        state,
        1,
        [_effect(target_mode=target_mode, target_countries=targets)],
    )

    assert {
        name: info["resources"]["money"]
        for name, info in state["countries"].items()
    } == expected
    assert len(result.applied) == sum(value > 0 for value in expected.values())


@pytest.mark.parametrize(
    ("move", "enabled", "expected"),
    [
        (1, True, 0),
        (2, True, 5),
        (3, True, 0),
        (4, True, 5),
        (5, True, 0),
        (6, True, 0),
        (2, False, 0),
    ],
)
def test_start_end_every_n_and_enabled_schedule(move, enabled, expected):
    state = _state("A", move=move)
    definition = _effect(
        enabled=enabled,
        start_move=2,
        end_move=5,
        every_moves=2,
    )

    apply_scheduled_effects(state, move, [definition])

    assert state["countries"]["A"]["resources"]["money"] == expected


def test_country_conditions_cover_local_extra_global_foreign_and_war_operands():
    state = _state("A", "B")
    state["countries"]["A"]["resources"]["money"] = 10
    state["countries"]["A"]["extra_resources"]["uranium"] = 2
    state["countries"]["B"]["resources"]["oil"] = 3
    state["global_variables"]["tension"] = 4
    state["wars"] = {"A|B": {"countries": ["A", "B"], "ended_at": None}}
    passing = _effect(
        conditions=[
            "money >= 10",
            "uranium == 2",
            "global.tension < 5",
            "B.oil == 3",
            "at war with B",
        ]
    )

    passed = apply_scheduled_effects(state, 1, [passing])
    failed = apply_scheduled_effects(
        state,
        1,
        [_effect("failed", conditions=["global.tension > 10"])],
    )

    assert state["countries"]["A"]["resources"]["money"] == 15
    assert passed.applied[0]["country"] == "A"
    assert failed.skipped[0]["reason"] == "conditions"


def test_country_effect_does_not_apply_for_an_unknown_named_war_opponent():
    state = _state("A", "B")
    state["wars"] = {"A|B": {"countries": ["A", "B"], "ended_at": None}}
    definition = _effect(conditions=["at war with Typo"])

    result = apply_scheduled_effects(state, 1, [definition])

    assert state["countries"]["A"]["resources"]["money"] == 0
    assert result.applied == []
    assert result.skipped[0]["reason"] == "conditions"


def test_each_target_condition_uses_the_same_pre_effect_snapshot():
    state = _state("A", "B")
    state["countries"]["A"]["resources"]["money"] = 5
    state["countries"]["B"]["resources"]["money"] = 5
    definition = _effect(
        target_mode="selected",
        target_countries=["A", "B"],
        conditions=["A.money == B.money"],
        resource_changes={"money": 1},
    )

    result = apply_scheduled_effects(state, 1, [definition])

    assert [entry["country"] for entry in result.applied] == ["A", "B"]
    assert state["countries"]["A"]["resources"]["money"] == 6
    assert state["countries"]["B"]["resources"]["money"] == 6


def test_global_effect_applies_exactly_once_and_uses_only_global_conditions():
    state = _state("A", "B", "C")
    definition = _effect(
        scope="global",
        target_mode=None,
        target_countries=[],
        conditions=["global.tension == 0"],
        resource_changes={},
        global_changes={"tension": 3},
    )

    result = apply_scheduled_effects(state, 1, [definition])

    assert state["global_variables"]["tension"] == 3
    assert len(result.applied) == 1
    assert result.applied[0]["global_changes"] == {"tension": 3}


def test_global_effect_skips_a_non_numeric_existing_global_without_crashing():
    state = _state("A")
    state["global_variables"]["tension"] = "unknown"
    definition = _effect(
        scope="global",
        target_mode=None,
        target_countries=[],
        resource_changes={},
        global_changes={"tension": 3},
    )

    result = apply_scheduled_effects(state, 1, [definition])

    assert state["global_variables"]["tension"] == "unknown"
    assert result.skipped[0]["reason"] == "invalid_global_value"


def test_negative_target_and_missing_target_are_skipped_without_blocking_others():
    state = _state("A", "B")
    state["countries"]["A"]["resources"]["money"] = 2
    state["countries"]["B"]["resources"]["money"] = 7
    definition = _effect(
        target_mode="selected",
        target_countries=["A", "Missing", "B"],
        resource_changes={"money": -5},
    )

    result = apply_scheduled_effects(state, 1, [definition])

    assert state["countries"]["A"]["resources"]["money"] == 2
    assert state["countries"]["B"]["resources"]["money"] == 2
    assert [(item.get("country"), item["reason"]) for item in result.skipped] == [
        ("Missing", "missing_country"),
        ("A", "negative_resource"),
    ]


def test_move_order_is_production_then_decision_then_effect_then_caps():
    state = _state("A")
    state["countries"]["A"]["resources"]["factories"] = 1
    state["control_decisions"] = {
        "A": [
            {
                "number": 1,
                "name": "Decision",
                "conditions": ["money == 50"],
                "resource_changes": {"money": 10},
            }
        ]
    }
    state["control_decision_choices"] = {"A": {"number": 1, "move": 1}}
    state["scheduled_campaign_effects"] = [
        _effect(conditions=["money == 60"], resource_changes={"money": 20})
    ]
    original = deepcopy(state)

    result = resolve_move(state, caps={"money": {"max": 70}})

    assert state == original
    assert result.state["countries"]["A"]["resources"]["money"] == 70
    assert result.applied_decisions["A"]["number"] == 1
    assert result.applied_scheduled_effects[0]["country"] == "A"
    assert decision_use_count(result.state, "A", 1) == 1


def test_move_service_persists_effects_in_one_commit(tmp_path):
    db = Database(path=tmp_path / "database.json")
    db.create_country("A", _country("A", money=1))
    db.create_scheduled_effect(_effect(resource_changes={"money": 4}))
    save = Mock(wraps=db._store.save)
    db._store.save = save

    result = MoveService(db).progress(caps={}, expected_move=1)

    assert save.call_count == 1
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 5
    assert result.applied_scheduled_effects[0]["resource_changes"] == {"money": 4}
