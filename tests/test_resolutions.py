from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from bot.application.resolutions import ResolutionService, create_resolution_in_state
from bot.config import BotConfig
from bot.database import Database
from bot.domain.effects import EffectError
from bot.domain.resolutions import ResolutionError


def _country(money=10):
    return {"resources": {"money": money}, "extra_resources": {},
            "disabled_resources": [], "players": []}


def _effect(value=5, target="acting"):
    return {"type": "add_resource", "target": target, "resource": "money", "value": value}


def _set(value, target="acting"):
    return {"type": "set_resource", "target": target, "resource": "money", "value": value}


def _stage(*, kind="choice", country="A", options=None, stage_id="choice"):
    scope = {"kind": "sysadmin"} if kind == "admin_approval" else {"kind": "country", "country": country}
    return {"id": stage_id, "kind": kind, "scope": scope, "options": options or [
        {"id": "yes", "label": {"en": "Yes", "uk": "Так"}, "result": "success", "effects": [_effect()]},
        {"id": "no", "label": {"en": "No", "uk": "Ні"}, "result": "failure", "effects": []},
    ]}


@pytest.fixture
def world(tmp_path, monkeypatch):
    monkeypatch.delenv("SYSADMIN_IDS", raising=False)
    db = Database(path=tmp_path / "state.json", remote_mirror=None)
    db.create_country("A", _country())
    db.create_country("B", _country())
    db.register_player(11)
    db.add_player_country(11, "A")
    config = BotConfig(bot_token="token", sysadmins=[90])
    service = ResolutionService(db, config=config, clock=lambda: 100.0)
    return db, service


def _create(service, *, stages=None, available_move=1, source_use_id="use-1", **overrides):
    args = {
        "source_kind": "decision", "source_id": "decision-1", "source_country": "A",
        "source_use_id": source_use_id, "source_move": 1, "available_move": available_move,
        "source_definition": {"id": "decision-1", "description": "Accepted text"},
        "title": {"en": "Accepted", "uk": "Прийнято"},
        "description": {"en": "Original", "uk": "Початковий"},
        "stages": stages or [_stage()],
    }
    args.update(overrides)
    result = service.create(**args)
    assert result.status == "created"
    return result.resolution


def _respond(service, record, actor=11, option="yes", **overrides):
    args = {
        "resolution_id": record["id"], "expected_revision": record["revision"],
        "stage_id": record["stages"][record["current_stage"]]["id"],
        "expected_stage_revision": record["stage_revision"],
        "option_id": option, "actor_user_id": actor,
    }
    args.update(overrides)
    return service.respond(**args)


def test_pending_round_trip_and_localized_current_eligibility(world):
    db, service = world
    accepted = _create(service, available_move=2)
    assert _respond(service, accepted).status == "unavailable"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10

    restored = ResolutionService(Database(path=db.path, remote_mirror=None),
                                 config=BotConfig(bot_token="token", sysadmins=[90]))
    assert restored.get(accepted["id"]) == accepted
    view = restored.view(accepted["id"], language="uk")
    assert view["title"] == "Прийнято"
    assert view["description"] == "Початковий"
    assert view["stage"]["options"][0]["label"] == "Так"
    assert view["stage"]["options"][0]["effects"] == [_effect()]
    assert view["eligible_actor_ids"] == [11]
    assert view["available"] is False
    assert restored.list_pending(available_only=True) == []
    db.update(lambda state: state["global_variables"].update(move_number=2))
    assert service.list_pending(available_only=True)[0]["id"] == accepted["id"]


@pytest.mark.parametrize("option, outcome, money", [("yes", "success", 15), ("no", "failure", 10)])
def test_terminal_effects_once_and_round_trip(world, option, outcome, money):
    db, service = world
    accepted = _create(service)
    winning = _respond(service, accepted, option=option)
    assert winning.status == "resolved"
    assert winning.resolution["outcome"]["status"] == outcome
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == money
    facts = [fact for fact in db.snapshot()["event_facts"].values()
             if fact["source"]["kind"] == "resolution"]
    assert len(facts) == (1 if option == "yes" else 0)
    if facts:
        assert facts[0]["cause_id"] == accepted["id"]
        assert facts[0]["payload"]["requested_delta"] == 5
    assert _respond(service, accepted, option=option).status == "already_resolved"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == money
    assert len([fact for fact in db.snapshot()["event_facts"].values()
                if fact["source"]["kind"] == "resolution"]) == len(facts)

    restored_db = Database(path=db.path, remote_mirror=None)
    restored = ResolutionService(restored_db)
    assert restored.get(accepted["id"])["outcome"]["status"] == outcome
    assert restored.view(accepted["id"])["eligible_actor_ids"] == []
    assert restored.list_pending() == []


