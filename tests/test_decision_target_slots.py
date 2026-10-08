from __future__ import annotations

import importlib
import asyncio
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from bot.application import DecisionWarService, MoveService, TriggerService
from bot.application.resolutions import ResolutionService
from bot.config import BotConfig
from bot.database import Database
from bot.domain.effects import EffectError
from bot.i18n import I18nManager
from bot.telegram.target_selectors import keyboard, resolve, token
from bot.telegram.admin_decision_slots import apply_effects as apply_slot_effects
from bot.telegram.admin_decisions import _apply_control_decision_uses
from bot.telegram.admin_decision_branches import (_apply_control_decision_branch_name,
                                                  _apply_control_decision_branch_effects)
from bot.telegram.admin_decision_approvals import apply_effects as apply_approval_effects
from bot.telegram.admin_decision_bound_effects import apply_value as apply_bound_value
from bot.telegram import admin_moves


main = importlib.import_module("bot.main")


def _world(tmp_path):
    db = Database(path=tmp_path / "game.json", remote_mirror=None)
    for name in ("Bulgaria", "Greece", "Romania", "Italy", "France", "Serbia"):
        db.create_country(name, {"name": name, "resources": {
            "money": 500, "happiness": 50, "divisions": 10, "ships": 40,
            "factories": 5}, "extra_resources": {}, "disabled_resources": [],
            "players": [], "modifiers": {}, "deals": []})
    for actor, country in ((11, "Bulgaria"), (12, "Bulgaria"), (21, "Greece"),
                           (31, "Romania"), (41, "Italy")):
        db.register_player(actor)
        db.add_player_country(actor, country)
    return db, BotConfig(bot_token="123:test", sysadmins=[91], admins=[90], enable_i18n=True)


def _slot(*names, minimum=None, allow_self=True):
    return {"kind": "country" if len(names) == 1 else "countries",
            "bindings": list(names), "min": len(names) if minimum is None else minimum,
            "max": len(names), "allow_self": allow_self}


def _effect(resource, value, target="acting"):
    return {"type": "add_resource", "target": target, "resource": resource, "value": value}


def _consume(db, country, *, slots, effects, branch=None, approvals=None):
    definition = {"number": 1, "name": "Fixture", "description": "Manual parts remain manual.",
                  "target_slots": slots}
    if branch is None:
        definition["resolution_effects"] = effects
    else:
        definition["player_branch"] = branch
    if approvals:
        definition["approval_stages"] = approvals
    saved = db.upsert_control_decision(country, definition)
    assert DecisionWarService(db).select_decision(country=country, number=1).status == "saved"
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert len(result.created_resolution_ids) == 1
    record = db.snapshot()["resolutions"][result.created_resolution_ids[0]]
    assert record["source"]["definition"] == saved
    return record


def _bind(service, record, actor, slot, country):
    return service.edit_proposal(resolution_id=record["id"], expected_revision=record["revision"],
                                 actor_user_id=actor, slot_binding=slot, target_country=country)


def _respond(service, record, actor=11, option="confirm"):
    stage = record["stages"][record["current_stage"]]
    return service.respond(resolution_id=record["id"], expected_revision=record["revision"],
                           stage_id=stage["id"], expected_stage_revision=record["stage_revision"],
                           option_id=option, actor_user_id=actor)


def _context(db, config):
    return SimpleNamespace(
        application=SimpleNamespace(bot_data={"db": db, "config": config,
                                              "i18n": I18nManager(config),
                                              "resource_emojis": {}, "resource_caps": {}}),
        user_data={}, bot=SimpleNamespace(send_message=AsyncMock(), edit_message_text=AsyncMock()))


async def _route(context, actor, data):
    message = SimpleNamespace(chat_id=actor, message_id=1,
                              chat=SimpleNamespace(id=actor), delete=AsyncMock())
    query = SimpleNamespace(data=data, from_user=SimpleNamespace(id=actor), message=message,
                            answer=AsyncMock(), edit_message_text=AsyncMock())
    await main.handle_callback(SimpleNamespace(callback_query=query), context)
    return query


def _buttons(query):
    markup = query.edit_message_text.await_args.kwargs["reply_markup"]
    return [button for row in markup.inline_keyboard for button in row]


@pytest.mark.parametrize("country,actor,slots,effects,targets,assertions", [
    ("Bulgaria", 11, [_slot("t1", allow_self=False)],
     [_effect("happiness", -10), _effect("happiness", 15, {"binding": "t1"})],
     ["France"], [("Bulgaria", "happiness", 40), ("France", "happiness", 65)]),
    ("Greece", 21, [_slot("t1", "t2", allow_self=False)],
     [_effect("money", -100), _effect("happiness", 10, {"binding": "t1"}),
      _effect("happiness", 10, {"binding": "t2"})],
     ["France", "Serbia"], [("Greece", "money", 400), ("France", "happiness", 60),
                            ("Serbia", "happiness", 60)]),
    ("Romania", 31, [_slot("t1", allow_self=False)],
     [_effect("divisions", 20, {"binding": "t1"})],
     ["France"], [("France", "divisions", 30)]),
    ("Romania", 31, [_slot("t1", allow_self=False)],
     [_effect("money", -50), _effect("ships", -25, {"binding": "t1"})],
     ["France"], [("Romania", "money", 450), ("France", "ships", 15)]),
    ("Italy", 41, [_slot("t1")],
     [_effect("factories", -2, {"binding": "t1"})],
     ["France"], [("France", "factories", 3)]),
])
def test_canonical_runtime_targets_through_routed_telegram(
        tmp_path, country, actor, slots, effects, targets, assertions):
    asyncio.run(_canonical_runtime_targets_through_routed_telegram(
        tmp_path, country, actor, slots, effects, targets, assertions))


async def _canonical_runtime_targets_through_routed_telegram(
        tmp_path, country, actor, slots, effects, targets, assertions):
    db, config = _world(tmp_path)
    record = _consume(db, country, slots=slots, effects=effects)
    before = db.snapshot()
    context = _context(db, config)
    query = await _route(context, actor, f"r:v:{record['id']}")
    for target in targets:
        select = next(button.callback_data for button in _buttons(query)
                      if button.callback_data.startswith("r:x:"))
        query = await _route(context, actor, select)
        callback = next(button.callback_data for button in _buttons(query)
                        if button.callback_data.endswith(token(target)))
        assert len(callback.encode("utf-8")) <= 64
        query = await _route(context, actor, callback)
    confirm = next(button.callback_data for button in _buttons(query)
                   if button.callback_data.startswith("r:p:"))
    assert len(confirm.encode("utf-8")) <= 64
    await _route(context, actor, confirm)
    state = db.snapshot()
    for target, resource, expected in assertions:
        if resource == "money":
            delta = sum(effect["value"] for effect in effects
                        if effect["target"] == "acting" and effect["resource"] == "money")
            assert state["countries"][target]["resources"][resource] == (
                before["countries"][target]["resources"][resource] + delta)
        else:
            assert state["countries"][target]["resources"][resource] == expected
    resolved = state["resolutions"][record["id"]]
    assert resolved["status"] == "resolved"
    assert resolved["responses"][0]["target_bindings"] == resolved["target_bindings"]
    assert resolved["audit"]["resolved_move"] == 2
    assert resolved["audit"]["resolved_at"] is not None
    assert Database(path=db.path, remote_mirror=None).snapshot()["resolutions"][record["id"]] == resolved


def test_proposal_reload_revision_race_and_final_validation(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1", allow_self=False)],
                      effects=[_effect("happiness", -10),
                               _effect("happiness", 15, {"binding": "t1"})])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France")
    assert selected.status == "updated"
    reloaded = ResolutionService(Database(path=db.path, remote_mirror=None), config=config)
    assert reloaded.view(record["id"])["target_bindings"]["countries"] == {"t1": "France"}
    assert _bind(service, record, 12, "t1", "Serbia").status == "stale_revision"
    assert _respond(service, record).status == "stale_revision"
    db.update(lambda state: state["countries"].pop("France"))
    assert _respond(service, selected.resolution).status == "invalid_configuration"
    assert db.snapshot()["countries"]["Bulgaria"]["resources"]["happiness"] == 50
    assert reloaded.get(record["id"])["status"] == "pending"
    removed = _bind(service, selected.resolution, 11, "t1", "France")
    assert removed.status == "updated" and removed.resolution["target_bindings"]["countries"] == {}
    replacement = _bind(service, removed.resolution, 11, "t1", "Serbia")
    assert replacement.status == "updated"
    assert _respond(service, replacement.resolution).status == "resolved"