def test_invalid_source_stage_option_actor_and_revisions(world):
    db, service = world
    with pytest.raises(ResolutionError, match="source id"):
        _create(service, source_id="")
    with pytest.raises(ResolutionError, match="final stage"):
        _create(service, stages=[_stage(options=[
            {"id": "next", "label": "Next", "result": "continue", "effects": []}
        ])])
    accepted = _create(service)
    before = db.snapshot()
    assert _respond(service, accepted, option="missing").status == "invalid_option"
    assert _respond(service, accepted, actor=44).status == "unauthorized"
    assert _respond(service, accepted, actor=0).status == "invalid_actor"
    assert _respond(service, accepted, stage_id="other").status == "stale_stage"
    assert _respond(service, accepted, expected_stage_revision=2).status == "stale_stage"
    assert _respond(service, accepted, expected_revision=2).status == "stale_revision"
    assert service.respond(resolution_id="missing", expected_revision=1, stage_id="choice",
                           expected_stage_revision=1, option_id="yes", actor_user_id=11).status == "not_found"
    assert db.snapshot() == before


def test_live_controller_removal_addition_and_no_request_rewrite(world):
    db, service = world
    accepted = _create(service)
    before = service.get(accepted["id"])
    db.remove_player_country(11, "A")
    db.register_player(12)
    db.add_player_country(12, "A")
    assert service.get(accepted["id"]) == before
    assert _respond(service, accepted, actor=11).status == "unauthorized"
    assert service.view(accepted["id"])["eligible_actor_ids"] == [12]
    assert _respond(service, accepted, actor=90).status == "unauthorized"
    assert _respond(service, accepted, actor=12).status == "resolved"


def test_zero_controller_sysadmin_fallback_and_revocation(world):
    db, service = world
    db.remove_player_country(11, "A")
    accepted = _create(service)
    assert service.view(accepted["id"])["eligible_actor_ids"] == [90]
    assert service.view(accepted["id"])["sysadmin_fallback"] is True
    assert _respond(service, accepted, actor=11).status == "unauthorized"
    assert _respond(service, accepted, actor=44).status == "unauthorized"
    db.register_player(12)
    db.add_player_country(12, "A")
    assert service.get(accepted["id"]) == accepted
    assert _respond(service, accepted, actor=90).status == "unauthorized"
    db.remove_player_country(12, "A")
    assert _respond(service, accepted, actor=90).status == "resolved"
    assert service.get(accepted["id"])["responses"][0]["actor_role"] == "sysadmin"


def test_persisted_sysadmin_role_and_admin_stage(world):
    db, service = world
    db.add_sysadmin(91)
    db.remove_player_country(11, "A")
    accepted = _create(service, stages=[_stage(kind="admin_approval")])
    assert _respond(service, accepted, actor=11).status == "unauthorized"
    assert _respond(service, accepted, actor=91).status == "resolved"


def test_two_competing_finalizers_serialize(world):
    db, service = world
    db.register_player(12)
    db.add_player_country(12, "A")
    accepted = _create(service)
    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(_respond, service, accepted, actor=actor, option=option)
                   for actor, option in ((11, "yes"), (12, "no"))]
        results = [future.result() for future in futures]
    assert sorted(result.status for result in results) == ["already_resolved", "resolved"]
    winner = next(result for result in results if result.status == "resolved")
    assert len(db.snapshot()["resolutions"][accepted["id"]]["responses"]) == 1
    expected_money = 15 if winner.resolution["outcome"]["status"] == "success" else 10
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == expected_money


def test_staged_success_defers_effects_and_failure_omits_prior_branch_effects(world):
    db, service = world
    stages = [
        _stage(options=[{"id": "branch", "label": "Branch", "result": "continue", "effects": [_effect(3)]}]),
        _stage(kind="country_approval", stage_id="approval"),
    ]
    first = _create(service, stages=stages)
    advanced = _respond(service, first, option="branch")
    assert advanced.status == "advanced"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10
    assert _respond(service, first, option="branch").status == "stale_revision"
    failed = _respond(service, advanced.resolution, option="no")
    assert failed.resolution["outcome"] == {"status": "failure", "effects": []}
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10

    second = _create(service, stages=stages, source_use_id="use-2")
    advanced = _respond(service, second, option="branch")
    succeeded = _respond(service, advanced.resolution, option="yes")
    assert succeeded.resolution["outcome"]["status"] == "success"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 18
    reloaded = Database(path=db.path, remote_mirror=None)
    assert len(reloaded.snapshot()["resolutions"][second["id"]]["responses"]) == 2