def test_cardinality_self_duplicate_and_forged_binding(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Greece", slots=[_slot("t1", "t2", minimum=2, allow_self=False)],
                      effects=[_effect("money", -100),
                               _effect("happiness", 10, {"binding": "t1"}),
                               _effect("happiness", 10, {"binding": "t2"})])
    service = ResolutionService(db, config=config)
    assert _bind(service, record, 21, "bogus", "France").status == "invalid_target"
    assert _bind(service, record, 21, "t1", "Greece").status == "invalid_target"
    first = _bind(service, record, 21, "t1", "France").resolution
    assert _respond(service, first, actor=21).status == "invalid_configuration"
    assert _bind(service, first, 21, "t1", "France").status == "updated"  # Toggle off.
    first = service.get(record["id"])
    first = _bind(service, first, 21, "t1", "France").resolution
    second = _bind(service, first, 21, "t1", "Serbia").resolution
    assert second["target_bindings"]["countries"] == {"t1": "France", "t2": "Serbia"}
    assert _respond(service, second, actor=21).status == "resolved"


def test_selector_tokens_are_stable_after_removal_and_short():
    names = ["Країна з довгою назвою " + str(index) for index in range(20)]
    target = names[10]
    assert resolve(names, token(target)) == target
    assert resolve([name for name in names if name != target], token(target)) is None
    markup = keyboard(names, page=1, prefix="r:x:" + "a" * 32 + ":0:123", back="r:v:" + "a" * 32)
    assert all(len(button.callback_data.encode("utf-8")) <= 64
               for row in markup.inline_keyboard for button in row)


def test_competing_controllers_only_one_terminal_bundle(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1")],
                      effects=[_effect("happiness", 15, {"binding": "t1"})])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France").resolution
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda actor: _respond(service, selected, actor=actor), (11, 12)))
    assert [item.status for item in results].count("resolved") == 1
    assert db.snapshot()["countries"]["France"]["resources"]["happiness"] == 65


def test_branch_and_targets_are_one_accepted_proposal_then_approval(tmp_path):
    db, config = _world(tmp_path)
    branch = {"options": [
        {"id": "aid", "label": {"en": "Aid", "uk": "Допомога"},
         "effects": [_effect("money", -20), _effect("happiness", 5, {"binding": "t1"})]},
        {"id": "gift", "label": {"en": "Gift", "uk": "Дарунок"},
         "effects": [_effect("money", -30), _effect("happiness", 8, {"binding": "t1"})]},
    ]}
    approvals = [{"id": "review", "kind": "admin_approval", "accept_effects": [],
                  "decline_effects": []}]
    record = _consume(db, "Bulgaria", slots=[_slot("t1")], effects=[],
                      branch=branch, approvals=approvals)
    service = ResolutionService(db, config=config)
    chosen = service.edit_proposal(resolution_id=record["id"], expected_revision=1,
                                   actor_user_id=11, option_id="aid")
    assert chosen.status == "updated"
    bound = _bind(service, chosen.resolution, 11, "t1", "France")
    assert bound.status == "updated"
    assert _respond(service, bound.resolution, actor=11, option="gift").status == "stale_proposal"
    before = db.snapshot()["countries"]["Bulgaria"]["resources"]["money"]
    advanced = _respond(service, bound.resolution, actor=11, option="aid")
    assert advanced.status == "advanced"
    assert advanced.resolution["responses"][0]["target_bindings"]["countries"] == {"t1": "France"}
    assert db.snapshot()["countries"]["Bulgaria"]["resources"]["money"] == before
    approval_detail = asyncio.run(_route(_context(db, config), 91, f"r:v:{record['id']}"))
    assert "Accepted targets" in approval_detail.edit_message_text.await_args.args[0]
    assert "France" in approval_detail.edit_message_text.await_args.args[0]
    assert service.edit_proposal(resolution_id=record["id"], expected_revision=advanced.resolution["revision"],
                                 actor_user_id=11, slot_binding="t1", target_country="Serbia").status == "invalid_proposal"
    db.update(lambda state: state["resolutions"][record["id"]]["target_bindings"]["countries"].update(t1="Serbia"))
    assert _respond(service, advanced.resolution, actor=91, option="accept").status == "invalid_configuration"
    db.update(lambda state: state["resolutions"][record["id"]]["target_bindings"]["countries"].update(t1="France"))
    assert _respond(service, advanced.resolution, actor=91, option="accept").status == "resolved"
    state = db.snapshot()
    assert state["countries"]["Bulgaria"]["resources"]["money"] == before - 20
    assert state["countries"]["France"]["resources"]["happiness"] == 55
    resolved_detail = asyncio.run(_route(_context(Database(path=db.path, remote_mirror=None), config),
                                         91, f"r:v:{record['id']}"))
    assert "Accepted targets" in resolved_detail.edit_message_text.await_args.args[0]


def test_min_max_and_optional_binding_rules(tmp_path):
    db, config = _world(tmp_path)
    decision = {"number": 1, "name": "Bounded", "target_slots": [_slot("t1", "t2", "t3", minimum=1)],
                "resolution_effects": [_effect("happiness", 5, {"binding": name})
                                       for name in ("t1", "t2", "t3")]}
    saved = db.upsert_control_decision("Bulgaria", decision)
    assert saved["target_slots"][0]["min"] == 1
    with pytest.raises(ValueError, match="undeclared country binding"):
        db.upsert_control_decision("Bulgaria", {**decision, "resolution_effects": [
            _effect("happiness", 5, {"binding": "unknown"})]}, expected_revision=1)
    record = _consume(db, "Bulgaria", slots=[_slot("t1", "t2", "t3", minimum=1)],
                      effects=decision["resolution_effects"])
    service = ResolutionService(db, config=config)
    first = _bind(service, record, 11, "t1", "France").resolution
    second = _bind(service, first, 11, "t1", "Serbia").resolution
    third = _bind(service, second, 11, "t1", "Italy").resolution
    assert _bind(service, third, 11, "t1", "Greece").status == "invalid_target"
    assert _respond(service, third).status == "resolved"
    for country in ("France", "Serbia", "Italy"):
        assert db.snapshot()["countries"][country]["resources"]["happiness"] == 55

    one_path = tmp_path / "one"
    one_path.mkdir()
    one_db, one_config = _world(one_path)
    one_record = _consume(one_db, "Bulgaria", slots=[_slot("t1", "t2", "t3", minimum=1)],
                          effects=decision["resolution_effects"])
    one_service = ResolutionService(one_db, config=one_config)
    one_selected = _bind(one_service, one_record, 11, "t1", "France").resolution
    assert _respond(one_service, one_selected).status == "resolved"
    assert one_db.snapshot()["countries"]["France"]["resources"]["happiness"] == 55
    assert one_db.snapshot()["countries"]["Serbia"]["resources"]["happiness"] == 50


def test_authoring_rejects_undeclared_resource_and_immediate_bindings(tmp_path):
    db, _ = _world(tmp_path)
    slot = [_slot("t1")]
    for delayed in (
        [_effect("happiness", 1, {"binding": "unknown"})],
        [{"type": "add_resource", "target": "acting",
          "resource": {"binding": "pool"}, "value": 1}],
    ):
        with pytest.raises(ValueError):
            db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Bad",
                                                   "target_slots": slot,
                                                   "resolution_effects": delayed})
    with pytest.raises(ValueError, match="immediate"):
        db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Bad",
                                               "target_slots": slot,
                                               "effects": [_effect("happiness", 1, {"binding": "t1"})]})
    with pytest.raises(ValueError, match="unsupported"):
        db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Bad",
                                               "target_slots": [{"kind": "resource", "bindings": ["pool"],
                                                                "min": 1, "max": 1, "allow_self": True}]})


def test_invalid_persisted_slot_skips_only_its_source_at_move_close(tmp_path):
    db, _ = _world(tmp_path)
    db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Broken later",
        "target_slots": [_slot("t1")], "resolution_effects": [_effect("happiness", 5, {"binding": "t1"})]})
    db.upsert_control_decision("Greece", {"number": 1, "name": "Ordinary",
                                              "resource_changes": {"happiness": 2}})
    db.update(lambda state: state["control_decisions"]["Bulgaria"][0]["target_slots"][0].update(kind="resource"))
    DecisionWarService(db).select_decision(country="Bulgaria", number=1)
    DecisionWarService(db).select_decision(country="Greece", number=1)
    result = MoveService(db).progress(caps={}, expected_move=1)
    assert result.failed_decisions["Bulgaria"]["reason"] == "invalid_branch"
    assert result.created_resolution_ids == []
    assert db.snapshot()["countries"]["Greece"]["resources"]["happiness"] == 52
    assert Database(path=db.path, remote_mirror=None).snapshot()["control_decisions"]["Bulgaria"][0]["target_slots"][0]["kind"] == "resource"


def test_disabled_target_resource_rechecks_full_bundle(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1")],
                      effects=[_effect("happiness", -10),
                               _effect("ships", -5, {"binding": "t1"})])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France").resolution
    before = db.snapshot()["countries"]["Bulgaria"]["resources"]["happiness"]
    db.update(lambda state: state["countries"]["France"]["disabled_resources"].append("ships"))
    assert _respond(service, selected).status == "invalid_configuration"
    assert db.snapshot()["countries"]["Bulgaria"]["resources"]["happiness"] == before
    assert service.get(record["id"])["status"] == "pending"