@pytest.mark.parametrize("terminal_target, bindings", [
    ("acting", None),
    ({"fixed": "A"}, None),
    ({"binding": "recipient"}, {"countries": {"recipient": "A"}, "resources": {}}),
])
def test_staged_success_rejects_duplicate_resolved_assignment_atomically(
    world, terminal_target, bindings
):
    db, service = world
    stages = [
        _stage(options=[{"id": "branch", "label": "Branch", "result": "continue",
                         "effects": [_set(20)]}]),
        _stage(kind="admin_approval", stage_id="approval", options=[
            {"id": "yes", "label": "Yes", "result": "success",
             "effects": [_set(30, terminal_target)]}
        ]),
    ]
    accepted = _create(service, stages=stages, target_bindings=bindings)
    advanced = _respond(service, accepted, option="branch").resolution
    before = db.snapshot()
    disk_before = json.loads(db.path.read_text(encoding="utf-8"))
    assert any("duplicate" in issue for issue in service.view(accepted["id"])["issues"])
    assert any("duplicate" in issue for issue in service.diagnose()[0]["issues"])

    with pytest.raises(EffectError, match="duplicate"):
        _respond(service, advanced, actor=90)
    assert db.snapshot() == before
    assert json.loads(db.path.read_text(encoding="utf-8")) == disk_before
    assert service.get(accepted["id"]) == advanced


@pytest.mark.parametrize("first, second, expected", [
    (_effect(3), _set(7), 7),
    (_set(7), _effect(3), 10),
])
def test_staged_success_preserves_ordered_add_and_set(world, first, second, expected):
    db, service = world
    accepted = _create(service, stages=[
        _stage(options=[{"id": "branch", "label": "Branch", "result": "continue",
                         "effects": [first]}]),
        _stage(stage_id="approval", options=[
            {"id": "yes", "label": "Yes", "result": "success", "effects": [second]}
        ]),
    ])
    advanced = _respond(service, accepted, option="branch").resolution
    resolved = _respond(service, advanced).resolution
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == expected
    assert resolved["outcome"]["effects"] == [
        {"type": first["type"], "country": "A", "resource": "money", "before": 10,
         "after": first["value"] if first["type"] == "set_resource" else 10 + first["value"]},
        {"type": second["type"], "country": "A", "resource": "money",
         "before": first["value"] if first["type"] == "set_resource" else 10 + first["value"],
         "after": expected},
    ]


def test_staged_success_commits_complete_nonconflicting_bundle(world):
    db, service = world
    accepted = _create(service, stages=[
        _stage(options=[{"id": "branch", "label": "Branch", "result": "continue",
                         "effects": [_effect(3), {"type": "add_global", "name": "tension", "value": 2}]}]),
        _stage(stage_id="approval", options=[
            {"id": "yes", "label": "Yes", "result": "success",
             "effects": [_set(4, {"fixed": "B"})]}
        ]),
    ])
    advanced = _respond(service, accepted, option="branch").resolution
    resolved = _respond(service, advanced).resolution
    assert resolved["outcome"]["effects"] == [
        {"type": "add_resource", "country": "A", "resource": "money", "before": 10, "after": 13},
        {"type": "add_global", "name": "tension", "before": 0, "after": 2},
        {"type": "set_resource", "country": "B", "resource": "money", "before": 10, "after": 4},
    ]
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 13
    assert db.snapshot()["countries"]["B"]["resources"]["money"] == 4
    assert db.snapshot()["global_variables"]["tension"] == 2
    reloaded = Database(path=db.path, remote_mirror=None)
    assert reloaded.snapshot()["resolutions"][accepted["id"]]["outcome"] == resolved["outcome"]


def test_later_explicit_failure_bundle_is_atomic_and_excludes_continue_effects(world):
    db, service = world
    use = {"id": "use-1", "country": "A", "number": 1,
           "definition_id": "decision-1", "revision": 1,
           "name": "Accepted", "source_move": 1}
    db.update(lambda state: state["control_decision_history"]["uses"].append(use))
    accepted = _create(service, stages=[
        _stage(options=[{"id": "branch", "label": "Branch", "result": "continue",
                         "effects": [_effect(50)]}]),
        _stage(stage_id="approval", options=[
            {"id": "no", "label": "No", "result": "failure", "effects": [
                {"type": "add_global", "name": "tension", "value": 2}, _effect(-100),
            ]}
        ]),
    ])
    advanced = _respond(service, accepted, option="branch").resolution
    before = db.snapshot()
    with pytest.raises(EffectError, match="negative resource"):
        _respond(service, advanced, option="no")
    assert db.snapshot() == before
    db.update(lambda state: state["countries"]["A"]["resources"].update(money=100))
    failed = _respond(service, advanced, option="no").resolution
    assert failed["outcome"] == {"status": "failure", "effects": [
        {"type": "add_global", "name": "tension", "before": 0, "after": 2},
        {"type": "add_resource", "country": "A", "resource": "money", "before": 100, "after": 0},
    ]}
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0
    assert db.snapshot()["control_decision_history"]["uses"] == [use]