def test_removed_extra_resource_and_duplicate_persisted_targets_cannot_apply(tmp_path):
    db, config = _world(tmp_path)
    db.update(lambda state: state["countries"]["France"]["extra_resources"].update(Favor=10))
    record = _consume(db, "Greece", slots=[_slot("t1", "t2")],
                      effects=[_effect("money", -10),
                               _effect("Favor", 2, {"binding": "t1"})])
    service = ResolutionService(db, config=config)
    first = _bind(service, record, 21, "t1", "France").resolution
    second = _bind(service, first, 21, "t1", "Serbia").resolution
    db.update(lambda state: state["resolutions"][record["id"]]["target_bindings"]["countries"].update(t2="France"))
    assert _respond(service, second, actor=21).status == "invalid_configuration"
    db.update(lambda state: state["resolutions"][record["id"]]["target_bindings"]["countries"].update(t2="Serbia"))
    db.update(lambda state: state["countries"]["France"]["extra_resources"].pop("Favor"))
    assert _respond(service, second, actor=21).status == "invalid_configuration"
    assert service.get(record["id"])["status"] == "pending"


def test_partial_effect_failure_rolls_back_bound_mixed_bundle(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1")],
                      effects=[_effect("happiness", 10),
                               _effect("ships", -100, {"binding": "t1"})])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France").resolution
    before = db.snapshot()
    with pytest.raises(EffectError):
        _respond(service, selected)
    after = db.snapshot()
    assert after["countries"] == before["countries"]
    assert after["resolutions"][record["id"]] == before["resolutions"][record["id"]]


def test_self_target_allowed_and_concurrent_proposal_edits(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1", allow_self=True)],
                      effects=[_effect("happiness", 5, {"binding": "t1"})])
    service = ResolutionService(db, config=config)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda item: _bind(service, record, *item),
                                ((11, "t1", "Bulgaria"), (12, "t1", "France"))))
    assert [item.status for item in results].count("updated") == 1
    assert [item.status for item in results].count("stale_revision") == 1
    winner = next(item.resolution for item in results if item.status == "updated")
    target = winner["target_bindings"]["countries"]["t1"]
    assert target in {"Bulgaria", "France"}
    assert _respond(service, winner, actor=11).status == "resolved"


def test_source_neutral_resolution_service_accepts_declared_slots(tmp_path):
    db, config = _world(tmp_path)
    service = ResolutionService(db, config=config)
    result = service.create(source_kind="future_source", source_id="source-1",
        source_country="Bulgaria", source_use_id="use-1", source_move=1,
        available_move=1, source_definition={"name": "snapshot"},
        title="Future", description="Manual details", target_slots=[_slot("t1")],
        stages=[{"id": "choice", "kind": "choice",
                 "scope": {"kind": "country", "country": "Bulgaria"},
                 "options": [{"id": "confirm", "label": "Confirm", "result": "success",
                              "effects": [_effect("happiness", 2, {"binding": "t1"})]}]}])
    assert result.status == "created"
    bound = _bind(service, result.resolution, 11, "t1", "France")
    assert bound.status == "updated"
    assert _respond(service, bound.resolution).status == "resolved"
    assert db.snapshot()["countries"]["France"]["resources"]["happiness"] == 52


def test_target_only_then_approval_stages_one_atomic_bundle(tmp_path):
    db, config = _world(tmp_path)
    approval = {"id": "review", "kind": "admin_approval",
                "accept_effects": [_effect("ships", 2, {"binding": "t1"})],
                "decline_effects": []}
    record = _consume(db, "Bulgaria", slots=[_slot("t1")],
        effects=[_effect("money", -20), _effect("happiness", 5, {"binding": "t1"})],
        approvals=[approval])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France").resolution
    before = db.snapshot()
    advanced = _respond(service, selected)
    assert advanced.status == "advanced"
    assert db.snapshot()["countries"] == before["countries"]
    assert _respond(service, advanced.resolution, actor=91, option="accept").status == "resolved"
    state = db.snapshot()
    assert state["countries"]["Bulgaria"]["resources"]["money"] == (
        before["countries"]["Bulgaria"]["resources"]["money"] - 20)
    assert state["countries"]["France"]["resources"]["happiness"] == 55
    assert state["countries"]["France"]["resources"]["ships"] == 42


def test_declined_approval_applies_only_bound_failure_effect(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1")],
        effects=[_effect("money", -20), _effect("happiness", 5, {"binding": "t1"})],
        approvals=[{"id": "review", "kind": "admin_approval", "accept_effects": [],
                    "decline_effects": [_effect("happiness", -2, {"binding": "t1"})]}])
    service = ResolutionService(db, config=config)
    selected = _bind(service, record, 11, "t1", "France").resolution
    advanced = _respond(service, selected)
    before = db.snapshot()
    assert _respond(service, advanced.resolution, actor=91, option="decline").status == "resolved"
    after = db.snapshot()
    assert after["countries"]["Bulgaria"]["resources"]["money"] == (
        before["countries"]["Bulgaria"]["resources"]["money"])
    assert after["countries"]["France"]["resources"]["happiness"] == 48


def test_admin_slots_save_reload_edit_and_help_back(tmp_path):
    asyncio.run(_admin_slots_save_reload_edit_and_help_back(tmp_path))


async def _admin_slots_save_reload_edit_and_help_back(tmp_path):
    db, config = _world(tmp_path)
    saved = db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Admin fixture",
        "description": "Keep this text", "resource_changes": {"happiness": 2}, "max_uses": 3})
    context = _context(db, config)
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "Bulgaria",
        "translator": I18nManager(config).get_translator("en"), "pending_decision": dict(saved)}
    await _route(context, 90, "admin:control_decisions:slots:add:2")
    draft = context.user_data["admin_state"]["pending_decision"]
    assert draft["target_slots"][0]["bindings"] == ["t1", "t2"]
    await _route(context, 90, "admin:control_decisions:slots:self:0")
    assert draft["target_slots"][0]["allow_self"] is False
    await _route(context, 90, "admin:control_decisions:help:slots")
    await _route(context, 90, "admin:control_decisions:slots:list")
    await _route(context, 90, "admin:control_decisions:changes:editor")
    await _route(context, 90, "admin:control_decisions:slots:list")
    assert draft["target_slots"][0]["bindings"] == ["t1", "t2"]
    await _route(context, 90, "admin:control_decisions:slots:effects")
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await apply_slot_effects(context, db, 'effects: [{"type":"add_resource","target":{"binding":"t1"},"resource":"happiness","value":5}]', message)
    assert draft["resolution_effects"][0]["target"] == {"binding": "t1"}
    await _apply_control_decision_uses(context, db, 3, message)
    reloaded = Database(path=db.path, remote_mirror=None)
    edited = reloaded.list_control_decisions("Bulgaria")[0]
    assert edited["revision"] == 2 and edited["description"] == "Keep this text"
    assert edited["resource_changes"] == {"happiness": 2}
    assert edited["target_slots"][0]["allow_self"] is False
    assert edited["resolution_effects"] == draft["resolution_effects"]


def test_routed_forged_stale_selector_and_back_preserves_proposal(tmp_path):
    asyncio.run(_routed_forged_stale_selector_and_back_preserves_proposal(tmp_path))


async def _routed_forged_stale_selector_and_back_preserves_proposal(tmp_path):
    db, config = _world(tmp_path)
    record = _consume(db, "Bulgaria", slots=[_slot("t1", allow_self=False)],
                      effects=[_effect("happiness", 5, {"binding": "t1"})])
    context = _context(db, config)
    detail = await _route(context, 11, f"r:v:{record['id']}")
    selector = next(button.callback_data for button in _buttons(detail)
                    if button.callback_data.startswith("r:x:"))
    page = await _route(context, 11, selector)
    forged_target = await _route(context, 11, selector.replace(":p:0", ":s:0000000000"))
    assert forged_target.answer.await_args.kwargs["show_alert"] is True
    country_callback = next(button.callback_data for button in _buttons(page)
                            if button.callback_data.endswith(token("France")))
    await _route(context, 11, country_callback)
    stale = await _route(context, 12, country_callback)
    assert stale.answer.await_args.kwargs["show_alert"] is True
    help_view = await _route(context, 11, f"r:h:{record['id']}")
    back = next(button.callback_data for button in _buttons(help_view)
                if button.callback_data.startswith("r:v:"))
    assert back == f"r:v:{record['id']}"
    reopened = await _route(context, 11, f"r:v:{record['id']}")
    assert "France" in reopened.edit_message_text.await_args.args[0]
    assert db.snapshot()["resolutions"][record["id"]]["target_bindings"]["countries"] == {"t1": "France"}
    db.update(lambda state: state["countries"].pop("France"))
    reopened = await _route(context, 11, f"r:v:{record['id']}")
    selector = next(button.callback_data for button in _buttons(reopened)
                    if button.callback_data.startswith("r:x:"))
    page = await _route(context, 11, selector)
    remove = next(button.callback_data for button in _buttons(page)
                  if button.callback_data.endswith(token("France")))
    await _route(context, 11, remove)
    assert db.snapshot()["resolutions"][record["id"]]["target_bindings"]["countries"] == {}