def test_source_snapshot_survives_definition_edit_delete_and_idempotent_create(world):
    db, service = world
    source = {"id": "decision-1", "description": "Accepted text"}
    accepted = _create(service, source_definition=source)
    source["description"] = "Edited outside"
    db.update(lambda state: state["control_decisions"].update(A=[{"id": "decision-1", "description": "Edited persisted"}]))
    db.update(lambda state: state["control_decisions"].clear())
    assert service.get(accepted["id"])["source"]["definition"]["description"] == "Accepted text"
    again = service.create(source_kind="decision", source_id="decision-1", source_country="A",
                           source_use_id="use-1", source_move=1, available_move=1,
                           source_definition={"changed": True}, title="Changed", description="Changed",
                           stages=[_stage()])
    assert again.status == "already_exists"
    assert again.resolution == accepted
    assert _respond(service, accepted).status == "resolved"


def test_creation_can_share_a_source_transaction(world):
    db, service = world
    first = _create(service)
    second = deepcopy(first)
    second["id"] = "second-use"
    second["source"]["use_id"] = "use-2"

    def consume_and_create(state):
        state["global_variables"]["tension"] += 1
        assert create_resolution_in_state(state, second).status == "created"

    db.commit(consume_and_create)
    restored = Database(path=db.path, remote_mirror=None)
    assert restored.snapshot()["global_variables"]["tension"] == 1
    assert restored.snapshot()["resolutions"]["second-use"]["source"]["use_id"] == "use-2"


def test_deleted_bound_target_and_source_are_diagnosed_without_rebinding(world):
    db, service = world
    target_effect = _effect(5, {"binding": "recipient"})
    accepted = _create(service, stages=[_stage(options=[
        {"id": "yes", "label": "Yes", "result": "success", "effects": [target_effect]}
    ])], target_bindings={"countries": {"recipient": "B"}, "resources": {}})
    db.delete_country("B")
    assert _respond(service, accepted).status == "invalid_configuration"
    assert any("missing bound country: B" in issue for issue in service.diagnose()[0]["issues"])
    db.create_country("b", _country())
    assert _respond(service, accepted).status == "invalid_configuration"
    assert db.snapshot()["countries"]["b"]["resources"]["money"] == 10
    db.delete_country("A")
    assert _respond(service, accepted, actor=90).status == "invalid_configuration"
    assert service.get(accepted["id"])["status"] == "pending"


def test_removed_bound_resource_is_diagnosed_before_response(world):
    db, service = world
    db.update(lambda state: state["countries"]["B"]["extra_resources"].update(gold=2))
    accepted = _create(service, stages=[_stage(options=[
        {"id": "yes", "label": "Yes", "result": "success", "effects": [
            {"type": "add_resource", "target": {"binding": "recipient"},
             "resource": {"binding": "commodity"}, "value": 1}
        ]}
    ])], target_bindings={"countries": {"recipient": "B"},
                         "resources": {"commodity": "gold"}})
    db.update(lambda state: state["countries"]["B"]["extra_resources"].pop("gold"))
    assert _respond(service, accepted).status == "invalid_configuration"
    assert "missing target resource: B.gold" in service.diagnose()[0]["issues"]
    assert service.get(accepted["id"])["status"] == "pending"


def test_default_failure_can_resolve_when_unused_success_target_disappears(world):
    db, service = world
    accepted = _create(service, stages=[_stage(options=[
        {"id": "yes", "label": "Yes", "result": "success",
         "effects": [_effect(5, {"fixed": "B"})]},
        {"id": "no", "label": "No", "result": "failure", "effects": []},
    ])])
    db.delete_country("B")
    assert "missing fixed target: B" in service.diagnose()[0]["issues"]
    assert _respond(service, accepted, option="yes").status == "invalid_configuration"
    failed = _respond(service, accepted, option="no")
    assert failed.status == "resolved"
    assert failed.resolution["outcome"] == {"status": "failure", "effects": []}
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 10