def test_move_broadcast_names_choice_before_later_approval(tmp_path):
    asyncio.run(_move_broadcast_names_choice_before_later_approval(tmp_path))


def test_move_broadcast_reports_unavailable_trigger_storage(tmp_path):
    asyncio.run(_move_broadcast_reports_unavailable_trigger_storage(tmp_path))


async def _move_broadcast_reports_unavailable_trigger_storage(tmp_path):
    db, config = _world(tmp_path)
    decision = db.upsert_control_decision("Bulgaria", {
        "number": 1, "name": "Delayed source", "resource_changes": {"money": 2},
    })
    TriggerService(db, config=config).save(actor_user_id=90, candidate={
        "name": "Follow up", "enabled": True,
        "source": {"kind": "decision_used", "country": "Bulgaria",
                   "decision_id": decision["id"]},
        "delay_moves": 1, "action": {"kind": "effects", "effects": [
            {"type": "add_global", "name": "tension", "value": 1}]},
    })
    db.commit(lambda state: state.__setitem__("trigger_occurrences", ["malformed"]))
    DecisionWarService(db).select_decision(country="Bulgaria", number=1)
    context = _context(db, config)
    await admin_moves.perform_next_move(context, config, db, expected_move=1)
    announcements = [call.kwargs["text"] for call in context.bot.send_message.await_args_list]
    assert any("Bulgaria" in text and "delayed follow-ups cannot be saved" in text
               for text in announcements)
    assert db.snapshot()["trigger_occurrences"] == ["malformed"]


async def _move_broadcast_names_choice_before_later_approval(tmp_path):
    db, config = _world(tmp_path)
    db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Choice then approval",
        "player_branch": {"options": [
            {"id": "one", "label": "One", "effects": []},
            {"id": "two", "label": "Two", "effects": []}]},
        "approval_stages": [{"id": "review", "kind": "admin_approval",
                             "accept_effects": [], "decline_effects": []}]})
    DecisionWarService(db).select_decision(country="Bulgaria", number=1)
    context = _context(db, config)
    await admin_moves.perform_next_move(context, config, db, expected_move=1)
    announcements = [call.kwargs["text"] for call in context.bot.send_message.await_args_list]
    assert any("Choice then approval" in text and all(label in text for label in ("One", "Two", "Accept", "Decline"))
               for text in announcements)
    assert not any("Choice then approval" in text and "approval stages available next move" in text
                   for text in announcements)


def test_notification_loss_keeps_target_request_reopenable(tmp_path):
    asyncio.run(_notification_loss_keeps_target_request_reopenable(tmp_path))


async def _notification_loss_keeps_target_request_reopenable(tmp_path):
    db, config = _world(tmp_path)
    db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Recipients",
        "target_slots": [_slot("t1")],
        "resolution_effects": [_effect("happiness", 5, {"binding": "t1"})]})
    DecisionWarService(db).select_decision(country="Bulgaria", number=1)
    context = _context(db, config)
    context.bot.send_message.side_effect = OSError("notification lost")
    await admin_moves.perform_next_move(context, config, db, expected_move=1)
    restored = Database(path=db.path, remote_mirror=None)
    inbox = await _route(_context(restored, config), 11, "r:i")
    assert "Recipients" in inbox.edit_message_text.await_args.args[0]


def test_admin_can_author_branch_and_approval_with_declared_target(tmp_path):
    asyncio.run(_admin_can_author_branch_and_approval_with_declared_target(tmp_path))


async def _admin_can_author_branch_and_approval_with_declared_target(tmp_path):
    db, config = _world(tmp_path)
    saved = db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Combined",
        "description": "Keep manual parts", "max_uses": 2})
    context = _context(db, config)
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "Bulgaria",
        "translator": I18nManager(config).get_translator("en"), "pending_decision": dict(saved)}
    await _route(context, 90, "admin:control_decisions:slots:add:1")
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    for name, value in (("Aid", 5), ("Gift", 8)):
        await _route(context, 90, "admin:control_decisions:branch:add")
        await _apply_control_decision_branch_name(context, db, f"{name} | {name}", message)
        await _apply_control_decision_branch_effects(context, db,
            'effects: [{"type":"add_resource","target":{"binding":"t1"},'
            f'"resource":"happiness","value":{value}}}]', message)
    await _route(context, 90, "admin:control_decisions:approval:addadmin")
    stage_id = context.user_data["admin_state"]["pending_decision"]["approval_stages"][0]["id"]
    await _route(context, 90, f"admin:control_decisions:approval:effects:{stage_id}:accept")
    await apply_approval_effects(context, db, 'effects: [{"type":"add_resource",'
        '"target":{"binding":"t1"},"resource":"ships","value":1}]', message)
    await _apply_control_decision_uses(context, db, 2, message)
    edited = Database(path=db.path, remote_mirror=None).list_control_decisions("Bulgaria")[0]
    assert edited["description"] == "Keep manual parts" and edited["revision"] == 2
    assert len(edited["player_branch"]["options"]) == 2
    assert edited["approval_stages"][0]["accept_effects"][0]["target"] == {"binding": "t1"}


def test_bounded_admin_effect_controls_cover_success_branch_and_approval(tmp_path):
    asyncio.run(_bounded_admin_effect_controls_cover_success_branch_and_approval(tmp_path))


async def _add_bounded_effect(context, start_callback, *, binding="t1", resource="happiness",
                              value=3, operation="add"):
    target_page = await _route(context, 90, start_callback)
    target_callback = next(button.callback_data for button in _buttons(target_page)
                           if button.callback_data.endswith(token(binding)))
    resource_page = await _route(context, 90, target_callback)
    resource_callback = next(button.callback_data for button in _buttons(resource_page)
                             if button.callback_data.endswith(token(resource)))
    operation_page = await _route(context, 90, resource_callback)
    assert any(button.callback_data.endswith("binding:op:" + operation)
               for button in _buttons(operation_page))
    await _route(context, 90, "admin:control_decisions:binding:op:" + operation)
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await apply_bound_value(context, context.application.bot_data["db"], value, message)


async def _bounded_admin_effect_controls_cover_success_branch_and_approval(tmp_path):
    db, config = _world(tmp_path)
    saved = db.upsert_control_decision("Bulgaria", {"number": 1, "name": "Controls"})
    context = _context(db, config)
    context.user_data["admin_state"] = {"flow": "control_decisions", "country": "Bulgaria",
        "translator": I18nManager(config).get_translator("en"), "pending_decision": dict(saved)}
    await _route(context, 90, "admin:control_decisions:slots:add:1")
    await _add_bounded_effect(context, "admin:control_decisions:slots:bind", value=4)
    draft = context.user_data["admin_state"]["pending_decision"]
    assert draft["resolution_effects"] == [_effect("happiness", 4, {"binding": "t1"})]
    # A branch replaces the standalone delayed bundle; its effect uses the same selector.
    blocked = await _route(context, 90, "admin:control_decisions:branch:add")
    assert blocked.answer.await_args.kwargs["show_alert"] is True
    await _route(context, 90, "admin:control_decisions:slots:clear_effects")
    assert draft["resolution_effects"] is None
    for name in ("One", "Two"):
        await _route(context, 90, "admin:control_decisions:branch:add")
        message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
        await _apply_control_decision_branch_name(context, db, f"{name} | {name}", message)
        await _apply_control_decision_branch_effects(context, db, "none", message)
    option_id = draft["player_branch"]["options"][0]["id"]
    await _add_bounded_effect(context, f"admin:control_decisions:branch:bind:{option_id}",
                              resource="ships", value=2, operation="set")
    assert draft["player_branch"]["options"][0]["effects"] == [
        {"type": "set_resource", "target": {"binding": "t1"}, "resource": "ships", "value": 2}]
    await _route(context, 90, "admin:control_decisions:approval:addadmin")
    stage_id = draft["approval_stages"][0]["id"]
    await _add_bounded_effect(context, f"admin:control_decisions:approval:bind:{stage_id}:accept",
                              resource="happiness", value=1)
    assert draft["approval_stages"][0]["accept_effects"] == [
        _effect("happiness", 1, {"binding": "t1"})]
    message = SimpleNamespace(from_user=SimpleNamespace(id=90), reply_text=AsyncMock())
    await _apply_control_decision_uses(context, db, 1, message)
    edited = Database(path=db.path, remote_mirror=None).list_control_decisions("Bulgaria")[0]
    assert edited["player_branch"]["options"][0]["effects"] == draft["player_branch"]["options"][0]["effects"]