def test_explicit_failure_effects_do_not_run_success_bundle(world):
    db, service = world
    accepted = _create(service, stages=[_stage(options=[
        {"id": "yes", "label": "Yes", "result": "success", "effects": [_effect(50)]},
        {"id": "no", "label": "No", "result": "failure", "effects": [_effect(-2)]},
    ])])
    failed = _respond(service, accepted, option="no")
    assert failed.resolution["outcome"]["status"] == "failure"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 8


def test_live_persisted_sysadmin_revocation_denies_fallback(world):
    db, _ = world
    db.remove_player_country(11, "A")
    db.add_sysadmin(91)
    service = ResolutionService(db)
    accepted = _create(service)
    assert service.view(accepted["id"])["eligible_actor_ids"] == [91]
    db.remove_sysadmin(91)
    assert _respond(service, accepted, actor=91).status == "unauthorized"
    assert service.diagnose()[0]["id"] == accepted["id"]


def test_save_failure_rolls_back_response_and_retry(world, monkeypatch):
    db, service = world
    accepted = _create(service)
    before = db.snapshot()
    disk_before = json.loads(db.path.read_text(encoding="utf-8"))
    save = db._store.save

    def fail(_state):
        raise OSError("disk full")

    monkeypatch.setattr(db._store, "save", fail)
    with pytest.raises(OSError, match="disk full"):
        _respond(service, accepted)
    assert db.snapshot() == before
    assert json.loads(db.path.read_text(encoding="utf-8")) == disk_before
    monkeypatch.setattr(db._store, "save", save)
    assert _respond(service, accepted).status == "resolved"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 15


def test_effect_failure_rolls_back_response_and_can_retry(world):
    db, service = world
    accepted = _create(service, stages=[_stage(options=[
        {"id": "cost", "label": "Cost", "result": "success", "effects": [_effect(-100)]}
    ])])
    before = db.snapshot()
    with pytest.raises(EffectError, match="negative resource"):
        _respond(service, accepted, option="cost")
    assert db.snapshot() == before
    db.update(lambda state: state["countries"]["A"]["resources"].update(money=100))
    assert _respond(service, accepted, option="cost").status == "resolved"
    assert db.snapshot()["countries"]["A"]["resources"]["money"] == 0


def test_malformed_persisted_request_survives_reload_for_diagnostics(world):
    db, service = world
    accepted = _create(service)
    damaged = deepcopy(accepted)
    damaged["stages"][0]["options"] = []
    db.update(lambda state: state["resolutions"].update({accepted["id"]: damaged}))
    restored = ResolutionService(Database(path=db.path, remote_mirror=None))
    assert restored.get(accepted["id"]) == damaged
    assert restored.respond(resolution_id=accepted["id"], expected_revision=1,
                            stage_id="choice", expected_stage_revision=1,
                            option_id="yes", actor_user_id=11).status == "invalid_configuration"
    assert restored.diagnose()[0]["id"] == accepted["id"]
    assert "stage options" in restored.diagnose()[0]["issues"][0]


def test_malformed_collection_is_diagnosed_without_rewriting_it(world):
    db, service = world
    db.update(lambda state: state.update(resolutions=[{"unexpected": True}]))
    restored_db = Database(path=db.path, remote_mirror=None)
    restored = ResolutionService(restored_db)
    assert restored.diagnose() == [{"id": None, "issues": ["resolutions collection is not an object"]}]
    assert restored.respond(resolution_id="missing", expected_revision=1, stage_id="x",
                            expected_stage_revision=1, option_id="yes",
                            actor_user_id=11).status == "invalid_configuration"
    assert restored_db.snapshot()["resolutions"] == [{"unexpected": True}]


def test_casefold_country_collision_cannot_redirect_bound_effect(world):
    db, service = world
    accepted = _create(service, stages=[_stage(options=[
        {"id": "yes", "label": "Yes", "result": "success",
         "effects": [_effect(5, {"fixed": "B"})]}
    ])])
    db.create_country("b", _country())
    db.update(lambda state: state.update(countries={"b": state["countries"]["b"],
                                                       **{name: entry for name, entry in state["countries"].items()
                                                          if name != "b"}}))
    assert _respond(service, accepted).status == "invalid_configuration"
    assert "ambiguous country target: B" in service.diagnose()[0]["issues"]
    assert db.snapshot()["countries"]["b"]["resources"]["money"] == 10


def test_no_eligible_responder_is_visible_without_mutation(world, monkeypatch):
    db, _ = world
    db.remove_player_country(11, "A")
    service = ResolutionService(db)
    accepted = _create(service)
    before = db.snapshot()
    assert service.view(accepted["id"])["eligible_actor_ids"] == []
    assert "no eligible responder" in service.diagnose()[0]["issues"][0]
    assert db.snapshot() == before
